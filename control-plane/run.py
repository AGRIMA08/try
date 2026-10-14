import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

# Ensure control-plane is in sys.path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import uvicorn


def wait_and_open_browser():
    url = "http://127.0.0.1:8000/"
    # Poll until server is responding
    for _ in range(20):
        time.sleep(0.5)
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=1) as res:
                if res.status == 200:
                    print(f"\n[OK] Server is ready! Opening {url} in your browser...\n", flush=True)
                    webbrowser.open(url)
                    return
        except Exception:
            pass


def main():
    print("=" * 60)
    print("  Starting TeamDeploy — A Cloud for Small Software (YC RFS)")
    print("  Host: http://127.0.0.1:8000")
    print("=" * 60)

    # Launch browser only when server responds to health check
    threading.Thread(target=wait_and_open_browser, daemon=True).start()

    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        log_level="info",
        reload=False
    )


if __name__ == "__main__":
    main()
