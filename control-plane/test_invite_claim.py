import os
import sys
import tempfile
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DATA_DIR"] = _TEMP_DIR.name
os.environ["SIGNUP_OPEN"] = "false"
os.environ["ADMIN_EMAILS"] = "admin@acme.com"
os.environ["ALLOW_RAW_CODE"] = "false"

sys.path.insert(0, str(Path(__file__).parent))

from fastapi.testclient import TestClient  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.runner import runner  # noqa: E402


def test_invite_claim_flow():
    with TestClient(app) as client:
        # Random stranger is blocked while sign-ups are invite-only
        res = client.post("/api/v1/auth/signup", json={
            "full_name": "Eve Stranger", "email": "eve@evil.com",
            "password": "password123", "workspace_name": "Evil Inc"})
        assert res.status_code == 403, res.text

        # Admin can sign up
        res = client.post("/api/v1/auth/signup", json={
            "full_name": "Admin User", "email": "admin@acme.com",
            "password": "adminpassword1", "workspace_name": "Acme"})
        assert res.status_code == 201, res.text
        auth = res.json()
        team_id = auth["workspaces"][0]["id"]
        headers = {"Authorization": f"Bearer {auth['token']}"}

        # Admin invites Bob; Bob cannot log in yet (empty password)
        res = client.post(f"/api/v1/teams/{team_id}/members", headers=headers,
                          json={"display_name": "Bob", "email": "bob@acme.com", "role": "collaborator"})
        assert res.status_code == 201, res.text
        res = client.post("/api/v1/auth/login", json={"email": "bob@acme.com", "password": ""})
        assert res.status_code in (401, 422), res.text

        # Bob claims the invite (no workspace name needed)
        res = client.post("/api/v1/auth/signup", json={
            "full_name": "Bob Builder", "email": "bob@acme.com", "password": "bobpassword1"})
        assert res.status_code == 201, res.text
        bob = res.json()
        assert len(bob["workspaces"]) == 1 and bob["workspaces"][0]["id"] == team_id
        assert bob["user"]["display_name"] == "Bob Builder"

        # Claiming twice is rejected, and Bob can now log in with his password
        res = client.post("/api/v1/auth/signup", json={
            "full_name": "Mallory", "email": "bob@acme.com", "password": "otherpassword1"})
        assert res.status_code in (400, 403), res.text
        res = client.post("/api/v1/auth/login", json={"email": "bob@acme.com", "password": "bobpassword1"})
        assert res.status_code == 200, res.text
        res = client.post("/api/v1/auth/login", json={"email": "bob@acme.com", "password": "otherpassword1"})
        assert res.status_code == 401, res.text

        # A user who exists but was never invited anywhere cannot be claimed
        res = client.post("/api/v1/auth/signup", json={
            "full_name": "Eve", "email": "eve@evil.com", "password": "password123"})
        assert res.status_code == 403, res.text
        print("[PASS] invite-claim flow")


if __name__ == "__main__":
    try:
        test_invite_claim_flow()
    finally:
        runner.shutdown_all()
        engine.dispose()
        _TEMP_DIR.cleanup()
