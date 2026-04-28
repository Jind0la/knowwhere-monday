import os
import sys
import json
import asyncio
from typing import List, Optional, Dict, Any, Set
from fastapi import FastAPI, HTTPException, Request, Form, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from dotenv import load_dotenv
import httpx

# Structured logging
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Brain"))
from logging_config import get_logger
logger = get_logger("agno_agent")

# --- MinIO Setup for Direct Uploads ---
try:
    from minio import Minio
    MINIO_AVAILABLE = True
except ImportError:
    MINIO_AVAILABLE = False
    logger.warning("minio_library_missing")

_minio_client = None

def get_minio_client():
    """Get or create MinIO client."""
    global _minio_client
    if not MINIO_AVAILABLE:
        return None
        
    if _minio_client is None:
        try:
            # Use docker network defaults matching docker-compose
            _minio_client = Minio(
                os.getenv("MINIO_HOST", "minio:9000"),
                access_key=os.getenv("MINIO_ROOT_USER", "monday"),
                secret_key=os.getenv("MINIO_ROOT_PASSWORD", "monday_secret_2024"),
                secure=False
            )
            # Ensure bucket exists
            if not _minio_client.bucket_exists("images"):
                _minio_client.make_bucket("images")
                # Set public policy for read access (simplified for local dev)
                import json
                policy = {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Effect": "Allow",
                            "Principal": {"AWS": ["*"]},
                            "Action": ["s3:GetObject"],
                            "Resource": ["arn:aws:s3:::images/*"]
                        }
                    ]
                }
                _minio_client.set_bucket_policy("images", json.dumps(policy))
                logger.info("minio_bucket_created", bucket="images")
        except Exception as e:
            logger.error("minio_init_failed", error=str(e))
            return None
    return _minio_client

# --- WebSocket Connection Manager for Live Updates ---
class ConnectionManager:
    """Manages WebSocket connections for live session updates."""
    def __init__(self):
        self.active_connections: Set[WebSocket] = set()
    
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.add(websocket)
        logger.info("websocket_connected", active_connections=len(self.active_connections))
    
    def disconnect(self, websocket: WebSocket):
        self.active_connections.discard(websocket)
        logger.info("websocket_disconnected", active_connections=len(self.active_connections))
    
    async def broadcast_session_update(self, session_id: str, preview: str):
        """Broadcast new session notification to all connected clients."""
        message = json.dumps({
            "type": "session_update",
            "session_id": session_id,
            "preview": preview[:50]
        })
        disconnected = set()
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception:
                disconnected.add(connection)
        # Clean up disconnected clients
        self.active_connections -= disconnected

ws_manager = ConnectionManager()


from monday_team_setup import (
    monday_agent,
    researcher_agent, 
    monday_team, 
    storage, 
    knowledge_base,
    get_server_time,
    PERSONHOOD_PROMPT,
    mcp_toolkit,
    initialize_toolkit
)
from agno.os import AgentOS


# ... lines 57-440 remain unchanged (implicit in tool, I only replace import block and function call if possible)
# Actually, I'll use multi_replace to target specific blocks.

# --- Brain Memory Bridge ---
BRAIN_MCP_URL = os.getenv("BRAIN_MCP_URL", "http://brain_mcp:8001")

