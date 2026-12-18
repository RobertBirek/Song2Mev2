"""Kontrole Compose bez uruchamiania drugiego workera."""
import base64
import fcntl
import os
import sys
import time
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler


WORKER_GRACE = 90


def refresh_worker(lock, timeout=0):
    # Keep the same inode while holding flock. A single fixed-width write
    # avoids truncating the lock or growing it over the lifetime of the worker.
    deadline = int(time.monotonic()) + timeout + WORKER_GRACE
    os.pwrite(lock.fileno(), f"{deadline:020d}".encode(), 0)


def worker_running(root):
    try:
        with (root / "worker.lock").open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                deadline = lock.read(21)
                return len(deadline) == 20 and deadline.isdigit() and time.monotonic() < int(deadline)
    except OSError:
        return False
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
