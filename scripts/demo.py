"""Walk through one refund against the local containers: python scripts/demo.py"""
import subprocess
import time
from pathlib import Path

import httpx

env = dict(line.split("=", 1) for line in Path(".env.local").read_text().split())
api = httpx.Client(base_url="http://127.0.0.1:8080", timeout=60)
alice = {"X-API-Token": env["ALICE_TOKEN"]}
staff = {"X-API-Token": env["STAFF_TOKEN"]}


def step(title, response):
    print(f"\n# {title}\nHTTP {response.status_code} {response.json()}")
    return response.json()


new = step("Customer asks for a refund", api.post("/requests", headers=alice, json={
    "order_id": "A-1002", "message": "The helmet strap snapped the first time I used it. I want my money back."}))
rid = new["id"]
waiting = api.get(f"/requests/{rid}", headers=staff).json()
print(f"\n# Staff sees the proposed action\n{waiting['action']}")
step("Customer tries to approve it",
     api.post(f"/requests/{rid}/approve", headers=alice, json={"action_digest": waiting["action_digest"]}))

print("\n# The API container restarts while the request waits")
subprocess.run(["docker", "restart", "wf-api"], check=True, capture_output=True)
for _ in range(60):
    try:
        api.get("/health").raise_for_status()
        break
    except httpx.HTTPError:
        time.sleep(1)

done = step("Staff approves", api.post(f"/requests/{rid}/approve", headers=staff,
                                       json={"action_digest": waiting["action_digest"]}))
print(f"state={done['state']} outcome={done['outcome']}")
step("Staff approves again", api.post(f"/requests/{rid}/approve", headers=staff,
                                      json={"action_digest": waiting["action_digest"]}))
step("Customer reads the result", api.get(f"/requests/{rid}", headers=alice))
print("\n# History")
for event in api.get(f"/requests/{rid}/events", headers=staff).json():
    print(f"  {event['actor']:7} {event['from_state'] or '-':18} -> {event['to_state']}")
