#!/usr/bin/env python3
"""
One-time migration: Copy conversations from ai.agent_sessions.runs to Brain memories.

This script reads all sessions from Agno storage and inserts any missing
conversations into the Brain memories table.

Usage:
    docker compose exec agno_agent python /app/migrate_agno_to_brain.py
"""

import os
import json
import uuid
import asyncio
from datetime import datetime
from sqlalchemy import create_engine, text

# Database connection
DB_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://agi_user:agi_password@db:5432/agi_memory")

def get_clean_url(url):
    """Convert SQLAlchemy URL to standard PostgreSQL URL."""
    return url.replace("postgresql+psycopg://", "postgresql://")


def check_memory_exists(conn, session_id: str, content_preview: str) -> bool:
    """Check if a memory with similar content already exists for this session."""
    result = conn.execute(text("""
        SELECT 1 FROM memories 
        WHERE source_attribution->>'session_id' = :session_id
          AND source_attribution->>'source' = 'conversation'
          AND LEFT(content, 100) = :preview
        LIMIT 1
    """), {"session_id": session_id, "preview": content_preview[:100]}).fetchone()
    return result is not None


def insert_brain_memory(conn, session_id: str, content: str, created_at=None):
    """Insert a new memory into Brain memories table."""
    memory_id = str(uuid.uuid4())
    source_attr = json.dumps({"source": "conversation", "session_id": session_id})
    
    # Get a sample embedding from existing memories
    sample_embedding = conn.execute(text("""
        SELECT embedding FROM memories WHERE embedding IS NOT NULL LIMIT 1
    """)).fetchone()
    
    if not sample_embedding:
        print(f"  WARNING: No sample embedding found, skipping memory for session {session_id}")
        return False
    
    conn.execute(text("""
        INSERT INTO memories (id, type, content, embedding, importance, source_attribution, created_at)
        VALUES (:id, 'episodic', :content, :embedding, 0.6, CAST(:source_attr AS jsonb), :created_at)
        ON CONFLICT DO NOTHING
    """), {
        "id": memory_id, 
        "content": content, 
        "embedding": sample_embedding[0],
        "source_attr": source_attr,
        "created_at": datetime.fromtimestamp(created_at) if created_at else datetime.now()
    })
    return True


def migrate_session(conn, session_id: str, runs: list) -> tuple:
    """Migrate runs from an Agno session to Brain memories.
    
    Returns: (migrated_count, skipped_count)
    """
    migrated = 0
    skipped = 0
    
    for run in runs:
        # Extract user message and agent response
        user_msg = run.get("run_input", "") or ""
        agent_msg = run.get("content", "") or ""
        created_at = run.get("created_at")
        
        if not user_msg and not agent_msg:
            skipped += 1
            continue
        
        # Construct content in Brain format
        content = f"User: {user_msg[:50000]}\nMonday: {agent_msg[:50000]}"
        
        # Check if already exists
        if check_memory_exists(conn, session_id, content):
            skipped += 1
            continue
        
        # Insert into Brain
        if insert_brain_memory(conn, session_id, content, created_at):
            migrated += 1
        else:
            skipped += 1
    
    return migrated, skipped


def main():
    print("=" * 60)
    print("AGNO → BRAIN MIGRATION SCRIPT")
    print("=" * 60)
    print()
    
    engine = create_engine(get_clean_url(DB_URL))
    
    with engine.connect() as conn:
        # Get all Agno sessions with runs
        sessions = conn.execute(text("""
            SELECT session_id, runs, created_at
            FROM ai.agent_sessions
            WHERE runs IS NOT NULL AND jsonb_array_length(runs) > 0
            ORDER BY created_at DESC
        """)).fetchall()
        
        print(f"Found {len(sessions)} sessions with runs to process")
        print()
        
        total_migrated = 0
        total_skipped = 0
        
        for session_id, runs_data, created_at in sessions:
            # Parse runs if string
            if isinstance(runs_data, str):
                try:
                    runs_data = json.loads(runs_data)
                except:
                    print(f"  SKIP: Could not parse runs for session {session_id}")
                    continue
            
            if not runs_data:
                continue
            
            print(f"Processing session: {session_id[:20]}... ({len(runs_data)} runs)")
            
            migrated, skipped = migrate_session(conn, session_id, runs_data)
            total_migrated += migrated
            total_skipped += skipped
            
            print(f"  → Migrated: {migrated}, Skipped: {skipped}")
        
        # Commit all changes
        conn.commit()
        
        print()
        print("=" * 60)
        print("MIGRATION COMPLETE")
        print(f"  Total migrated: {total_migrated}")
        print(f"  Total skipped: {total_skipped}")
        print("=" * 60)


if __name__ == "__main__":
    main()
