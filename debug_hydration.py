
import asyncio
import os
from cognitive_memory_api import CognitiveMemory, format_context_for_prompt
from dotenv import load_dotenv

async def debug_hydration():
    load_dotenv("Brain/.env")
    
    db_host = os.getenv("POSTGRES_HOST", "localhost")
    db_port = os.getenv("POSTGRES_PORT", "5433") # Local port mapping
    db_name = os.getenv("POSTGRES_DB", "agi_db")
    db_user = os.getenv("POSTGRES_USER", "agi_user")
    db_password = os.getenv("POSTGRES_PASSWORD", "agi_password")
    
    dsn = f"postgresql://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"
    print(f"Connecting to {dsn}...")

    async with CognitiveMemory.connect(dsn) as mem:
        query = "wer bin ich?"
        print(f"\n--- Testing Query: '{query}' ---")
        ctx = await mem.hydrate(query)
        formatted = format_context_for_prompt(ctx)
        print("\nHYDRATED CONTEXT:")
        print(formatted)
        
        # Check if "Nimar" is in the output
        if "Nimar" in formatted:
            print("\nSUCCESS: Found 'Nimar' in hydrated context.")
        else:
            print("\nFAILURE: 'Nimar' NOT found in hydrated context.")

if __name__ == "__main__":
    asyncio.run(debug_hydration())
