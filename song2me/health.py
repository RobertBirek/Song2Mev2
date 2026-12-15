"""Kontrole Compose bez uruchamiania drugiego workera."""
import base64
import fcntl
import os
import sys
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler


def worker_running(root):
    with (root / "worker.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def api_ready():
    password = Path(os.environ["SONG2ME_PASSWORD_FILE"]).read_text().strip()
    token = base64.b64encode(f"song2me:{password}".encode()).decode()
    request = Request("http://127.0.0.1:8000/api/health", headers={"Authorization": f"Basic {token}"})
    with build_opener(ProxyHandler({})).open(request, timeout=4) as response:
        return response.status == 200 and response.headers.get_content_type() == "application/json"


if __name__ == "__main__":
    root = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/data")
    sys.exit(0 if (worker_running(root) if sys.argv[1] == "worker" else api_ready()) else 1)
