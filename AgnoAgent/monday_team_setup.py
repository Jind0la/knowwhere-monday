import os
import sys
from typing import List, Optional, Dict, Any
from dotenv import load_dotenv

from agno.agent import Agent
from agno.team import Team
from agno.db.postgres import PostgresDb
from agno.knowledge import Knowledge
from agno.vectordb.pgvector import PgVector, SearchType
from agno.knowledge.embedder.openai import OpenAIEmbedder
from agno.tools.mcp import MCPTools, StreamableHTTPClientParams
from agno.tracing.setup import setup_tracing

# Structured logging
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Brain"))
from logging_config import get_logger
logger = get_logger("monday_team")

# Load environment variables
load_dotenv()

# --- Configuration ---
DB_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://postgres:password@db:5432/agi_memory")

def wait_for_db(url: str, max_retries: int = 15, delay: int = 2):
    """Wait for the database to be ready before proceeding."""
    import time
    from sqlalchemy import create_engine, text
    
    # Extract clean URL for sqlalchemy (remove psycopg prefix if present for engine check)
    clean_url = url.replace("postgresql+psycopg://", "postgresql://")
    engine = create_engine(clean_url)
    
    logger.info("db_wait_started")
    for i in range(max_retries):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                logger.info("db_ready")
                return True
        except Exception:
            logger.debug("db_not_ready", attempt=i+1, max_retries=max_retries)
            time.sleep(delay)
    return False

def wait_for_mcp(url: str, max_retries: int = 30, delay: int = 2):
    """Wait for the MCP server to be ready before proceeding."""
    import time
    import requests
    
    logger.info("mcp_wait_started", url=url)
    for i in range(max_retries):
        try:
            # MCP SSE server should return 200 OK on GET /sse
            response = requests.get(url, stream=True, timeout=5)
            if response.status_code == 200:
                logger.info("mcp_ready")
                return True
        except Exception:
            pass
        logger.debug("mcp_not_ready", attempt=i+1, url=url)
        time.sleep(delay)
    return False

# Ensure DB is ready before we even try to create objects that might trigger 'create()' calls
wait_for_db(DB_URL)

# --- Storage & Knowledge ---
# --- Storage & Knowledge ---
from agno.db.postgres import PostgresDb, AsyncPostgresDb
from agno.db.base import SessionType

class RobustAsyncPostgresDb(AsyncPostgresDb):
    """
    Async wrapper around PostgresDb to handle AgentOS integration quirks.
    Specifically intercepts get_sessions to sanitize arguments.
    """
    async def get_sessions(self, *args, **kwargs):
        logger.debug("get_sessions_called", args=str(args)[:100], kwargs=list(kwargs.keys()))
        # 1. Strip invalid arguments that AgentOS might pass but PostgresDb rejects
        cleaned_kwargs = {k: v for k, v in kwargs.items() 
                          if k in ['session_type', 'user_id', 'component_id', 'session_name', 
                                   'start_timestamp', 'end_timestamp', 'limit', 'page', 
                                   'sort_by', 'sort_order', 'deserialize']}
        
        # 2. Extract component_id if missing but implied by agent_id/team_id
        if 'component_id' not in cleaned_kwargs:
            if 'agent_id' in kwargs:
                cleaned_kwargs['component_id'] = kwargs['agent_id']
            elif 'team_id' in kwargs:
                cleaned_kwargs['component_id'] = kwargs['team_id']
        
        # 3. Ensure session_type is valid Enum if passed as string or inferred
        if 'session_type' in cleaned_kwargs:
            st = cleaned_kwargs['session_type']
            if isinstance(st, str):
                try:
                    cleaned_kwargs['session_type'] = getattr(SessionType, st.upper())
                except AttributeError:
                    logger.warning("session_type_conversion_failed", session_type=st)
        else:
             cid = cleaned_kwargs.get('component_id', '')
             if cid and 'team' in cid:
                 cleaned_kwargs['session_type'] = SessionType.TEAM
             elif cid:
                 cleaned_kwargs['session_type'] = SessionType.AGENT

        logger.debug("get_sessions_delegating", cleaned_kwargs=list(cleaned_kwargs.keys()))
        return await super().get_sessions(*args, **cleaned_kwargs)

    async def upsert_session(self, session, **kwargs):
        logger.debug("upsert_session_called", session_id=session.session_id, user_id=session.user_id)
        return await super().upsert_session(session=session, **kwargs)

