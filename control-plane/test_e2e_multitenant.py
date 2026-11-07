import sys
from pathlib import Path
from fastapi.testclient import TestClient

# Ensure control-plane is in sys.path
sys.path.insert(0, str(Path(__file__).parent))

from app.main import app
from app.db import init_db

def test_full_multitenant_flow():
    # Clean slate initialization
    init_db(seed=False)
    client = TestClient(app)

    print("\n--- 1. Testing Health Endpoint ---")
    res = client.get("/health")
    assert res.status_code == 200, res.text
    print("[PASS] Health OK:", res.json())

    print("\n--- 2. Testing Alice Signup (Acme Corp) ---")
    alice_data = {
        "full_name": "Alice Smith",
        "email": "alice@acme.com",
        "password": "supersecretpassword123",
        "workspace_name": "Acme Corp"
    }
    res = client.post("/api/v1/auth/signup", json=alice_data)
    assert res.status_code == 201, res.text
    alice_auth = res.json()
    alice_token = alice_auth["token"]
    alice_team_id = alice_auth["workspaces"][0]["id"]
    print(f"[PASS] Alice registered. Workspace ID: {alice_team_id}, Token: {alice_token[:10]}...")

    print("\n--- 3. Testing Alice /auth/me ---")
    headers_alice = {"Authorization": f"Bearer {alice_token}"}
    res = client.get("/api/v1/auth/me", headers=headers_alice)
    assert res.status_code == 200, res.text
    me_data = res.json()
    assert me_data["user"]["email"] == "alice@acme.com"
    assert me_data["workspaces"][0]["name"] == "Acme Corp"
    print("[PASS] /auth/me confirmed for Alice.")

    print("\n--- 4. Testing Deploying Small Software (TeamPulse) in Acme Corp ---")
    sample_code = """from fastapi import FastAPI
app = FastAPI()
@app.get("/")
def home():
    return {"status": "ok", "app": "Acme TeamPulse"}
"""
    app_data = {
        "team_id": alice_team_id,
        "name": "Acme TeamPulse",
        "slug": "acme-teampulse",
        "runtime": "python",
        "description": "Acme internal team distribution tracker",
        "code": sample_code,
        "is_public": True
    }
    res = client.post("/api/v1/apps", json=app_data, headers=headers_alice)
    assert res.status_code == 201, res.text
    deployed_app = res.json()
    assert deployed_app["slug"] == "acme-teampulse"
    print(f"[PASS] App deployed: {deployed_app['name']} (URL: {deployed_app['live_url']})")

    print("\n--- 5. Testing Alice Listing Apps ---")
    res = client.get(f"/api/v1/apps?team_id={alice_team_id}", headers=headers_alice)
    assert res.status_code == 200
    apps_list = res.json()
    assert len(apps_list) == 1
    assert apps_list[0]["slug"] == "acme-teampulse"
    print(f"[PASS] Alice sees 1 app: {apps_list[0]['name']}")

    print("\n--- 6. Testing Bob Signup (Globex Inc) ---")
    bob_data = {
        "full_name": "Bob Jones",
        "email": "bob@globex.com",
        "password": "globexpassword456",
        "workspace_name": "Globex Inc"
    }
    res = client.post("/api/v1/auth/signup", json=bob_data)
    assert res.status_code == 201, res.text
    bob_auth = res.json()
    bob_token = bob_auth["token"]
    bob_team_id = bob_auth["workspaces"][0]["id"]
    headers_bob = {"Authorization": f"Bearer {bob_token}"}
    print(f"[PASS] Bob registered. Workspace ID: {bob_team_id}")

    print("\n--- 7. Testing Strict Multi-Tenant Isolation ---")
    # Bob should see 0 apps in his workspace
    res = client.get(f"/api/v1/apps?team_id={bob_team_id}", headers=headers_bob)
    assert res.status_code == 200
    assert len(res.json()) == 0
    print("[PASS] Bob sees 0 apps in Globex Inc.")

    # Bob should NOT be able to deploy into Alice's workspace (Acme Corp)
    trespass_data = {
        "team_id": alice_team_id,
        "name": "Malicious App",
        "slug": "malicious",
        "runtime": "python",
        "code": "print('fail')",
        "is_public": True
    }
    res = client.post("/api/v1/apps", json=trespass_data, headers=headers_bob)
    assert res.status_code == 403, f"Expected 403 Forbidden, got {res.status_code}"
    print("[PASS] Security Isolation Verified: Bob blocked (403) from deploying into Acme Corp!")

    print("\n--- 8. Testing Team Member Invitation ---")
    invite_data = {
        "display_name": "Charlie Engineer",
        "email": "charlie@acme.com",
        "role": "collaborator"
    }
    res = client.post(f"/api/v1/teams/{alice_team_id}/members", json=invite_data, headers=headers_alice)
    assert res.status_code == 201, res.text
    print("[PASS] Charlie invited as collaborator by Alice.")

    res = client.get(f"/api/v1/teams/{alice_team_id}/members", headers=headers_alice)
    assert res.status_code == 200
    members = res.json()
    assert len(members) == 2 # Alice (owner) + Charlie (collaborator)
    print(f"[PASS] Acme Corp members confirmed ({len(members)} members): {[m['display_name'] for m in members]}")

    print("\n--- 9. Testing Logout ---")
    res = client.post("/api/v1/auth/logout", headers=headers_alice)
    assert res.status_code == 200
    res = client.get("/api/v1/auth/me", headers=headers_alice)
    assert res.status_code == 401
    print("[PASS] Logout verified: session invalidated.")

    print("\n=======================================================")
    print(" ALL MULTI-TENANT GLOBAL SAAS TESTS PASSED 100%! ")
    print("=======================================================\n")

if __name__ == "__main__":
    test_full_multitenant_flow()
