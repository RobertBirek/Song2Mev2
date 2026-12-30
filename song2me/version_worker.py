"""One bounded subprocess, same worker lock as normal separation."""
import os
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

from . import versions as v
from .audio_validation import frame_count, validate_tracks

TIMEOUT = 4 * 3600


def recover(store):
    from .model_files import installed
    tmp = store.root / "instrument-engines.tmp"
    tmp.write_text(" ".join(installed()))
    tmp.replace(store.root / "instrument-engines")
    with store.connection() as db:
        for row in db.execute("SELECT project FROM version_jobs WHERE status='running'"):
            folder = store.root / row["project"]
            if folder.is_symlink():
                continue
            scratch = folder / ".versions-work"
            if scratch.is_dir() and not scratch.is_symlink() and all(
                    p.name in {"input.wav", "fallback", "other.wav", *(s+".wav" for s in v.STEMS)}
                    and p.is_file() and not p.is_symlink() for p in scratch.iterdir()):
                shutil.rmtree(scratch)
            clear(folder)
        db.execute("""UPDATE version_jobs SET status='failed',error='Serwer uruchomiono ponownie. Ponów próbę.'
                      WHERE status='running'""")


def clear(folder):
    for ext in ("tmp", "json"):
        (folder / ("versions-progress." + ext)).unlink(missing_ok=True)


def run(store, job):
    project, code = job["project"], job["code"]
    folder = store.root / project
    error = None
    work = folder / ".versions-work"
    try:
        if not v.valid(code) or code == v.STANDARD or folder.is_symlink() or not v.available(folder, v.STANDARD):
            raise ValueError
        target = folder / "versions" / code
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            work.mkdir(mode=0o700)
            try:
                cmd = [sys.executable, "-m", "song2me.instrument_audio", str(folder), code, str(work)]
                deadline = time.monotonic() + TIMEOUT
                with subprocess.Popen(cmd, env={**os.environ, "HF_HUB_OFFLINE": "1"}) as child:
                    try:
                        while child.poll() is None:
                            try:
                                child.wait(timeout=2)
                            except subprocess.TimeoutExpired:
                                with store.connection() as db:
                                    active = db.execute("""SELECT 1 FROM version_jobs
                                        WHERE project=? AND status='running' AND cancel=0""", (project,)).fetchone()
                                if not active or time.monotonic() >= deadline:
                                    raise TimeoutError
                        if child.returncode:
                            raise ValueError
                    finally:
                        if child.poll() is None:
                            child.kill()
                names = ["other"] + [s for s, path in v.inputs(folder, code).items() if path.parent == target]
                validate_tracks(work, names, frame_count(folder / "other.wav"))
                work.rename(target)
            finally:
                shutil.rmtree(work, ignore_errors=True)
        if not v.available(folder, code):
            raise ValueError
        expected = frame_count(folder / "other.wav")
        if any(frame_count(p) != expected for p in v.paths(folder, code).values()):
            raise ValueError
    except (ValueError, wave.Error, EOFError, OSError, subprocess.SubprocessError):
        error = "Nie udało się przygotować wersji. Zachowano poprzednie ścieżki."
    finally:
        if not folder.is_symlink():
            clear(folder)
    with store.connection() as db:
        db.execute("""UPDATE version_jobs SET
            selected=CASE WHEN apply AND NOT cancel AND ? IS NULL THEN code ELSE selected END,
            status=CASE WHEN cancel THEN 'cancelled' WHEN ? IS NULL THEN 'ready' ELSE 'failed' END,
            error=CASE WHEN NOT cancel THEN ? END WHERE project=? AND status='running'""",
                   (error, error, error, project))