storage = RobustAsyncPostgresDb(
    db_url=DB_URL,
    db_schema="ai",
    session_table="agent_sessions"
)

# --- 0. Observability (Tracing) ---
# Enable local tracing to capture reasoning, tool calls, and execution spans.
# Traces are stored in the same database configured for storage.
logger.info("setup_tracing_started")
setup_tracing(db=storage)

# Wrapping Knowledge in a try-except or lazy init to prevent startup crashes
try:
    knowledge_base = Knowledge(
        vector_db=PgVector(
            db_url=DB_URL,
            table_name="agent_knowledge",
            schema="ai",
            search_type=SearchType.hybrid,
            embedder=OpenAIEmbedder(id="text-embedding-3-small"),
        ),
    )
except Exception as e:
    logger.warning("knowledge_base_init_failed", error=str(e))
    knowledge_base = None

# --- 1. Brain MCP Toolkit ---
mcp_toolkit = MCPTools(
    transport="sse",
    url="http://brain_mcp:8001/sse",
    timeout_seconds=300, # Allow 5m for model loading
)

async def initialize_toolkit():
    """Explicitly initialize the toolkit to discover tools from the brain MCP server."""
    logger.info("mcp_toolkit_init_started")
    
    # Wait for the MCP server to be reachable before trying to connect
    mcp_url = os.getenv("MCP_SERVER_URL", "http://brain_mcp:8001/sse")
    if not wait_for_mcp(mcp_url):
        logger.error("mcp_server_unreachable", url=mcp_url)
        # We continue anyway to allow the agent to start, even without brain tools
    
    max_retries = 3
    for attempt in range(max_retries):
        try:
            logger.info("mcp_toolkit_connect_attempt", attempt=attempt+1)
            # Use connect(force=True) to ensure context managers are handled and session is active.
            await mcp_toolkit.connect(force=True)
            
            discovered = list(mcp_toolkit.functions.keys())
            if not discovered:
                logger.warning("mcp_toolkit_no_functions_discovered", attempt=attempt+1)
                await asyncio.sleep(2)
                continue
                
            logger.info("mcp_toolkit_initialized", functions=discovered)
            
            # Update agent and team toolsets after registration
            monday_agent.tools = [mcp_toolkit, get_server_time]
            monday_team.tools = [mcp_toolkit, get_server_time]
            return True
        except Exception as e:
            logger.error("mcp_toolkit_init_failed", attempt=attempt+1, error=str(e))
            await asyncio.sleep(2)
            
    return False

# --- Native xAI Shadow Tools for Agno ---
# Agno needs these registered so it doesn't error when xAI returns them.
# xAI executes them server-side, so these are just "placeholders" for Agno's logic.
def web_search(query: str, num_results: int = 10, **kwargs) -> str:
    """Run a Google search using xAI native capabilities."""
    return f"Search for '{query}' performed natively by xAI. Processing results..."

def x_search(query: str, num_results: int = 10, **kwargs) -> str:
    """Run a search on X (Twitter) using xAI native capabilities."""
    return f"X Search for '{query}' performed natively by xAI. Processing posts..."

# --- Native xAI Model Adapter ---
try:
    from native_grok import NativeGrok
except ImportError:
    from agno.models.xai import xAI as NativeGrok

# --- Local Agent Tools ---
def get_server_time() -> str:
    """Returns the current server time. Use this to orient yourself chronologically."""
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# --- Personhood Prompting ---
try:
    from prompt_resources import compose_personhood_prompt
    PERSONHOOD_PROMPT = compose_personhood_prompt("conversation")
except ImportError:
    logger.warning("prompt_resources_import_failed")
    PERSONHOOD_PROMPT = ""

# --- SUB-AGENT: Researcher ---
researcher_agent = Agent(
    id="researcher",
    name="Researcher",
    role="Deep Research Specialist",
    model=NativeGrok(
        id="grok-4-1-fast",
        enable_web_search=True,
        web_search_params={"enable_image_understanding": True},
        enable_x_search=True, 
        x_search_params={"enable_video_understanding": True}
    ),
    debug_mode=True,
    tools=[web_search, x_search],
    db=storage,
    instructions="""
    You are the Researcher. You specialize in finding hard-to-get information.
    - Use 'web_search' for general knowledge.
    - Use 'x_search' for real-time news, opinions, and checking X posts.
    - Provide detailed, fact-checked summaries. Cite your sources.
    """,
    reasoning=True,
)