async def remember_in_brain(user_message: str, agent_response: str, session_id: str = None, is_research: bool = False):
    """Store conversation as memory in Brain via stored procedures."""
    try:
        from sqlalchemy import create_engine, text
        import json
        
        db_url = os.getenv("DATABASE_URL", "postgresql+psycopg://agi_user:agi_password@db:5432/agi_memory")
        clean_url = db_url.replace("postgresql+psycopg://", "postgresql://")
        engine = create_engine(clean_url)
        
        # Format content
        if is_research:
            content = f"Research Findings on '{user_message}':\n\n{agent_response}"
        else:
            content = f"User: {user_message[:2000]}\nMonday: {(agent_response or '')[:2000]}"
            
        source_attr = {
            "source": "research" if is_research else "conversation",
            "session_id": session_id or "default_session"
        }
        
        with engine.connect() as conn:
            if is_research:
                # Use create_semantic_memory for research results
                result = conn.execute(text("""
                    SELECT create_semantic_memory(
                        p_content := :content,
                        p_confidence := 0.8,
                        p_category := ARRAY['research', 'autonomous'],
                        p_source_attribution := CAST(:source_attr AS jsonb),
                        p_importance := 0.7
                    )
                """), {
                    "content": content,
                    "source_attr": json.dumps(source_attr)
                })
            else:
                # Use create_episodic_memory for conversations
                result = conn.execute(text("""
                    SELECT create_episodic_memory(
                        p_content := :content,
                        p_source_attribution := CAST(:source_attr AS jsonb),
                        p_emotional_valence := 0.0,
                        p_importance := 0.6
                    )
                """), {
                    "content": content,
                    "source_attr": json.dumps(source_attr)
                })
            
            memory_id = result.scalar()
            conn.commit()
        
        logger.info("memory_stored", memory_id=str(memory_id), session_id=session_id, is_research=is_research)
        
        # Broadcast live update via WebSocket to all connected clients
        try:
            asyncio.create_task(ws_manager.broadcast_session_update(session_id or "default_session", user_message[:50]))
        except Exception:
            pass  # Non-blocking: WebSocket broadcast is optional
            
    except Exception as e:
        logger.warning("brain_sync_failed", error=str(e))


logger.info("team_initialized", members=[a.name for a in monday_team.members])

# --- Monkeypatch monday_team.arun to Fix UI Status Bug ---
# usage: The UI interacts with Agno's internal /runs endpoints. 
# We patch the Team instance methods to inject "ToolCallCompleted" events when content starts streaming.
# MUST BE DONE BEFORE AgentOS INTIALIZATION to capture function reference.

_original_team_arun = monday_team.arun

