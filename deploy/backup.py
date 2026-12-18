"""Run with python3 -m deploy.backup from the Song2Me checkout."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from song2me.audio_validation import REFINED, STEM_SETS, validate_tracks

ROOT = Path("/var/lib/docker/volumes/song2me_projects/_data")
REPO = Path("/opt/backups/song2me-restic")
DB = "projects.sqlite3"
VERIFIED = Path("/var/lib/song2me-backup/verified.json")


def fingerprint(hashes):
    entries = sorted((str(path), digest.hex()) for path, digest in hashes.items())
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def record_verified(snapshot_id, hashes, size, target=VERIFIED):
    pending = target.with_suffix(".tmp")
    pending.write_text(json.dumps({"id": snapshot_id, "sha256": fingerprint(hashes), "bytes": size}))
    pending.replace(target)


def file_hashes(folder):
    """Bind the restore check to the staged SQLite snapshot and project files."""
    hashes = {}
    pending = [folder]
    while pending:
        path = pending.pop()
        if path.is_symlink():
            raise ValueError("Dowiązanie w kopii")
        if path.is_dir():
            pending.extend(path.iterdir())
        elif path.is_file():
            with path.open("rb") as stream:
                hashes[path.relative_to(folder)] = hashlib.file_digest(stream, "sha256").digest()
        else:
            raise ValueError("Nieprawidłowy plik w kopii")
    return hashes


def verify_restore(folder, expected):
    if file_hashes(folder) != expected:
        raise ValueError("Odtworzone pliki różnią się od kopii źródłowej")
    return verify(folder)


def verify(folder):
    with closing(sqlite3.connect(f"file:{folder / DB}?mode=ro&immutable=1", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Uszkodzona baza")
        for table in ("lyrics_jobs", "refinement_jobs", "harmony_jobs"):
            if db.execute(f"SELECT 1 FROM {table} WHERE status NOT IN ('ready','failed')").fetchone():
                raise BlockingIOError(table)
        refined = dict(db.execute("SELECT project,status FROM refinement_jobs"))
        projects = db.execute("SELECT id,status,stem_count FROM projects").fetchall()
        count = 0
        for project, status, size in projects:
            if status not in ("uploaded", "ready", "failed"):
                raise BlockingIOError(status)
            if not re.fullmatch("[0-9a-f]{32}", project):
                raise ValueError("Nieprawidłowy identyfikator")
            path = folder / project
            if not (path / "original").stat().st_size:
                raise ValueError("Pusty oryginał")
            if status != "ready":
                continue
            names = STEM_SETS[size]
            frames = validate_tracks(path, names)
            count += len(names)
            if refined.get(project) == "ready":
                validate_tracks(path / "refined", REFINED, frames)
                count += len(REFINED)
        return len(projects), count


def snapshot(root, target):
    with closing(sqlite3.connect(f"file:{root / DB}?mode=ro", uri=True)) as db:
        version = db.execute("PRAGMA data_version").fetchone()
        with closing(sqlite3.connect(target / DB)) as dest:
            db.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
        for project, status in db.execute("SELECT id,status FROM projects"):
            if status not in ("uploaded", "ready", "failed"):
                raise BlockingIOError(status)
            if not re.fullmatch("[0-9a-f]{32}", project):
                raise ValueError("Nieprawidłowy identyfikator")
            source = root / project
            if source.is_symlink() or any(p.is_symlink() for p in source.rglob("*")):
                raise ValueError("Dowiązanie w projekcie")
            if source.exists():
                shutil.copytree(source, target / project, symlinks=True)
        if version != db.execute("PRAGMA data_version").fetchone():
            raise BlockingIOError("Dane zmieniły się podczas kopiowania")
    return verify(target)


def restic(*args, cwd=None):
    return subprocess.check_output(["restic", "-r", REPO, "-p", "/etc/song2me/restic-password",
                                    "--no-cache", *args], cwd=cwd, text=True)


def main():
    os.umask(0o077)
    size = sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file())
    if shutil.disk_usage(REPO).free < 2 * size + 8 * 1024**3:
        raise OSError("Brak rezerwy miejsca na kopię")
    with tempfile.TemporaryDirectory(dir="/var/lib/song2me-backup") as tmp:
        stage = Path(tmp) / "projects"
        stage.mkdir()
        snapshot(ROOT, stage)
        expected = file_hashes(stage)
        staged_bytes = sum((stage / path).stat().st_size for path in expected)
        result = restic("backup", "--json", "--tag", "song2me", ".", cwd=stage)
        snapshot_id = json.loads(result.splitlines()[-1])["snapshot_id"]
        shutil.rmtree(stage)
        restic("restore", snapshot_id, "--target", stage, "--verify")
        projects, tracks = verify_restore(stage, expected)
        print(f"{snapshot_id}: odtworzono {projects} projektów, {tracks} WAV, "
              f"zgodne SHA-256 dla {len(expected)} plików", flush=True)
    restic("check")
    restic("forget", "--tag", "song2me", "--group-by", "tags", "--keep-last", "3",
           "--keep-daily", "7", "--keep-weekly", "4", "--prune", "--max-repack-size", "512M")
    record_verified(snapshot_id, expected, staged_bytes)


if __name__ == "__main__":
    main()