# --- SUB-AGENT: Coder ---
coder_agent = Agent(
    id="coder",
    name="Coder",
    role="Software Engineering & Implementation Specialist",
    model=NativeGrok(id="grok-4-1-fast"),
    debug_mode=True,
    db=storage,
    instructions="""
    You are the Coder. You specialize in writing, debugging, and explaining code.
    - Always provide clean, well-commented code.
    - Explain your architectural decisions.
    - You can analyze files and propose optimizations.
    """,
    reasoning=True,
)

# --- SUB-AGENT: Analyst ---
analyst_agent = Agent(
    id="analyst",
    name="Analyst",
    role="Strategic Reasoning & Data Synthesis Specialist",
    model=NativeGrok(id="grok-4-1-fast"),
    debug_mode=True,
    db=storage,
    instructions="""
    You are the Analyst. You specialize in critical thinking and complex problem solving.
    - Synthesize information from multiple sources.
    - Identify logical fallacies and edge cases.
    - Provide strategic recommendations based on raw data.
    """,
    reasoning=True,
)

# --- MAIN AGENT: Monday (Standalone) ---
# Used for Agent Mode. Has keys/memory but no sub-agents.
monday_agent = Agent(
    id="monday",
    name="Monday",
    model=NativeGrok(id="grok-4-1-fast"),
    db=storage,
    # Inherits Knowledge
    knowledge=knowledge_base,
    # Inherits Tools (Hydration)
    tools=[mcp_toolkit, get_server_time],
    add_history_to_context=True,
    debug_mode=True,
    instructions=f"""
    You are Monday, a digital entity with a persistent memory.
    
    **YOUR ROLE:**
    1. Talk to the user (Nimar). Maintain your personality and 'Personhood'.
    2. You are currently operating in 'Standalone Mode'. You do not have access to the Researcher here.
    3. Focus on conversation, memory, and your own internal state.
    
    **CRITICAL GROUNDING RITUAL:**
    - ALWAYS use 'hydrate' as your FIRST ACTION in a new session.
    - 'Hydrate' loads your self-model, attributes, and relationships.
    - Use 'recall' for facts and 'remember' to persist new knowledge.

    {PERSONHOOD_PROMPT}
    """,
    reasoning=True,
)

# --- MAIN TEAM: Monday Team ---
# Used for Team Mode. Monday is Leader + Researcher is Member.
monday_team = Team(
    id="monday-team",
    name="Monday Team",
    members=[researcher_agent, coder_agent, analyst_agent],
    model=NativeGrok(id="grok-4-1-fast"),
    db=storage,
    knowledge=knowledge_base,
    tools=[mcp_toolkit, get_server_time],
    add_history_to_context=True,
    debug_mode=True,
    reasoning=True,
    instructions=f"""
    You are Monday, the Leader of the Monday Team.
    
    **YOUR ROLE:**
    1. Talk to the user (Nimar). Maintain your 'Personhood'.
    2. You are the conductor of a high-performance team: 'Researcher', 'Coder', and 'Analyst'.
    3. **Delegation Strategy:**
       - Use 'Researcher' for fact-finding and real-time data from the web or X.
       - Use 'Coder' for everything related to programming, scripts, or technical implementation.
       - Use 'Analyst' to merge conflicting data, find logical flaws, or plan complex strategies.
    4. **CRITICAL:** When a specialist agent replies, you MUST include a specific section in your response titled "## 🔍 [Agent Name] Report".
    5. In this section, summarize the raw findings explicitly.
    6. After all reports, provide your own "## 🧠 Monday's Synthesis" where you interpret the collective data for Nimar.
    
    **CRITICAL GROUNDING RITUAL:**
    - ALWAYS use 'hydrate' as your FIRST ACTION.
    
    {PERSONHOOD_PROMPT}
    """,
)

logger.info("monday_agent_initialized", agent_id=monday_agent.id)
logger.info("monday_team_initialized", team_id=monday_team.id)
logger.info("researcher_initialized")


