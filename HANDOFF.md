# TeamDeploy Handoff & Operations Guide

## 1. What TeamDeploy Is & Architecture
TeamDeploy is a multi-tenant **Cloud for Small Software** (YC RFS): non-coders and managers describe a team tool or pick a starter, deploy it in one click, and share a live `/live/{slug}/` URL backed by isolated SQLite (`app.db`).

- **`control-plane/app/main.py`**: FastAPI control plane, auth (`/api/v1/auth/*`), workspace/member RBAC (`/api/v1/teams/*`), app lifecycle (`/api/v1/apps/*`), templates (`/api/v1/templates`), plain-English generator (`/api/v1/apps/generate`), and `/live/{slug}/` reverse proxy.
- **`control-plane/app/db.py`**: SQLAlchemy models (`User`, `UserSession`, `Team`, `Membership`, `Project`, `Build`, `Deployment`, `SmallApp`, `WebhookDelivery`) with `init_db(seed=False)` (Clean Slate standard).
- **`control-plane/app/runner.py`**: `SmallAppRunner` process supervisor; writes `main.py`/`index.html` into `apps_storage/<slug>/`, provisions `app.db`, allocates dynamic ports `8100-8999`, and captures stdout/stderr logs.
- **`control-plane/app/proxy.py`**: Forwards `/live/{slug}/` HTTP requests to `127.0.0.1:{target_port}` using `_DIRECT_OPENER` (`ProxyHandler({})` to bypass host HTTP proxies).
- **`control-plane/app/generator.py`**: Curated clean-slate starter templates (`teampulse`, `leads`, `feedback`, `checklist`) + plain-English app generator.
- **`control-plane/app/config.py`**: `Settings` via `pydantic-settings`, resolving `DATA_DIR`, `STORAGE_DIR`, and `DATABASE_URL`.
- **`build-worker/`**: Separate Redis-backed container build worker (`worker.py`, `Dockerfile`) for full repo builds.
- **`render.yaml` & `control-plane/Dockerfile`**: Docker deployment config for Render with `/data` persistent disk and `/health` check.

## 2. How to Run Locally
1. Double-click `run.bat` at repo root, **or** run:
   ```powershell
   & "control-plane\.venv\Scripts\python.exe" "control-plane\run.py"
   ```
2. Open `http://127.0.0.1:8000/` (API docs at `http://127.0.0.1:8000/docs`).

## 3. Current State, Gaps & Known Risks
- **Works:** Multi-tenant auth, workspace isolation, team roster management, scale-to-zero auto-wake, `/live/{slug}/` proxy, 4 clean-slate templates, and deterministic plain-English app generation.
- **Baseline Test (`test_e2e_multitenant.py`):** **PASSED** (exit code 0: health, templates, 401/403 isolation, app generation, live proxy Clean Slate check, member invite, logout).
- **Known Risks:**
  1. **Top Remaining Risk (No OS/Docker Sandboxing):** `runner.py` still executes Python via `subprocess.Popen` on the host OS rather than per-app Docker containers with CPU/memory limits. Keep `ALLOW_RAW_CODE=false` and `SIGNUP_OPEN=false` (invite-only) in production until container sandboxing is added.
  2. Generator currently uses `OPENAI_API_KEY` instead of `GEMINI_API_KEY`, and unmatched prompts silently fall back to TeamPulse (next in Step 3).

## 4. Progress Checklist
- [x] **Step 1**: Audit repo, run `test_e2e_multitenant.py`, create `HANDOFF.md` (**DONE**)
- [x] **Step 2**: Security fixes (`ALLOW_RAW_CODE`, `SIGNUP_OPEN`, `ADMIN_EMAILS`, env var isolation, route audit, rate limiting) (**DONE**)
- [x] **Step 3**: Switch generator to Gemini API (`GEMINI_API_KEY`, `GEMINI_MODEL`, `py_compile` validation, honest unmatched fallback, `.env.example`) (**DONE**)
- [x] **Step 4**: Production deployment readiness (`render.yaml`, `Dockerfile`, Render click-by-click guide, rate limiting) (**DONE**)
- [x] **Step 5**: Re-run tests, `.gitignore` & secret grep audit, commit (`26970e0`) — push to `teamdeploy-beta` failed with `fatal: unable to access 'https://github.com/AGRIMA08/try.git/': schannel: the revocation status is unknown` (**BLOCKED on local network/Schannel**)
- [x] **Step 6**: Finalize `HANDOFF.md` & summary (**DONE**)

## 5. Click-by-Click Deployment on Render
1. Go to [https://dashboard.render.com](https://dashboard.render.com) and sign in with GitHub.
2. Click **New +** -> **Blueprint** (or **Web Service** -> connect `AGRIMA08/try` on branch `teamdeploy-beta`).
3. Render reads `render.yaml` automatically (`rootDir: control-plane`, `Dockerfile`, `/data` 5 GB persistent disk, `/health` check).
4. In the Render **Environment** tab, enter the secret/admin values:
   - `GEMINI_API_KEY`: your Google AI Studio key
   - `ADMIN_EMAILS`: your email (e.g. `you@company.com`) so you can sign up and deploy while `SIGNUP_OPEN=false`
   - `ALLOW_RAW_CODE`: keep `false` (or `true` only if you want raw code paste)
   - `SIGNUP_OPEN`: keep `false` (invite-only) until Docker container sandboxing is added
5. Click **Deploy** and wait for `/health` to turn green.
6. Test the live URL:
   - Open `https://<your-app>.onrender.com/health` -> expect `{"status":"ok",...}`.
   - Open `https://<your-app>.onrender.com/` -> sign up with your `ADMIN_EMAILS` address, generate a tool, and open `/live/<slug>/`.

## 6. Continuation Prompt for Another AI
```text
You are continuing work on TeamDeploy in C:\Users\ce124\Documents\Codex\2026-08-21\here-s-a-concrete-repo-structure (branch: teamdeploy-beta).
Read HANDOFF.md first. Multi-tenant auth, workspace isolation, Gemini API app generation, and Render config (render.yaml) are complete and tested.
Top remaining risk: runner.py runs generated/template Python apps via subprocess.Popen on the host OS.
Next task: replace subprocess.Popen in control-plane/app/runner.py with isolated per-app Docker containers (CPU/memory limits, no host filesystem or control-plane DB access), then test and set SIGNUP_OPEN=true.
```
