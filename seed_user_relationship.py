
import asyncio
import os
import asyncpg
from dotenv import load_dotenv

async def seed_relationship():
    load_dotenv("Brain/.env")
    
    db_host = os.getenv("POSTGRES_HOST", "localhost")
    db_port = os.getenv("POSTGRES_PORT", "5433")
    db_name = os.getenv("POSTGRES_DB", "agi_db")
    db_user = os.getenv("POSTGRES_USER", "agi_user")
    db_password = os.getenv("POSTGRES_PASSWORD", "agi_password")
    
    dsn = f"postgresql://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"
    print(f"Connecting to {dsn}...")

    conn = await asyncpg.connect(dsn)
    try:
        # 1. Ensure SelfNode exists
        await conn.execute("SELECT ensure_self_node()")
        
        # 2. Find the episodic memory ID for Nimar
        memory_id = await conn.fetchval("SELECT id FROM memories WHERE content ILIKE '%Nimar Moradbakhti%' LIMIT 1")
        
        if not memory_id:
            print("Could not find Nimar's memory to link.")
            return

        print(f"Found memory: {memory_id}")

        # 3. Create SignificantHuman node and link to Self via Cypher
        # We use a custom Cypher query to ensure exact labels
        cypher_query = f"""
        LOAD 'age';
        SET search_path = ag_catalog, public;
        SELECT * FROM cypher('memory_graph', $q$
            MATCH (s:SelfNode {{key: 'self'}})
            MERGE (u:SignificantHuman {{name: 'Nimar', full_name: 'Nimar Moradbakhti'}})
            MERGE (s)-[r:KNOWS {{relationship: 'user', strength: 1.0}}]->(u)
            SET u.details_memory_id = '{memory_id}'
            RETURN u
        $q$) as (result agtype);
        """
        await conn.execute(cypher_query)
        print("Successfully seeded relationship in graph.")

    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(seed_relationship())
