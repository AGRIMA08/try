# TeamDeploy — Cloud Deployment Workspace

TeamDeploy is a collaborative cloud deployment workspace built for modern engineering teams. It allows developers to create team workspaces, connect Git repositories, trigger container builds, generate Kubernetes manifests, and manage multi-environment deployments without requiring deep DevOps infrastructure knowledge.

---

## Features

- **Interactive Web Dashboard**: Beautiful, real-time UI at `http://localhost:8000/` for workspace switching, project tracking, and one-click build/deploy actions.
- **Multi-Tenant Workspaces & RBAC**: Workspaces (`teams`), users, and role-based memberships (`owner`, `admin`, `developer`, `collaborator`, `viewer`).
- **Jinja2 Kubernetes Manifest Engine**: Auto-renders production-ready Kubernetes `Deployment`, `Service`, and `Ingress` YAML tailored to each environment (`staging`, `production`).
- **GitHub Webhook Intake**: Secure HMAC-SHA256 signature verification with duplicate prevention and automatic push-triggered build execution.
- **Webhook Simulator**: Test GitHub push integrations directly from the dashboard without configuring public webhooks.
- **Redis Build Worker**: Asynchronous queue processor consuming from `teamdeploy:builds` with real-time database state synchronization.
- **Zero-Setup Local Mode**: Automatically falls back to SQLite and in-memory background worker execution when running standalone.

---

## Project Structure

```
├── control-plane/
│   ├── app/
│   │   ├── config.py             # Pydantic settings & env configuration
│   │   ├── db.py                 # SQLAlchemy 2.0 models & seed data
│   │   ├── schemas.py            # Pydantic request/response schemas
│   │   ├── manifests.py          # Jinja2 Kubernetes manifest rendering engine
│   │   ├── main.py               # FastAPI endpoints, routes & webhook receiver
│   │   ├── templates/k8s/        # Jinja2 templates (Deployment, Service, Ingress)
│   │   └── static/
│   │       └── index.html        # Glassmorphic single-page web dashboard
│   ├── Dockerfile
│   └── pyproject.toml
├── build-worker/
│   ├── worker.py                 # Redis queue consumer & build executor
│   ├── requirements.txt
│   └── Dockerfile
├── docs/
│   └── architecture.md
├── docker-compose.dev.yml
└── README.md
```

---

## Quickstart

### Option 1: Docker Compose (Recommended)

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
2. Start all services (PostgreSQL, Redis, Control Plane, Build Worker):
   ```bash
   docker compose -f docker-compose.dev.yml up --build
   ```
3. Open your browser:
   - **Dashboard**: `http://localhost:8000/`
   - **Interactive API Docs**: `http://localhost:8000/docs`

### Option 2: Standalone Local Mode (Zero external dependencies)

If running without Docker:
1. Install dependencies:
   ```bash
   pip install fastapi uvicorn sqlalchemy jinja2 pydantic-settings
   ```
2. Run the control plane:
   ```bash
   uvicorn control-plane.app.main:app --reload --port 8000
   ```
3. Open `http://localhost:8000/` — the app will automatically initialize SQLite and run simulated worker pipelines.

---

## API Summary

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Web Dashboard |
| `GET` | `/health` | Service health status |
| `GET` / `POST` | `/api/v1/teams` | List / Create team workspaces |
| `GET` / `POST` | `/api/v1/projects` | List / Connect projects |
| `POST` | `/api/v1/projects/{id}/builds` | Trigger manual container build |
| `POST` | `/api/v1/projects/{id}/deploy` | Trigger multi-environment deployment |
| `POST` | `/api/v1/projects/{id}/manifests` | Render Jinja2 Kubernetes YAML |
| `POST` | `/api/v1/webhooks/github` | Verified GitHub push webhook receiver |
| `POST` | `/api/v1/webhooks/simulate` | UI simulator for GitHub push events |
