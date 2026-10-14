# TeamDeploy MVP architecture

The FastAPI control plane owns workspaces, roles, projects, builds, deployments, and idempotent GitHub event receipts. PostgreSQL is the production source of truth; SQLite supports a no-setup local API start.

Redis separates webhook processing from build execution. The worker is a scaffold for a least-privileged Kaniko Kubernetes Job; it must not be granted cluster-wide or persistent source credentials.
