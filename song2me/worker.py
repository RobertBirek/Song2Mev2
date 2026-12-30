import faulthandler
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from . import piano_queue, versions, version_worker
from .audition import clear_audition, read_audition
from .audio_validation import REFINED, STEM_SETS, frame_count, validate_tracks
from .health import WORKER_GRACE, refresh_worker
from .store import STEMS_2, STEMS_6, Store

JOB_TIMEOUT = 15 * 60
KARAOKE_TIMEOUT = 4 * 60 * 60
TRANSCRIPTION_TIMEOUT = 30 * 60
REFINEMENT_TIMEOUT = 60 * 60
HARMONY_TIMEOUT = 15 * 60
# Allow Compose to report the stale heartbeat before Docker restarts us.
RESTART_GRACE = 120


def renew_watchdog(lock, timeout=0):
    # CPython's watchdog thread still fires when the queue blocks in native code.
    faulthandler.dump_traceback_later(timeout + WORKER_GRACE + RESTART_GRACE, exit=True)
    refresh_worker(lock, timeout)


def job_timeout(stem_count, model="melband"):
    if model == "audition":
        return JOB_TIMEOUT
    if stem_count == 4:
        return 60 * 60
    if stem_count == 16 and model == "demucs":
        return 45 * 60
    return KARAOKE_TIMEOUT if stem_count == 2 and model == "melband" else JOB_TIMEOUT


def cleanup(folder):
    clear_audition(folder)
    for name in ("input.wav", "progress", "progress.tmp", *(f"{stem}.wav" for stem in set(STEMS_2 + STEMS_6)),
                 *(f"{group}_{stem}.wav" for group in ("a", "b", "c") for stem in STEMS_6)):
        (folder / name).unlink(missing_ok=True)
    work = folder / "karaoke-work"
    if work.exists():
        shutil.rmtree(work)

def clear_demucs_progress(folder, task):
    for extension in ("json", "tmp"):
        (folder / f"{task}-progress.{extension}").unlink(missing_ok=True)


def run_lyrics_job(store, project):
    row = store.find(project)
    if not row or row["status"] != "ready":
        store.finish_lyrics(project, "failed", "Projekt nie jest dostępny.")
        return
    name = "a_vocals.wav" if row["stem_count"] == 16 else "vocals.wav"
    try:
        result = subprocess.run(
            [sys.executable, "-m", "song2me.transcription", str(store.root / project / name)],
            timeout=TRANSCRIPTION_TIMEOUT, capture_output=True, text=True, check=False,
        )
        if result.returncode != 0:
            raise ValueError("Transkrypcja nie powiodła się.")
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or not isinstance(data.get("words"), list) or len(data["words"]) > 5000:
            raise ValueError("Niepoprawny wynik transkrypcji.")
        store.finish_lyrics(project, "ready", result=json.dumps(data, ensure_ascii=False))
    except (ValueError, subprocess.SubprocessError, OSError):
        store.finish_lyrics(project, "failed", "Transkrypcja nie powiodła się lub przekroczyła limit czasu.")


def run_harmony_job(store, project):
    row = store.find(project)
    if not row or row["status"] != "ready":
        store.finish_harmony(project, "failed", "Projekt nie jest dostępny.")
        return
    refinement = store.find_refinement(project) if row["stem_count"] == 4 else None
    try:
        result = subprocess.run(
            [sys.executable, "-m", "song2me.harmony_analysis", str(store.root / project), str(row["stem_count"]),
             "1" if refinement and refinement["status"] == "ready" else "0"],
            timeout=HARMONY_TIMEOUT, capture_output=True, text=True, check=True,
        )
        changes = json.loads(result.stdout)
        if not isinstance(changes, list) or not 1 <= len(changes) <= 1200:
            store.finish_harmony(project, "failed", "Nie udało się przygotować użytecznej propozycji akordów.")
            return
        store.finish_harmony(project, "ready", result=json.dumps(changes))
    except (ValueError, subprocess.SubprocessError, OSError):
        store.finish_harmony(project, "failed", "Analiza akordów nie powiodła się lub przekroczyła limit czasu.")


def validate_refinement(folder, output):
    validate_tracks(output, REFINED, frame_count(folder / "other.wav"))


def is_refinement_output(path):
    allowed = {f"{stem}.wav" for stem in REFINED}
    return (not path.is_symlink() and path.is_dir()
            and all(p.name in allowed
                    and not p.is_symlink() and p.is_file() for p in path.iterdir()))


def remove_scratch(path):
    try:
        if re.fullmatch(r"\.refinement-[a-z0-9_]{8}", path.name) and is_refinement_output(path):
            shutil.rmtree(path)
    except OSError as error:
        print(f"Nie udało się usunąć plików tymczasowych separacji: {error}", file=sys.stderr)


def recover_refinement_jobs(store):
    for row in store.list():
        job = store.find_refinement(row["id"])
        if not job:
            continue
        folder = store.root / row["id"]
        if folder.is_symlink():
            continue
        try:
            # Only at startup, under the exclusive worker lock.
            for path in folder.glob(".refinement-*"):
                remove_scratch(path)
            if job["status"] != "running" or row["status"] != "ready":
                continue
            if not is_refinement_output(folder / "refined"):
                continue
            validate_refinement(folder, folder / "refined")
            store.finish_refinement(row["id"], "ready")
        except (ValueError, OSError, wave.Error, EOFError):
            pass
    store.interrupt_refinement_jobs()


