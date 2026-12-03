import fcntl
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .store import STEMS_2, STEMS_6, Store

JOB_TIMEOUT = 15 * 60
KARAOKE_TIMEOUT = 4 * 60 * 60


def job_timeout(stem_count, model="melband"):
    if stem_count == 16 and model == "demucs":
        return 45 * 60
    return KARAOKE_TIMEOUT if stem_count == 2 and model == "melband" else JOB_TIMEOUT


def cleanup(folder):
    for name in ("input.wav", "progress", "progress.tmp", *(f"{stem}.wav" for stem in set(STEMS_2 + STEMS_6)),
                 *(f"{group}_{stem}.wav" for group in ("a", "b", "c") for stem in STEMS_6)):
        (folder / name).unlink(missing_ok=True)
    work = folder / "karaoke-work"
    if work.exists():
        shutil.rmtree(work)


def run(store):
    for row in store.list():
        if row["status"] == "running":
            cleanup(store.root / row["id"])
            store.update(row["id"], "failed", "Przetwarzanie przerwano przez restart serwera.")
    while True:
        project = store.claim()
        if project is None:
            time.sleep(2)
            continue
        folder = store.root / project
        row = store.find(project)
        stem_count, model = row["stem_count"], row["model"]
        try:
            result = subprocess.run([sys.executable, "-m", "song2me.separate", str(folder), str(stem_count), model],
                                    timeout=job_timeout(stem_count, model), check=False)
            if result.returncode == 0:
                store.update(project, "ready")
            else:
                cleanup(folder)
                message = ("Niepoprawny plik audio albo nagranie dłuższe niż 5 minut."
                           if result.returncode == 2 else "Separacja nie powiodła się.")
                store.update(project, "failed", message)
        except subprocess.TimeoutExpired:
            cleanup(folder)
            limit = "4 godzin" if job_timeout(stem_count, model) == KARAOKE_TIMEOUT else "45 minut" if stem_count == 16 else "15 minut"
            store.update(project, "failed", f"Przekroczono limit {limit}.")


if __name__ == "__main__":
    store = Store(Path("/data"))
    with (store.root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(store)
