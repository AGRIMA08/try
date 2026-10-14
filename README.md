# TeamDeploy — A Cloud for Small Software (YC RFS Edition)

> Built in direct response to Y Combinator's Request for Startups (RFS): **"A Cloud for Small Software"** (Pete Koomen).

With AI coding tools, writing bespoke, custom software takes minutes. But deploying, sharing, and hosting it on legacy hyperscalers (AWS, GCP, Kubernetes) is painful and over-engineered. 

**TeamDeploy is the Cloud for Small Software**: It turns raw code into instant live URLs with Google-Doc style sharing, built-in SQLite persistence, and zero DevOps overhead.

---

## What Makes It "A Cloud for Small Software"

- 🚀 **Instant Code-to-URL (Zero-DevOps)**: Paste Python code (FastAPI/Flask) or HTML/JS, and get a live, working URL in 1 second. No Dockerfiles, no port mappings, no cloud consoles.
- 🔗 **Google-Doc-Style Sharing**: Every deployed app gets its own instant URL (`http://localhost:8000/live/{app_slug}/`) that can be shared with teammates immediately.
- 💾 **Built-in SQLite Persistence**: An isolated `app.db` file is automatically provisioned and injected into the app environment. Zero database setup.
- ⚡ **Scale-to-Zero & Auto-Wake**: Stopped apps sleep and consume zero CPU. When someone clicks the link, the engine wakes the app up automatically and proxies traffic.
- 📜 **Live Process Logs & Lifecycle**: View real-time `stdout`/`stderr` process streams directly in the browser with Start, Stop, and Restart controls.
- 🏢 **Multi-Tenant Workspaces**: Group small software by team with role-based access control (RBAC).

---

## Project Structure

```
├── control-plane/
│   ├── app/
│   │   ├── runner.py             # Small Software Process Supervisor
│   │   ├── proxy.py              # Reverse proxy for /live/{slug}
│   │   ├── db.py                 # SmallApp & Workspace models
│   │   ├── schemas.py            # Pydantic API schemas
│   │   ├── main.py               # REST API & live proxy router
│   │   ├── manifests.py          # Jinja2 K8s generator (for scaling up)
│   │   └── static/
│   │       └── index.html        # Glassmorphic Small Software Cloud console
│   ├── apps_storage/             # Sandboxed app directories & SQLite DBs
│   ├── Dockerfile
│   └── pyproject.toml
├── run.bat                       # 1-Click launcher
├── README.md
└── push-to-github.bat
```

---

## 1-Click Launch

Double-click the launcher script:
👉 **[`run.bat`](run.bat)**

Open your browser to:
- 🌐 **Web Dashboard**: `http://localhost:8000/`
- 📖 **Interactive API Reference**: `http://localhost:8000/docs`

---

## API Summary (Small Software Cloud)

| Method | Endpoint | Description |
|---|---|---|
| `GET` / `POST` | `/api/v1/apps` | List all small apps / Deploy code to live URL |
| `GET` | `/api/v1/apps/{id}` | Get status, port, and live URL |
| `POST` | `/api/v1/apps/{id}/start` | Wake/Start small app process |
| `POST` | `/api/v1/apps/{id}/stop` | Sleep/Stop small app (scale-to-zero) |
| `POST` | `/api/v1/apps/{id}/restart` | Restart small app process |
| `GET` | `/api/v1/apps/{id}/logs` | Stream live process logs (`stdout`/`stderr`) |
| `DELETE` | `/api/v1/apps/{id}` | Terminate process and delete app |
| `ALL` | `/live/{slug}/` | Reverse proxy live app URL (Google-Doc style) |
