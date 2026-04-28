import urllib.request
import json

try:
    print("Sending GET request to http://localhost:8000/api/sessions...")
    with urllib.request.urlopen("http://localhost:8000/api/sessions") as response:
        print(f"Status: {response.status}")
        body = response.read().decode('utf-8')
        data = json.loads(body)
        print(f"Sessions Found: {len(data.get('data', []))}")
        print(f"Sessions Found: {len(data.get('data', []))}")
        for i, sess in enumerate(data.get('data', [])):
             print(f"--- Session {i} ({sess.get('source', 'unknown')}) ---")
             print(json.dumps(sess, indent=2))
        else:
            if not data.get('data'):
                print("Response Data:", body)
except Exception as e:
    print(f"Error: {e}")
