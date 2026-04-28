import asyncio
import os
import json
from dotenv import load_dotenv

load_dotenv()

# Mock imports/setup
from monday_team_setup import monday_team

async def main():
    print("DEBUG: Starting Team Stream Debug...")
    # Simple query using tools
    query = "Wie ist das Wetter in London?"
    
    stream = monday_team.arun(query, stream=True)
    
    async for chunk in stream:
        print(f"\n--- CHUNK TYPE: {type(chunk)} ---")
        # Try to print dict representation or dir
        try:
            if hasattr(chunk, "model_dump"):
                print(json.dumps(chunk.model_dump(), indent=2, default=str))
            elif hasattr(chunk, "__dict__"):
                print(json.dumps(chunk.__dict__, indent=2, default=str))
            else:
                print(str(chunk))
        except Exception as e:
            print(f"Error printing chunk: {e}")
            print(str(chunk))

if __name__ == "__main__":
    asyncio.run(main())
