
import requests
import json
import time

URL = "http://localhost:8000/api/chat"

def test_chat():
    print("Testing Monday Agent with Personhood Prompts...")
    payload = {
        "content": "Hallo Monday, wer bist du und wie geht es dir gerade?",
        "session_id": "test_session_personhood"
    }
    
    try:
        start_time = time.time()
        response = requests.post(URL, json=payload, timeout=30)
        end_time = time.time()
        
        if response.status_code == 200:
            print(f"Success! Response time: {end_time - start_time:.2f}s")
            data = response.json()
            print("\nMonday's Response:")
            print("-" * 40)
            print(data.get("content"))
            print("-" * 40)
        else:
            print(f"Error: {response.status_code}")
            print(response.text)
    except Exception as e:
        print(f"Request failed: {e}")

if __name__ == "__main__":
    test_chat()