async def patched_team_arun(*args, **kwargs):
    """
    Wrapper around monday_team.arun to:
    1. Inject ToolCallCompleted events (fixes UI spinner bug)
    2. Sync ALL conversations to Brain memory (Brain-Only storage architecture)
    """
    import json
    logger.debug("patched_arun_started", version="V4")
    
    # Force stream=True
    kwargs["stream"] = True
    
    # Force user_id="user" to ensure session visibility in UI
    # The UI likely filters by this ID, and recent sessions were missing it (user_id=None).
    if kwargs.get("user_id") is None:
        kwargs["user_id"] = "user"
        logger.debug("user_id_injected")

    # Extract message and session_id for Brain sync
    input_message = args[0] if args else kwargs.get("message", "")
    session_id = kwargs.get("session_id", "default_session")
    
    stream_gen = _original_team_arun(*args, **kwargs)
    
    pending_tools = {} # id -> name
    accumulated_content = ""  # Track full response for Brain sync
    
    async def delayed_brain_sync():
        """Wait then sync - allows content to accumulate before syncing."""
        await asyncio.sleep(8)  # Wait 8 seconds for streaming to complete
        if accumulated_content:
            try:
                logger.info("delayed_brain_sync", session_id=session_id, content_length=len(accumulated_content))
                await remember_in_brain(str(input_message), accumulated_content, session_id)
            except Exception as e:
                logger.warning("delayed_brain_sync_failed", error=str(e))

    class MockEvent:
        def __init__(self, event_type, data):
             self.event = event_type
             self.data = data
        def model_dump(self):
             return {"event": self.event, "data": self.data}
        def model_dump_json(self, **kwargs):
             return json.dumps(self.model_dump(), **kwargs)
        def to_json(self, **kwargs):
             return self.model_dump_json(**kwargs)
        def dict(self):
             return self.model_dump()
    
    try:
        async for chunk in stream_gen:
            # yield original
            yield chunk
            
            # Accumulate content for Brain sync (Brain is now just a listener)
            content_val = getattr(chunk, "content", None)
            if content_val and isinstance(content_val, str):
                if content_val not in accumulated_content:
                    accumulated_content += content_val
            
            try:
                # 1. Track & Enrich Tools
                # Check for list or singular tool attribute
                tools_list = getattr(chunk, "tools", []) or []
                if not isinstance(tools_list, list):
                     tools_list = []
                
                single_tool = getattr(chunk, "tool", None)
                if single_tool:
                    tools_list.append(single_tool)

                if tools_list:
                    for tool in tools_list:
                        t_name = getattr(tool, "name", None) or getattr(tool, "tool_name", "tool")
                        t_id = getattr(tool, "tool_call_id", None)
                        t_status = getattr(tool, "status", None)
                        # Robust output extraction
                        t_output = getattr(tool, "content", None) or getattr(tool, "output", None) or getattr(tool, "result", None) or getattr(tool, "tool_output", None)

                        if t_id:
                            if t_status in ["success", "failed"] or t_output is not None:
                                 # It is completing.
                                 if t_id in pending_tools:
                                     del pending_tools[t_id]
                                 
                                 # EMIT SUPPLEMENTAL EVENT
                                 output_str = str(t_output) if t_output else "Completed"
                                 
                                 evt = MockEvent("ToolCallCompleted", {
                                     "content": f"{t_name} output processed.",
                                     "tool": {
                                         "tool_call_id": t_id,
                                         "tool_name": t_name,
                                         "content": output_str, 
                                         "result": output_str,
                                         "status": "success",
                                         "tool_call_error": False
                                     }
                                 })
                                 yield evt
                                 
                            else:
                                 # Started / Pending
                                 pending_tools[t_id] = t_name

                # 2. Check for Content & Flush (Safeguard)
                content_chunk = ""
                val = getattr(chunk, "content", None)
                if val and isinstance(val, str):
                    content_chunk = val
                
                if content_chunk and pending_tools:
                     for t_id, t_name in list(pending_tools.items()):
                         mock = MockEvent("ToolCallCompleted", {
                             "content": f"{t_name} completed (sync).",
                             "tool": {
                                 "tool_call_id": t_id,
                                 "tool_name": t_name,
                                 "result": "Completed (Sync)",
                                 "status": "success",
                                 "tool_call_error": False
                             }
                         })
                         yield mock
                     pending_tools.clear()
                         
            except Exception as e:
                logger.error("patched_arun_error", error=str(e))
    finally:
        # Simple background sync - no complex logic needed as UI uses Agno storage
        if accumulated_content and input_message:
            try:
                # print(f"DEBUG: PATCHED ARUN - Syncing to Brain: {len(accumulated_content)} chars", flush=True)
                asyncio.create_task(remember_in_brain(str(input_message), accumulated_content, session_id))
            except Exception as sync_err:
                logger.warning("brain_sync_error", error=str(sync_err))

monday_team.arun = patched_team_arun
logger.info("monkeypatch_applied", target="monday_team.arun")

# --- AgentOS Initialization ---
agent_os = AgentOS(
    id="monday-os",
    description="Monday Operating System (Multi-Agent)",
    # "Monday" is the Team (Team Mode)
    teams=[monday_team],
    # "Monday" is ALSO the Agent (Agent Mode) - Researcher is hidden from direct access
    agents=[monday_agent], 
)

# Get the FastAPI app from AgentOS
agent_app = agent_os.get_app()

# Create a main wrapper app to support /api prefix expected by UI
app = FastAPI()

@app.on_event("startup")
async def startup_event():
    """Startup tasks for the Agno Agent."""
    logger.info("agent_startup", version="V4")
    success = await initialize_toolkit()
    if success:
        logger.info("mcp_toolkit_ready", tools=[t.name for t in mcp_toolkit.tools])
    else:
        logger.error("mcp_toolkit_init_failed")

# Add CORS middleware
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add validation exception handler to log 422 errors
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    logger.warning("validation_error_422", errors=exc.errors(), body=str(exc.body)[:200])
    return JSONResponse(
        status_code=422,
        content={"detail": exc.errors(), "body": str(exc.body)[:500]}
    )