def publish_refinement(temp, destination):
    if not destination.exists():
        os.rename(temp, destination)
        return
    # The API serves these tracks only after the job is marked ready.
    if not is_refinement_output(destination):
        raise ValueError("Nieznana zawartość katalogu separacji.")
    previous = Path(tempfile.mkdtemp(prefix=".refinement-", dir=destination.parent))
    os.replace(destination, previous)
    try:
        os.rename(temp, destination)
    except OSError:
        os.replace(previous, destination)
        raise
    remove_scratch(previous)


def run_refinement_job(store, project):
    row = store.find(project)
    folder = store.root / project
    try:
        if not row or row["status"] != "ready" or row["stem_count"] != 4 or folder.is_symlink():
            raise ValueError("Projekt nie jest dostępny.")
        source = folder / "other.wav"
        destination = folder / "refined"
        if destination.exists() or destination.is_symlink():
            if not is_refinement_output(destination):
                raise ValueError("Nieznana zawartość katalogu separacji.")
            try:
                validate_refinement(folder, destination)
            except (ValueError, FileNotFoundError, wave.Error, EOFError):
                pass
            else:
                store.finish_refinement(project, "ready")
                return
        with tempfile.TemporaryDirectory(prefix=".refinement-", dir=folder) as temp:
            result = subprocess.run(
                [sys.executable, "-m", "song2me.refinement", str(source), temp],
                timeout=REFINEMENT_TIMEOUT, check=False,
            )
            if result.returncode:
                raise ValueError("Dodatkowa separacja nie powiodła się.")
            validate_refinement(folder, Path(temp))
            publish_refinement(temp, destination)
        store.finish_refinement(project, "ready")
    except (ValueError, subprocess.SubprocessError, OSError, wave.Error, EOFError):
        store.finish_refinement(project, "failed", "Dodatkowa separacja nie powiodła się lub przekroczyła limit czasu.")
    finally:
        clear_demucs_progress(folder, "refinement")


def process_queue(store, lock):
    store.interrupt_lyrics_jobs()
    store.interrupt_harmony_jobs()
    piano_queue.interrupt(store)
    version_worker.recover(store)
    recover_refinement_jobs(store)
    for row in store.list():
        for task in ("separation", "refinement"):
            clear_demucs_progress(store.root / row["id"], task)
        if row["status"] == "running":
            cleanup(store.root / row["id"])
            store.update(row["id"], "failed", "Przetwarzanie przerwano przez restart serwera.")
    refresh_at = 0
    secondary_jobs = (
        (store.claim_refinement, run_refinement_job, REFINEMENT_TIMEOUT),
        (store.claim_lyrics, run_lyrics_job, TRANSCRIPTION_TIMEOUT),
        (store.claim_harmony, run_harmony_job, HARMONY_TIMEOUT),
        (lambda: piano_queue.claim(store), piano_queue.run, piano_queue.TIMEOUT),
        (lambda: versions.claim(store), version_worker.run, version_worker.TIMEOUT),
    )
    while True:
        if time.monotonic() >= refresh_at:
            renew_watchdog(lock)
            refresh_at = time.monotonic() + 30
        project = store.claim()
        if project is None:
            for claim, process, timeout in secondary_jobs:
                key = claim()
                if key is not None:
                    renew_watchdog(lock, timeout)
                    refresh_at = 0
                    process(store, key)
                    break
            else:
                time.sleep(2)
            continue
        folder = store.root / project
        row = store.find(project)
        stem_count, model = row["stem_count"], row["model"]
        timeout = job_timeout(stem_count, model)
        renew_watchdog(lock, timeout)
        refresh_at = 0
        try:
            clear_audition(folder)
            result = subprocess.run([sys.executable, "-m", "song2me.separate", str(folder), str(stem_count), model],
                                    timeout=timeout, check=False)
            if result.returncode == 0 and model == "audition":
                if not read_audition(folder):
                    raise ValueError("Niepełne próbki.")
                store.update(project, "uploaded")
            elif result.returncode == 0:
                validate_tracks(folder, STEM_SETS[stem_count])
                store.update(project, "ready")
            else:
                cleanup(folder)
                message = ("Niepoprawny plik audio albo nagranie dłuższe niż 10 minut."
                           if result.returncode == 2 else "Separacja nie powiodła się.")
                store.update(project, "failed", message)
        except (ValueError, wave.Error, EOFError, OSError):
            cleanup(folder)
            store.update(project, "failed", "Nie udało się utworzyć kompletnych, zsynchronizowanych ścieżek.")
        except subprocess.TimeoutExpired:
            cleanup(folder)
            limit = "4 godzin" if timeout == KARAOKE_TIMEOUT else f"{timeout // 60} minut"
            store.update(project, "failed", f"Przekroczono limit {limit}.")
        finally:
            clear_demucs_progress(folder, "separation")


def run(root):
    root.mkdir(parents=True, exist_ok=True)
    path = root / "worker.lock"
    path.touch(exist_ok=True)
    with path.open("r+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            renew_watchdog(lock)
            process_queue(Store(root), lock)
        finally:
            faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    run(Path("/data"))
