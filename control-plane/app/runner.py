import asyncio
import os
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional
from uuid import UUID

from app.config import settings

STORAGE_DIR = settings().resolved_storage_dir()

# Find the python executable from .venv (Windows or Linux) or current interpreter
_WIN_VENV = Path(__file__).parent.parent / ".venv" / "Scripts" / "python.exe"
_NIX_VENV = Path(__file__).parent.parent / ".venv" / "bin" / "python"
if _WIN_VENV.exists():
    PYTHON_EXE = str(_WIN_VENV)
elif _NIX_VENV.exists():
    PYTHON_EXE = str(_NIX_VENV)
else:
    PYTHON_EXE = sys.executable


class AppProcess:
    def __init__(self, app_id: UUID, slug: str, port: int, process: subprocess.Popen, app_dir: Path):
        self.app_id = app_id
        self.slug = slug
        self.port = port
        self.process = process
        self.app_dir = app_dir
        self.logs: deque[str] = deque(maxlen=300)


class SmallAppRunner:
    def __init__(self):
        self.running_apps: Dict[UUID, AppProcess] = {}
        self.base_port = 8100
        self.max_port = 8999
        self._lock = threading.Lock()

    def _find_available_port(self) -> int:
        used_ports = {app.port for app in self.running_apps.values()}
        for port in range(self.base_port, self.max_port):
            if port in used_ports:
                continue
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if s.connect_ex(("127.0.0.1", port)) != 0:
                    return port
        raise RuntimeError("No available ports in runner range.")

    def _stream_logs(self, app_id: UUID, pipe, prefix: str = ""):
        try:
            for line in iter(pipe.readline, ""):
                if not line:
                    break
                clean_line = line.strip()
                if clean_line:
                    with self._lock:
                        if app_id in self.running_apps:
                            self.running_apps[app_id].logs.append(f"{prefix}{clean_line}")
        except Exception:
            pass
        finally:
            pipe.close()

    def deploy_and_start(
        self,
        app_id: UUID,
        slug: str,
        runtime: str,
        code: str,
        entrypoint: str = "main.py",
        env_vars: Optional[dict] = None
    ) -> int:
        self.stop_app(app_id)

        app_dir = STORAGE_DIR / slug
        app_dir.mkdir(parents=True, exist_ok=True)

        # Write code file
        code_file = app_dir / entrypoint
        code_file.write_text(code, encoding="utf-8")

        # Built-in SQLite persistence file
        db_file = app_dir / "app.db"
        if not db_file.exists():
            db_file.touch()

        port = self._find_available_port()
        # Isolated environment: NEVER inherit control-plane secrets (GEMINI_API_KEY, APP_SECRET_KEY, etc.)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PORT": str(port),
            "DATABASE_URL": f"sqlite:///{db_file.resolve()}",
            "PYTHONUNBUFFERED": "1",
        }
        for win_key in ("SYSTEMROOT", "COMSPEC", "TEMP", "TMP"):
            if win_key in os.environ:
                env[win_key] = os.environ[win_key]
        if env_vars:
            for k, v in env_vars.items():
                env[str(k)] = str(v)

        if runtime == "python":
            # Check if code defines a FastAPI or ASGI 'app'
            if "app =" in code or "app=" in code:
                module_name = entrypoint.replace(".py", "")
                cmd = [
                    PYTHON_EXE,
                    "-m",
                    "uvicorn",
                    f"{module_name}:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--log-level",
                    "info"
                ]
            else:
                cmd = [PYTHON_EXE, entrypoint]
        else:
            # Static HTML / JS site
            cmd = [PYTHON_EXE, "-m", "http.server", str(port), "--bind", "127.0.0.1"]

        process = subprocess.Popen(
            cmd,
            cwd=str(app_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1
        )

        app_proc = AppProcess(app_id=app_id, slug=slug, port=port, process=process, app_dir=app_dir)
        app_proc.logs.append(f"==> App deployed in isolated sandbox: {app_dir}")
        app_proc.logs.append(f"==> Bound to dynamic port {port} with auto-provisioned SQLite (app.db)")
        app_proc.logs.append(f"==> Process PID {process.pid} started.")

        with self._lock:
            self.running_apps[app_id] = app_proc

        # Start log reader threads
        t_out = threading.Thread(target=self._stream_logs, args=(app_id, process.stdout, ""), daemon=True)
        t_err = threading.Thread(target=self._stream_logs, args=(app_id, process.stderr, "[err] "), daemon=True)
        t_out.start()
        t_err.start()

        # Wait briefly to detect fast crash
        time.sleep(0.6)
        if process.poll() is not None:
            raise RuntimeError(f"App process exited immediately with code {process.returncode}")

        return port

    def stop_app(self, app_id: UUID) -> bool:
        with self._lock:
            app_proc = self.running_apps.pop(app_id, None)

        if not app_proc:
            return False

        try:
            app_proc.logs.append("==> Stopping process...")
            app_proc.process.terminate()
            try:
                app_proc.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                app_proc.process.kill()
            return True
        except Exception:
            return False

    def is_running(self, app_id: UUID) -> bool:
        with self._lock:
            app_proc = self.running_apps.get(app_id)
        if not app_proc:
            return False
        return app_proc.process.poll() is None

    def get_port(self, app_id: UUID) -> Optional[int]:
        with self._lock:
            app_proc = self.running_apps.get(app_id)
            return app_proc.port if app_proc else None

    def get_logs(self, app_id: UUID) -> List[str]:
        with self._lock:
            app_proc = self.running_apps.get(app_id)
            if app_proc:
                return list(app_proc.logs)
        return []

    def shutdown_all(self):
        with self._lock:
            app_ids = list(self.running_apps.keys())
        for aid in app_ids:
            self.stop_app(aid)


runner = SmallAppRunner()
