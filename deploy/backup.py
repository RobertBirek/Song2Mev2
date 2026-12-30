"""Run with python3 -m deploy.backup from the Song2Me checkout."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path

from song2me import versions
from song2me.audition import TRACKS, read_audition
from song2me.audio_validation import REFINED, STEM_SETS, validate_tracks

ROOT = Path("/var/lib/docker/volumes/song2me_projects/_data")
REPO = Path("/opt/backups/song2me-restic")
DB = "projects.sqlite3"
VERIFIED = Path("/var/lib/song2me-backup/verified.json")
PENDING = "song2me-pending"
VERIFIED_TAGS = "song2me,song2me-verified"
RESERVE = 8 * 1024**3
RESTIC_MARGIN = 256 * 1024**2


@contextmanager
def workspace(state):
    """Only the lock holder may remove the previous run's private scratch data."""
    state.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(state, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError(f"Wymagany prywatny katalog {state} (0700)")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        work = state / "work"
        if work.is_symlink() or work.is_mount():
            raise ValueError("Nieprawidłowy katalog roboczy kopii")
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(mode=0o700)
        try:
            yield work
        finally:
            shutil.rmtree(work)
    finally:
        os.close(fd)


def require_space(path, size=0):
    available = shutil.disk_usage(path).free - RESERVE
    if available < size:
        raise OSError(f"Brak rezerwy miejsca na kopię: {path}")
    return available


def estimated_bytes(folder):
    # Allow for directories, block rounding and sparse files expanded by copying.
    total = 4096
    for path in folder.rglob("*"):
        info = path.lstat()
        total += max(info.st_blocks * 512, info.st_size + 4096)
    return total


def full_id(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def published_id(snapshots, original):
    # Restic 0.16.4 preserves the pre-tag ID in "original", even after copy.
    matches = [s.get("id") for s in snapshots if s.get("original") == original]
    if len(matches) != 1 or not full_id(matches[0]):
        raise ValueError("Nie można jednoznacznie ustalić identyfikatora kopii")
    return matches[0]


def fingerprint(hashes):
    entries = sorted((str(path), digest.hex()) for path, digest in hashes.items())
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def write_marker(target, text):
    pending = target.with_suffix(".tmp")
    pending.unlink(missing_ok=True)
    with pending.open("x") as stream:
        stream.write(text)
    pending.replace(target)


def record_verified(snapshot_id, hashes, size, target=VERIFIED, *, original=None):
    record = {"id": snapshot_id, "sha256": fingerprint(hashes), "bytes": size}
    if original is not None:
        record["original"] = original
    write_marker(target, json.dumps(record))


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
        if (db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='piano_jobs'").fetchone()
                and db.execute("SELECT 1 FROM piano_jobs WHERE status IN ('queued','running')").fetchone()):
            raise BlockingIOError("piano_jobs")
        active = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='version_jobs'").fetchone():
            if db.execute("SELECT 1 FROM version_jobs WHERE status IN ('queued','running')").fetchone():
                raise BlockingIOError("version_jobs")
            active = dict(db.execute("SELECT project,selected FROM version_jobs"))
        refined = dict(db.execute("SELECT project,status FROM refinement_jobs"))
        projects = db.execute("SELECT id,status,stem_count,model FROM projects").fetchall()
        count = 0
        for project, status, size, model in projects:
            if status not in ("uploaded", "ready", "failed"):
                raise BlockingIOError(status)
            if not re.fullmatch("[0-9a-f]{32}", project):
                raise ValueError("Nieprawidłowy identyfikator")
            path = folder / project
            if not (path / "original").stat().st_size:
                raise ValueError("Pusty oryginał")
            if status == "uploaded" and model == "audition":
                if not read_audition(path):
                    raise ValueError("Niepełne porównanie wokali")
                count += len(TRACKS)
            if status != "ready":
                continue
            names = STEM_SETS[size]
            frames = validate_tracks(path, names)
            count += len(names)
            if refined.get(project) == "ready":
                validate_tracks(path / "refined", REFINED, frames)
                count += len(REFINED)
                if project in active and not versions.available(path, active[project]):
                    raise ValueError("Niepełna wersja instrumentów")
                for directory in (path / "versions").glob("*"):
                    if not versions.available(path, directory.name):
                        raise ValueError("Uszkodzony zestaw ścieżek")
                    names = [name for name, file in versions.paths(path, directory.name).items()
                             if file.parent == directory]
                    validate_tracks(directory, names, frames)
                    count += len(names)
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
                                    "--no-cache", *args], cwd=cwd, text=True,
                                   env={**os.environ, "TMPDIR": str(VERIFIED.parent / "work")})


def discard_pending():
    # The workspace lock excludes another local backup. Never forget a mixed-tag
    # snapshot, and never prune an unchecked repository after an interrupted run.
    snapshots = json.loads(restic("snapshots", "--json", "--tag", PENDING))
    stale = [s["id"] for s in snapshots if s.get("tags") == [PENDING]]
    if stale:
        if not all(map(full_id, stale)):
            raise ValueError("Nieprawidłowy identyfikator oczekującej kopii")
        restic("check")
        restic("forget", "--prune", "--max-repack-size", "0", *stale)


def rotate():
    # Legacy snapshots with only "song2me" may include failed restore checks.
    repack = min(512 * 1024**2, max(0, require_space(REPO) - RESTIC_MARGIN))
    restic("forget", "--tag", VERIFIED_TAGS, "--group-by", "tags", "--keep-last", "3",
           "--keep-daily", "7", "--keep-weekly", "4", "--prune", "--max-repack-size", str(repack))


def main(*, cleanup=False):
    os.umask(0o077)
    with workspace(VERIFIED.parent) as work:
        if cleanup:
            return
        require_space(work)
        require_space(REPO)
        discard_pending()
        require_space(ROOT)
        size = estimated_bytes(ROOT)
        shared = work.stat().st_dev == REPO.stat().st_dev
        require_space(work, size + RESTIC_MARGIN)
        require_space(REPO, (2 * size if shared else size) + RESTIC_MARGIN)
        stage = work / "projects"
        stage.mkdir()
        snapshot(ROOT, stage)
        expected = file_hashes(stage)
        staged_bytes = estimated_bytes(stage)
        require_space(work, RESTIC_MARGIN)
        require_space(REPO, staged_bytes + RESTIC_MARGIN)
        result = restic("backup", "--json", "--tag", PENDING, ".", cwd=stage)
        original = json.loads(result.splitlines()[-1])["snapshot_id"]
        if not full_id(original):
            raise ValueError("Nieprawidłowy identyfikator kopii")
        shutil.rmtree(stage)
        require_space(REPO)
        require_space(work, staged_bytes + RESTIC_MARGIN)
        restic("restore", original, "--target", stage, "--verify")
        require_space(work)
        require_space(REPO)
        projects, tracks = verify_restore(stage, expected)
        shutil.rmtree(stage)
        restic("check")
        restic("tag", "--set", VERIFIED_TAGS, original)
        snapshots = json.loads(restic("snapshots", "--json", "--tag", VERIFIED_TAGS))
        snapshot_id = published_id(snapshots, original)
        rotate()
        record_verified(snapshot_id, expected, staged_bytes, VERIFIED, original=original)
        print(f"{snapshot_id}: odtworzono {projects} projektów, {tracks} WAV, "
              f"zgodne SHA-256 dla {len(expected)} plików", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cleanup", action="store_true")
    main(cleanup=parser.parse_args().cleanup)
