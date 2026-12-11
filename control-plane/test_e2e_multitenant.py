import os
import sys
import tempfile
from pathlib import Path

# Point DATA_DIR at an isolated temp directory before importing app modules
_TEMP_DIR = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DATA_DIR"] = _TEMP_DIR.name
os.environ["SIGNUP_OPEN"] = "true"
os.environ["ALLOW_RAW_CODE"] = "false"

# Ensure control-plane is in sys.path
sys.path.insert(0, str(Path(__file__).parent))

from fastapi.testclient import TestClient  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.runner import runner  # noqa: E402


def test_full_multitenant_flow():
    with TestClient(app) as client:
        print("\n--- 1. Testing Health Endpoint ---")
        res = client.get("/health")
        assert res.status_code == 200, res.text
        print("[PASS] Health OK:", res.json())

        print("\n--- 2. Testing Templates & Unauthenticated Blocking ---")
        res = client.get("/api/v1/templates")
        assert res.status_code == 200, res.text
        templates = res.json()
        assert len(templates) >= 4
        print(f"[PASS] Loaded {len(templates)} clean-slate templates.")

        res = client.get("/api/v1/apps")
        assert res.status_code == 401
        print("[PASS] Unauthenticated /api/v1/apps blocked with 401.")

        print("\n--- 3. Testing Alice Signup (Acme Corp) ---")
        alice_data = {
            "full_name": "Alice Smith",
            "email": "alice@acme.com",
            "password": "supersecretpassword123",
            "workspace_name": "Acme Corp",
        }
        res = client.post("/api/v1/auth/signup", json=alice_data)
        assert res.status_code == 201, res.text
        alice_auth = res.json()
        alice_token = alice_auth["token"]
        alice_team_id = alice_auth["workspaces"][0]["id"]
        headers_alice = {"Authorization": f"Bearer {alice_token}"}
        print(f"[PASS] Alice registered. Workspace ID: {alice_team_id}")

        print("\n--- 4. Testing Non-Coder Plain-English App Generator ---")
        res = client.post(
            "/api/v1/apps/generate",
            json={"prompt": "Track daily sales leads, deal value, and assigned sales reps"},
            headers=headers_alice,
        )
        assert res.status_code == 200, res.text
        gen = res.json()
        assert gen["runtime"] == "python"
        assert "app.db" in gen["code"]
        compile(gen["code"], "<generated>", "exec")
        print(f"[PASS] Generated app '{gen['name']}' ({gen['generator_mode']})")

        # Unmatched prompt should return 400 clearly when GEMINI_API_KEY is unset
        bad_gen = client.post(
            "/api/v1/apps/generate",
            json={"prompt": "quantum flux capacitor"},
            headers=headers_alice,
        )
        assert bad_gen.status_code == 400, bad_gen.text
        print("[PASS] Unmatched prompt rejected clearly with 400.")

        # Raw code paste is blocked when ALLOW_RAW_CODE=false for non-admins
        raw_res = client.post(
            "/api/v1/apps",
            json={
                "team_id": alice_team_id,
                "name": "Raw Code App",
                "slug": "raw-code-app",
                "runtime": "python",
                "code": "print('raw')",
                "is_public": True,
            },
            headers=headers_alice,
        )
        assert raw_res.status_code == 403, raw_res.text
        print("[PASS] Raw code blocked (403) when ALLOW_RAW_CODE=false.")

        print("\n--- 5. Deploying Generated App & Verifying Live Proxy ---")
        app_data = {
            "team_id": alice_team_id,
            "name": gen["name"],
            "slug": gen["slug"],
            "runtime": gen["runtime"],
            "description": gen["description"],
            "code": gen["code"],
            "is_public": True,
        }
        res = client.post("/api/v1/apps", json=app_data, headers=headers_alice)
        assert res.status_code == 201, res.text
        deployed_app = res.json()
        app_id = deployed_app["id"]
        assert deployed_app["status"] == "running", deployed_app
        print(f"[PASS] App deployed & running: {deployed_app['live_url']}")

        # Verify live reverse proxy reaches the running app & reports Clean Slate
        res = client.get(f"/live/{deployed_app['slug']}/api/auth/status")
        assert res.status_code == 200, res.text
        assert res.json()["has_manager"] is False
        print("[PASS] Live proxy verified Clean Slate state (has_manager=False).")

        # Deploy a private workspace-only app
        priv_res = client.post(
            "/api/v1/apps",
            json={
                "team_id": alice_team_id,
                "name": "Acme Private Tool",
                "slug": "acme-private",
                "runtime": "python",
                "description": "Private workspace app",
                "code": gen["code"],
                "is_public": False,
            },
            headers=headers_alice,
        )
        assert priv_res.status_code == 201, priv_res.text
        priv_slug = priv_res.json()["slug"]
        print(f"[PASS] Private app deployed: /live/{priv_slug}/")

        print("\n--- 6. Testing Bob Signup (Globex Inc) & Strict Isolation ---")
        bob_data = {
            "full_name": "Bob Jones",
            "email": "bob@globex.com",
            "password": "globexpassword456",
            "workspace_name": "Globex Inc",
        }
        res = client.post("/api/v1/auth/signup", json=bob_data)
        assert res.status_code == 201, res.text
        bob_auth = res.json()
        bob_token = bob_auth["token"]
        bob_team_id = bob_auth["workspaces"][0]["id"]
        headers_bob = {"Authorization": f"Bearer {bob_token}"}

        # Bob cannot list Alice's team apps
        res = client.get(f"/api/v1/apps?team_id={alice_team_id}", headers=headers_bob)
        assert res.status_code == 403, f"Expected 403, got {res.status_code}"

        # Bob sees 0 apps in his own workspace
        res = client.get(f"/api/v1/apps?team_id={bob_team_id}", headers=headers_bob)
        assert res.status_code == 200
        assert len(res.json()) == 0

        # Bob is blocked from get / start / stop / restart / logs / delete on Alice's app
        for method, path in [
            ("GET", f"/api/v1/apps/{app_id}"),
            ("POST", f"/api/v1/apps/{app_id}/start"),
            ("POST", f"/api/v1/apps/{app_id}/stop"),
            ("POST", f"/api/v1/apps/{app_id}/restart"),
            ("GET", f"/api/v1/apps/{app_id}/logs"),
            ("DELETE", f"/api/v1/apps/{app_id}"),
        ]:
            r = client.request(method, path, headers=headers_bob)
            assert r.status_code == 403, f"{method} {path} returned {r.status_code}, expected 403"

        # Unauthenticated client cannot open Alice's private live URL
        client.cookies.clear()
        r_priv_unauth = client.get(f"/live/{priv_slug}/api/auth/status")
        assert r_priv_unauth.status_code == 401, r_priv_unauth.text
        r_priv_bob = client.get(f"/live/{priv_slug}/api/auth/status", headers=headers_bob)
        assert r_priv_bob.status_code == 403, r_priv_bob.text

        # Alice CAN open her own private live URL
        r_priv_alice = client.get(f"/live/{priv_slug}/api/auth/status", headers=headers_alice)
        assert r_priv_alice.status_code == 200
        print("[PASS] Strict multi-tenant isolation verified across all app & live endpoints!")

        print("\n--- 7. Testing Team Member Invitation ---")
        res = client.post(
            f"/api/v1/teams/{alice_team_id}/members",
            json={"display_name": "Charlie Engineer", "email": "charlie@acme.com", "role": "collaborator"},
            headers=headers_alice,
        )
        assert res.status_code == 201, res.text
        res = client.get(f"/api/v1/teams/{alice_team_id}/members", headers=headers_alice)
        assert len(res.json()) == 2
        print("[PASS] Team member roster updated cleanly.")

        print("\n--- 8. Testing Logout ---")
        res = client.post("/api/v1/auth/logout", headers=headers_alice)
        assert res.status_code == 200
        res = client.get("/api/v1/auth/me", headers=headers_alice)
        assert res.status_code == 401
        print("[PASS] Logout invalidated session cleanly.")

        print("\n=======================================================")
        print(" ALL MULTI-TENANT SECURITY & GENERATOR TESTS PASSED! ")
        print("=======================================================\n")


if __name__ == "__main__":
    try:
        test_full_multitenant_flow()
    finally:
        runner.shutdown_all()
        engine.dispose()
        _TEMP_DIR.cleanup()
