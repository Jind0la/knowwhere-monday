import os
import asyncio
from sqlalchemy import create_engine, text

def check_db():
    db_url = os.getenv("DATABASE_URL", "postgresql+psycopg://agi_user:agi_password@db:5432/agi_memory")
    clean_url = db_url.replace("postgresql+psycopg://", "postgresql://")
    engine = create_engine(clean_url)
    
    print(f"Connecting to {clean_url}...")
    with engine.connect() as conn:
        print("Checking 'memories' table...")
        rows = conn.execute(text("SELECT id, content, created_at, source_attribution FROM memories ORDER BY created_at DESC LIMIT 5")).fetchall()
        print(f"Found {len(rows)} memories.")
        for r in rows:
            print(f"--- ID: {r[0]} ---")
            print(f"Created: {r[2]}")
            print(f"Attrib: {r[3]}")
            print(f"Content Preview: {r[1][:100]}")
            print("-------------------")
            
        print("\nChecking 'ai.agent_sessions' table...")
        try:
            sess_rows = conn.execute(text("SELECT session_id, agent_id, team_id, created_at FROM ai.agent_sessions ORDER BY created_at DESC LIMIT 5")).fetchall()
            print(f"Found {len(sess_rows)} Agno sessions.")
            for r in sess_rows:
                 print(f"Session: {r[0]} | Agent: {r[1]} | Team: {r[2]}")
        except Exception as e:
            print(f"Could not query agent_sessions: {e}")

if __name__ == "__main__":
    check_db()
