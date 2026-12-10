import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from .store import STEMS_2, STEMS_6, Store

JOB_TIMEOUT = 15 * 60
KARAOKE_TIMEOUT = 4 * 60 * 60
TRANSCRIPTION_TIMEOUT = 30 * 60
REFINEMENT_TIMEOUT = 60 * 60
HARMONY_TIMEOUT = 15 * 60


def job_timeout(stem_count, model="melband"):
    if stem_count == 4:
        return 60 * 60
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
        store.finish_lyrics(project, "failed", "Transkrycja nie powiodła się lub przekroczyła limit czasu.")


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
    with wave.open(str(folder / "other.wav"), "rb") as original:
        expected = (original.getnframes(), original.getframerate(), original.getnchannels())
    if not expected[0]:
        raise ValueError("Pusta ścieżka.")
    for name in ("guitar", "piano", "other"):
        with wave.open(str(output / f"{name}.wav"), "rb") as audio:
            if (audio.getnframes(), audio.getframerate(), audio.getnchannels()) != expected:
                raise ValueError("Niezsynchronizowane ścieżki.")


def recover_refinement_jobs(store):
    for row in store.list():
        job = store.find_refinement(row["id"])
        if not job or job["status"] != "running":
            continue
        folder = store.root / row["id"]
        try:
            if row["status"] != "ready":
                continue
            validate_refinement(folder, folder / "refined")
            store.finish_refinement(row["id"], "ready")
        except (ValueError, OSError, wave.Error, EOFError):
            pass
    store.interrupt_refinement_jobs()


def run_refinement_job(store, project):
    row = store.find(project)
    folder = store.root / project
    try:
        if not row or row["status"] != "ready" or row["stem_count"] != 4:
            raise ValueError("Projekt nie jest dostępny.")
        source = folder / "other.wav"
        with tempfile.TemporaryDirectory(prefix=".refinement-", dir=folder) as temp:
            result = subprocess.run(
                [sys.executable, "-m", "song2me.refinement", str(source), temp],
                timeout=REFINEMENT_TIMEOUT, check=False,
            )
            if result.returncode:
                raise ValueError("Dodatkowa separacja nie powiodła się.")
            validate_refinement(folder, Path(temp))
            destination = folder / "refined"
            if destination.exists():
                raise ValueError("Wynik już istnieje.")
            os.rename(temp, destination)
        store.finish_refinement(project, "ready")
    except (ValueError, subprocess.SubprocessError, OSError, wave.Error, EOFError):
        store.finish_refinement(project, "failed", "Dodatkowa separacja nie powiodła się lub przekroczyła limit czasu.")
    finally:
        clear_demucs_progress(folder, "refinement")


def run(store):
    store.interrupt_lyrics_jobs()
    store.interrupt_harmony_jobs()
    recover_refinement_jobs(store)
    for row in store.list():
        for task in ("separation", "refinement"):
            clear_demucs_progress(store.root / row["id"], task)
        if row["status"] == "running":
            cleanup(store.root / row["id"])
            store.update(row["id"], "failed", "Przetwarzanie przerwano przez restart serwera.")
    while True:
        project = store.claim()
        if project is None:
            refinement_project = store.claim_refinement()
            if refinement_project is not None:
                run_refinement_job(store, refinement_project)
                continue
            lyrics_project = store.claim_lyrics()
            if lyrics_project is not None:
                run_lyrics_job(store, lyrics_project)
                continue
            harmony_project = store.claim_harmony()
            if harmony_project is not None:
                run_harmony_job(store, harmony_project)
                continue
            time.sleep(2)
            continue
        folder = store.root / project
        row = store.find(project)
        stem_count, model = row["stem_count"], row["model"]
        timeout = job_timeout(stem_count, model)
        try:
            result = subprocess.run([sys.executable, "-m", "song2me.separate", str(folder), str(stem_count), model],
                                    timeout=timeout, check=False)
            if result.returncode == 0:
                store.update(project, "ready")
            else:
                cleanup(folder)
                message = ("Niepoprawny plik audio albo nagranie dłuższe niż 10 minut."
                           if result.returncode == 2 else "Separacja nie powiodła się.")
                store.update(project, "failed", message)
        except subprocess.TimeoutExpired:
            cleanup(folder)
            limit = "4 godzin" if timeout == KARAOKE_TIMEOUT else f"{timeout // 60} minut"
            store.update(project, "failed", f"Przekroczono limit {limit}.")
        finally:
            clear_demucs_progress(folder, "separation")


if __name__ == "__main__":
    store = Store(Path("/data"))
    with (store.root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(store)