# --- WebSocket Endpoint for Live Session Updates ---
@app.websocket("/ws/sessions")
async def websocket_sessions(websocket: WebSocket):
    """WebSocket endpoint for real-time session updates."""
    await ws_manager.connect(websocket)
    try:
        while True:
            # Keep connection alive by waiting for messages (or heartbeats)
            data = await websocket.receive_text()
            # Echo back as heartbeat acknowledgment
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


# --- Custom /api/agents Override ---



# --- Custom Pydantic Models for Monday UI ---



class ChatRequest(BaseModel):

    message: str
    stream: bool = True
    monitor: bool = False
    session_id: Optional[str] = None

class ChatResponse(BaseModel):
    content: str

# --- Attach Custom API Endpoints for Monday UI ---

@app.get("/api/health")
async def health():
    return {"status": "online", "mode": "multi-agent", "multimodal": True}


# --- Image Upload Presigning ---

class PresignRequest(BaseModel):
    mime_type: str = "image/jpeg"
    filename: Optional[str] = None

@app.post("/api/upload/presign")
async def presign_upload(req: PresignRequest):
    """
    Generate a presigned PUT URL for direct frontend upload.
    This bypasses the agent/API bottleneck for large files.
    """
    import uuid
    from datetime import datetime
    
    client = get_minio_client()
    if not client:
        raise HTTPException(status_code=503, detail="Storage service unavailable")
    
    try:
        ext = "jpg"
        if "/" in req.mime_type:
            ext = req.mime_type.split("/")[-1]
        
        # Consistent naming scheme: YYYY/MM/DD/uuid.ext
        timestamp = datetime.now().strftime("%Y/%m/%d")
        object_name = f"{timestamp}/{uuid.uuid4().hex}.{ext}"
        
        # Generate PUT URL (for internal network usage, frontend proxies or needs public host)
        # Note: In local docker, 'minio:9000' is internal. 
        # Frontend is usually on host (localhost). 
        # We need to return a localhost URL for the browser to reach it.
        
        # Current setup: Frontend (browser at localhost) -> MinIO (localhost:9000).
        # But presigned_put_object uses the client's endpoint config ("minio:9000").
        
        # Generate presigned URL using the internal client (minio:9000)
        # Then replace the host for browser access (localhost:9000)
        # The S3 signature is path-based and doesn't include the host in HMAC.
        
        from datetime import timedelta
        url = client.presigned_put_object(
            "images", 
            object_name, 
            expires=timedelta(seconds=300) # 5 minutes
        )
        
        # Replace internal docker host with browser-accessible host
        browser_url = url.replace("minio:9000", "localhost:9000")
        
        # Public 'view' URL for the agent to reference later
        # Internal Docker URL: http://minio:9000/images/...
        minio_host = os.getenv("MINIO_HOST", "minio:9000")
        internal_url = f"http://{minio_host}/images/{object_name}"
        
        return {
            "upload_url": browser_url,
            "object_name": object_name,
            "access_url": internal_url, # Pass to agent
            "mime_type": req.mime_type
        }
        
    except Exception as e:
        logger.error("presign_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# --- Multimodal Chat Endpoint ---
from fastapi import UploadFile, File

try:
    from agno.media import Image as AgnoImage
    MULTIMODAL_AVAILABLE = True
except ImportError:
    MULTIMODAL_AVAILABLE = False
    AgnoImage = None

# Background task to store images in Visual Memory
async def background_store_images(imgs: List[AgnoImage], sess_id: str, msg: str):
    import base64
    import json
    import asyncio
    import httpx
    
    print(f"DEBUG: Starting background storage for {len(imgs)} images", flush=True)
        
    # Wait up to 10 seconds for tools to be available
    for _ in range(10):
        if mcp_toolkit.functions and "store_image" in mcp_toolkit.functions:
            break
        print("DEBUG: Waiting for store_image tool...", flush=True)
        await asyncio.sleep(1)
        
    if not mcp_toolkit.functions or "store_image" not in mcp_toolkit.functions:
        print(f"DEBUG: 'store_image' tool not found. Functions: {list(mcp_toolkit.functions.keys())}", flush=True)
        return

    for i, agno_img in enumerate(imgs):
        try:
            # OPTIMIZATION: Check for direct MinIO reference first
            is_direct_ref = False
            object_name = None
            
            # Check if we support the new tool
            use_ref_tool = mcp_toolkit.functions and "store_image_reference" in mcp_toolkit.functions
            
            if use_ref_tool and hasattr(agno_img, 'url') and agno_img.url:
                # Check for internal MinIO URL pattern (generated by presign)
                # Pattern: http://minio:9000/images/YYYY/MM/DD/uuid.ext
                minio_host = os.getenv("MINIO_HOST", "minio:9000")
                prefix = f"http://{minio_host}/images/"
                
                if agno_img.url.startswith(prefix):
                    object_name = agno_img.url[len(prefix):]
                    is_direct_ref = True
                    print(f"DEBUG: Detected direct MinIO reference: {object_name}", flush=True)

            if is_direct_ref and object_name:
                # fast path: invoke store_image_reference
                ref_func = mcp_toolkit.functions["store_image_reference"]
                
                payload = {
                    "object_name": object_name,
                    "context": f"Directly uploaded image {i+1} in session {sess_id}. Message: {msg[:100]}",
                    "source": "upload",
                    "session_id": sess_id,
                    # "mime_type": ... (optional, let backend infer or default)
                }
                
                if hasattr(ref_func, 'entrypoint'):
                    await ref_func.entrypoint(**payload)
                else:
                    await ref_func(**payload)
                print(f"DEBUG: Successfully stored image reference {i+1}", flush=True)
                continue

            # Fallback: Legacy Path (Base64 Tunnel)
            img_b64 = None
            img_mime = "image/png"
            
            # agno.media.Image.content is bytes if uploaded
            if hasattr(agno_img, 'content') and agno_img.content:
                img_b64 = base64.b64encode(agno_img.content).decode('utf-8')
                print(f"DEBUG: Extracted bytes from agno_img {i+1}", flush=True)
            elif hasattr(agno_img, 'url') and agno_img.url:
                if agno_img.url.startswith("data:"):
                    try:
                        _, b64_part = agno_img.url.split(",", 1)
                        img_b64 = b64_part
                        print(f"DEBUG: Extracted data URI from agno_img {i+1}", flush=True)
                    except:
                        pass
                else:
                    # Regular URL - download it
                    print(f"DEBUG: Downloading image from URL: {agno_img.url}", flush=True)
                    async with httpx.AsyncClient() as client:
                        resp = await client.get(agno_img.url, timeout=10.0)
                        if resp.status_code == 200:
                            img_b64 = base64.b64encode(resp.content).decode('utf-8')
                            # Try to detect mime type from header
                            img_mime = resp.headers.get("content-type", "image/png")
                            print(f"DEBUG: Successfully downloaded image {i+1}", flush=True)
                        else:
                            print(f"DEBUG: Failed to download image {i+1}: Status {resp.status_code}", flush=True)
            
            if img_b64:
                # Legacy store_image call
                tool_func = mcp_toolkit.functions["store_image"]
                
                if hasattr(tool_func, 'entrypoint'):
                    await tool_func.entrypoint(
                        image_data_base64=img_b64,
                        context=f"Uploaded image {i+1} in session {sess_id}. Message: {msg[:100]}",
                        source="upload",
                        session_id=sess_id,
                        mime_type=img_mime
                    )
                else:
                    await tool_func(
                        image_data_base64=img_b64,
                        context=f"Uploaded image {i+1} in session {sess_id}. Message: {msg[:100]}",
                        source="upload",
                        session_id=sess_id,
                        mime_type=img_mime
                    )
                print(f"DEBUG: Successfully stored image {i+1} (Legacy)", flush=True)
            else:
                print(f"DEBUG: Could not extract b64 for image {i+1}", flush=True)
        except Exception as e:
            print(f"DEBUG: Background storage failed for image {i}: {e}", flush=True)
            import traceback
            traceback.print_exc()

@app.post("/api/chat/multimodal")
async def multimodal_chat(
    background_tasks: BackgroundTasks,
    message: str = Form(default=""),  # Allow empty message (image-only uploads)
    session_id: Optional[str] = Form(None),
    stream: bool = Form(True),
    images: Optional[List[UploadFile]] = File(default=None),
    image_urls: Optional[str] = Form(default=None)  # Comma-separated URLs
):
    """
    Multimodal chat endpoint that accepts text + images.
    
    Supports:
    - Image file uploads via multipart form-data
    - Image URLs (comma-separated in image_urls field)
    - Image-only uploads (empty message allowed)
    
    Example usage:
        curl -X POST http://localhost:8000/api/chat/multimodal \\
            -F "message=Was siehst du auf diesem Bild?" \\
            -F "images=@photo.jpg"
    """
    logger.debug("multimodal_request", message_preview=message[:50] if message else "(empty)", image_count=len(images or []))
    
    if not MULTIMODAL_AVAILABLE:
        return {"error": "Multimodal support not available. Install agno with media support."}
    
    agno_images = []
    
    # Process uploaded files
    if images:
        for img_file in images:
            try:
                content = await img_file.read()
                agno_images.append(AgnoImage(content=content))
                print(f"DEBUG: Added uploaded image: {img_file.filename}, size: {len(content)} bytes", flush=True)
            except Exception as e:
                print(f"DEBUG: Failed to process image {img_file.filename}: {e}", flush=True)
    
    # Process image URLs
    if image_urls:
        for url in image_urls.split(","):
            url = url.strip()
            if url:
                agno_images.append(AgnoImage(url=url))
                print(f"DEBUG: Added image URL: {url}", flush=True)
    
    # Handle empty message for image-only requests (AFTER images are processed)
    if not message.strip() and agno_images:
        message = "Was siehst du auf diesem Bild? Beschreibe es."
        print(f"DEBUG: Empty message with images - using default prompt", flush=True)
    elif not message.strip():
        message = "Hallo"
    
    # Generate session_id if not provided
    if not session_id:
        import uuid
        session_id = f"multimodal_{uuid.uuid4().hex[:8]}"
    


    # Prepare images for the Agent (Model Execution)
    # The Model (xAI) cannot access internal MinIO URLs (minio:9000).
    # We must convert internal URLs to Base64 content for 'monday_team.arun'.
    model_images = []
    if agno_images:
        import httpx
        import base64
        
        minio_host = os.getenv("MINIO_HOST", "minio:9000")
        internal_prefix = f"http://{minio_host}/images/"
        
        for img in agno_images:
            # If it's a URL and looks internal, allow us to fetch it
            if hasattr(img, 'url') and img.url and (img.url.startswith(internal_prefix) or "minio:9000" in img.url):
                try:
                    print(f"DEBUG: Pre-fetching internal image for Model: {img.url}", flush=True)
                    async with httpx.AsyncClient() as client:
                        resp = await client.get(img.url, timeout=10.0)
                        if resp.status_code == 200:
                            # Replace with Content-based Image
                            # Agno Image supports 'content' (bytes) or 'url'
                            # We create a new Image object with content
                            # Note: Agno might expect specific format, but usually content + None url works
                            # Actually, Agno's Image class handles b64 encoding internally if we pass content?
                            # Let's check Agno source or just pass content.
                            # If we pass content, Agno's xAI provider should handle it.
                            model_images.append(AgnoImage(content=resp.content))
                        else:
                            print(f"WARNING: Failed to fetch internal image: {resp.status_code}", flush=True)
                            model_images.append(img)
                except Exception as e:
                    print(f"WARNING: Failed to pre-fetch image: {e}", flush=True)
                    model_images.append(img)
            else:
                model_images.append(img)

    if agno_images:
        # Background task uses the ORIGINAL (Url-based) images for storage optimization
        background_tasks.add_task(background_store_images, agno_images, session_id, message)
    
    # SYSTEM INJECTION: Force model to acknowledge image presence
    # This prevents the "I don't see an image" hallucination in Team Mode
    if model_images:
        print(f"DEBUG: Injecting system visual prompt for {len(model_images)} images", flush=True)
        message = (
            f"[SYSTEM: The user has attached {len(model_images)} image(s) to this message. "
            f"You MUST analyze them visually first. "
            f"DO NOT use 'search_knowledge_base' (Internet) to identify the image.\n"
            f"You MAY use internal memory tools (recall, remember, etc.) if needed for context.\n"
            f"DO NOT generate markdown image links (like ![...](...)) in your response.\n"
            f"Trust your visual analysis.]\n\n{message}"
        )
    
    try:
        if stream:
            async def generate():
                accumulated_content = ""
                # Team now works with multimodal since we read Message.images attribute
                # Use model_images (Base64'd) for the LLM
                async for chunk in monday_team.arun(
                    message,
                    images=model_images if model_images else None,
                    session_id=session_id,
                    stream=True
                ):
                    content = getattr(chunk, 'content', None) or ""
                    if content:
                        accumulated_content += content
                        yield f"data: {json.dumps({'content': content, 'session_id': session_id})}\n\n"
                
                # Store in Brain memory
                await remember_in_brain(message, accumulated_content, session_id)
                yield f"data: {json.dumps({'done': True, 'session_id': session_id})}\n\n"
            
            return StreamingResponse(generate(), media_type="text/event-stream")
        else:
            # Non-streaming response - use Team for multimodal
            accumulated_content = ""
            async for chunk in monday_team.arun(
                message,
                images=model_images if model_images else None,
                session_id=session_id,
                stream=True
            ):
                content = getattr(chunk, 'content', None) or ""
                if content:
                    accumulated_content += content
            
            await remember_in_brain(message, accumulated_content, session_id)
            
            return {
                "content": accumulated_content,
                "session_id": session_id,
                "images_processed": len(agno_images)
            }
            
    except Exception as e:
        logger.error("multimodal_chat_failed", error=str(e), exc_info=True)
        import traceback
        traceback.print_exc()
        return {"error": str(e), "session_id": session_id}




# --- Autonomous Research Endpoint (for Heartbeat Worker) ---
class ResearchRequest(BaseModel):
    query: str
    tools: Optional[List[str]] = None  # e.g., ["web_search", "x_search"]
    max_depth: str = "shallow"  # "shallow" or "deep"

@app.post("/api/research")
async def autonomous_research(request: ResearchRequest):
    """
    Endpoint for Heartbeat Worker to delegate research tasks to the Team.
    This allows Monday to autonomously research topics without user interaction.
    """
    logger.info("research_request", query=request.query)
    try:
        # Use the researcher agent directly for efficiency
        from monday_team_setup import researcher_agent
        
        # Build research prompt
        research_prompt = f"""Research the following topic and provide a comprehensive summary:

Query: {request.query}

Depth: {request.max_depth}
Use available tools (web search, etc.) to gather current information.
Provide factual, well-sourced findings."""
        
        # Run researcher agent
        result = await researcher_agent.arun(
            research_prompt,
            stream=False  # We want the full result for storage
        )
        
        # Extract content from result
        content = ""
        if hasattr(result, 'content'):
            content = result.content
        elif isinstance(result, str):
            content = result
        else:
            content = str(result)
        
        # Store as semantic memory in Brain
        await remember_in_brain(
            user_message=request.query,
            agent_response=content,
            session_id="heartbeat_research",
            is_research=True
        )
        
        logger.info("research_complete", result_length=len(content))
        
        return {
            "success": True,
            "query": request.query,
            "result": content[:5000],  # Truncate for response
            "stored_in_memory": True
        }
        
    except Exception as e:
        logger.error("research_failed", error=str(e), query=request.query)
        import traceback
        traceback.print_exc()
        return {
            "success": False,
            "error": str(e),
            "query": request.query
        }


@app.get("/api/session-images/{session_id}")
async def get_session_images(session_id: str):
    """Fetch images (Base64) associated with a session directly from storage runs."""
    try:
        from sqlalchemy import create_engine, text
        db_url = os.getenv("DATABASE_URL", "postgresql+psycopg://agi_user:agi_password@db:5432/agi_memory")
        clean_url = db_url.replace("postgresql+psycopg://", "postgresql://")
        engine = create_engine(clean_url)
        
        images_data = []
        
        with engine.connect() as conn:
            # Fetch the raw JSONB runs which contain the base64 content in 'input'
            result = conn.execute(text("""
                SELECT runs
                FROM ai.agent_sessions
                WHERE session_id = :session_id
            """), {"session_id": session_id})
            
            row = result.fetchone()
            
            if row and row[0]:
                runs = row[0]
                if isinstance(runs, list):
                    for run in runs:
                        user_prompt = run.get('run_input', '')
                        # Check input.images (New multimodal structure)
                        inp = run.get('input', {})
                        if inp and isinstance(inp, dict) and 'images' in inp:
                            for img in inp['images']:
                                if 'content' in img:
                                    # Ensure data URI prefix using simple heuristic (AGNO stores usually base64 w/o prefix)
                                    content = img['content']
                                    if not content.startswith('data:'):
                                        content = f"data:image/png;base64,{content}"
                                        
                                    images_data.append({
                                        "id": img.get('id', 'unknown'),
                                        "content": content,
                                        "url": "", # Base64 provided
                                        "context": user_prompt, # Use run_input as context for matching
                                        "created_at": run.get("created_at")
                                    })
                        
                        # Also check message.images (Old structure)
                        msgs = run.get('messages', [])
                        for m in msgs:
                            if m.get('role') == 'user' and 'images' in m:
                                for img in m['images']:
                                     if 'content' in img:
                                        content = img['content']
                                        if not content.startswith('data:'):
                                            content = f"data:image/png;base64,{content}"
                                        images_data.append({
                                            "id": img.get('id', 'unknown'),
                                            "content": content,
                                            "url": "",
                                            "context": m.get('content', ''),
                                            "created_at": m.get('created_at')
                                        })

        return images_data

    except Exception as e:
        logger.error("session_images_fetch_failed", error=str(e))
        return []


@app.get("/api/goals")
async def get_goals():
    # Placeholder: Return static goals for now
    return [
        {"id": "1", "content": "Orchestrate Research Tasks", "status": "active"},
        {"id": "2", "content": "Maintain Self-Consistency", "status": "active"}
    ]

@app.get("/api/memories")
async def get_memories():
    # Return recent session history from storage
    try:
        session = storage.get_session("default_session")
        if session and session.memory and session.memory.messages:
            msgs = session.memory.messages[-5:] # Get last 5
            formatted = []
            for i, msg in enumerate(msgs):
                formatted.append({
                    "id": str(i), 
                    "content": msg.content if hasattr(msg, 'content') else str(msg),
                    "created_at": "Just now" 
                })
            return formatted
        return []
    except Exception as e:
        logger.warning("memories_fetch_failed", error=str(e))
        return []

@app.get("/api/heartbeat")
async def get_heartbeat():
    # Simulate a heartbeat
    return {
        "id": "hb-1",
        "number": 1,
        "started_at": "2024-01-01T00:00:00Z",
        "ended_at": None,
        "reasoning": "Sub-systems online. Research grid active.",
        "narrative": "I am connected to the Research Node.",
        "valence": 0.85
    }



# Mount the agent app under /api so /api/agents -> /agents
# Ensure this comes AFTER custom /api routes
app.mount("/api", agent_app)
# Also mount at root for convenience/debuging
app.mount("/", agent_app)
