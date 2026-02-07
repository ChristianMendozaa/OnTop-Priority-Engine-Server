import requests
import json

BASE_URL = "http://127.0.0.1:8000"

def test_latest_results():
    print("Testing GET /latest-results...")
    try:
        res = requests.get(f"{BASE_URL}/latest-results", timeout=5)
        print(f"Status: {res.status_code}")
        if res.status_code == 200:
            data = res.json()
            print(f"Success! Data keys: {list(data.keys())}")
            return data
        else:
            print(f"Failed: {res.text}")
            return None
    except Exception as e:
        print(f"Connection failed: {e}")
        return None

def test_conversation(ticket_id):
    print(f"\nTesting GET /tickets/{ticket_id}/conversation...")
    try:
        res = requests.get(f"{BASE_URL}/tickets/{ticket_id}/conversation")
        print(f"Status: {res.status_code}")
        if res.status_code == 200:
            data = res.json()
            print("Success! Messages count:", len(data.get('messages', [])))
        elif res.status_code == 404:
            print("Ticket not found (expected if ID is invalid)")
        else:
            print(f"Failed: {res.status_code} - {res.text}")
    except Exception as e:
        print(f"Connection failed: {e}")

if __name__ == "__main__":
    results = test_latest_results()
    if results and results.get('results'):
        first_ticket = results['results'][0]['ticket_id']
        test_conversation(first_ticket)
    elif results:
        print("\nNo tickets in latest results to test conversation.")
    else:
        print("\nCould not get latest results.")
