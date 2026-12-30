"""Host checks for Song2Me. Run via song2me-monitor.service."""
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

from deploy.backup import DB, REPO, RESERVE, ROOT, VERIFIED, full_id, write_marker
from deploy.backup_s3 import STATE

LAST_RESTORE = STATE / "last-restore"
HISTORY = Path("/run/song2me-monitor/queue.json")
LOCAL_LIMIT = 30 * 3600
# Weekly restore is evaluated only during the daily S3 copy.
S3_LIMIT = 8 * 86400 + 12 * 3600
MAX_SAMPLE_GAP = 12 * 60
IDLE_LIMIT = 15 * 60
RUNNING_LIMIT = 4 * 3600 + 15 * 60
JOBS = """
    SELECT kind, project, created, status FROM (
        SELECT 'projects' AS kind, id AS project, created, status FROM projects
        UNION ALL SELECT 'lyrics', project, created, status FROM lyrics_jobs
        UNION ALL SELECT 'refinement', project, created, status FROM refinement_jobs
        UNION ALL SELECT 'harmony', project, created, status FROM harmony_jobs
    ) WHERE status IN ('queued', 'running', 'failed')
"""


def command(*args):
    return subprocess.run(args, timeout=8, check=True, text=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}).stdout


def containers():
    rows = command("/usr/bin/docker", "compose", "--project-name", "song2me", "--env-file", "/dev/null",
                   "ps", "--all", "--format", "{{.Service}}|{{.State}}|{{.Health}}")
    services = {"api": [], "worker": []}
    for row in rows.splitlines():
        name, state, health = row.split("|")
        if name in services:
            services[name].append((state, health))
    for name, instances in services.items():
        if len(instances) != 1:
            yield f"{name}: liczba kontenerów {len(instances)}, wymagany jeden"
        elif instances[0][0] != "running":
            yield f"{name}: kontener nie działa"
        elif instances[0][1] != "healthy":
            yield f"{name}: brak potwierdzenia zdrowia"


def unit_problem(unit):
    output = command("/usr/bin/systemctl", "show",
                     "--property=LoadState,ActiveState,Result,OnSuccess,NRestarts,StartLimitBurst", unit)
    fields = dict(line.split("=", 1) for line in output.splitlines())
    state = fields.get("ActiveState")
    if fields.get("LoadState") != "loaded":
        return "jednostka niedostępna"
    if unit.endswith(".timer"):
        if state != "active":
            return "timer nieaktywny"
    elif state in ("activating", "deactivating"):
        # Long attempts can outlive systemd's rate-limit window. NRestarts
        # excludes the original start, which counts towards StartLimitBurst.
        if not all(fields.get(key, "").isdecimal() for key in ("NRestarts", "StartLimitBurst")):
            return "brak poprawnych danych o liczbie ponowień"
        if int(fields["NRestarts"]) >= int(fields["StartLimitBurst"]):
            return "przekroczony limit ponowień"
    elif state not in ("inactive", "active") or fields.get("Result") != "success":
        return "usługa zakończona błędem"
    if unit == "song2me-backup.service" and "song2me-s3.service" not in fields.get("OnSuccess", "").split():
        return "brak powiązania z S3"


def read_record(path):
    # Read the content and timestamp of the same inode, even during atomic publication.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 4096:
            raise ValueError
        return stream.read(info.st_size).decode("ascii"), info.st_mtime


def marker_problem(path, limit):
    content, modified = read_record(path)
    if not 0 <= time.time() - modified <= limit:
        return "przekroczony termin lub data w przyszłości"
    if path == VERIFIED:
        data = json.loads(content)
        if (not isinstance(data, dict) or not full_id(data.get("id")) or not full_id(data.get("sha256"))
                or ("original" in data and not full_id(data["original"]))
                or type(data.get("bytes")) is not int or data["bytes"] <= 0):
            return "nieprawidłowe potwierdzenie"
    elif not full_id(content):
        return "nieprawidłowe potwierdzenie"


def queue_rows():
    path = ROOT / DB
    wal, shm, journal = (ROOT / (DB + suffix) for suffix in ("-wal", "-shm", "-journal"))
    for attempt in range(3):
        if attempt:
            # A writer may have created the WAL but not its shared-memory index yet.
            time.sleep(0.1)
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or journal.exists() or wal.is_symlink() or shm.is_symlink():
            raise ValueError
        # With no WAL, even mode=ro tries to create sidecars on a WAL-mode database.
        # Accept a lockless read only if the database stayed closed and unchanged.
        live = wal.exists()
        if live and not shm.exists():
            continue
        uri = path.as_uri() + ("?mode=ro" if live else "?mode=ro&immutable=1")
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                rows = db.execute(JOBS).fetchall()
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='version_jobs'").fetchone():
                    rows.extend(db.execute("""SELECT 'versions', project, created, status FROM version_jobs
                        WHERE status IN ('queued','running','failed')"""))
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='piano_jobs'").fetchone():
                    rows.extend(db.execute("""SELECT 'piano', id, created, status FROM piano_jobs
                        WHERE status IN ('queued','running') OR
                            (status='failed' AND rowid IN (SELECT MAX(rowid) FROM piano_jobs GROUP BY project))"""))
        except sqlite3.OperationalError:
            if live != wal.exists():
                continue
            raise
        after = path.lstat()
        if live or (not wal.exists() and not journal.exists() and before.st_ino == after.st_ino
                    and before.st_ctime_ns == after.st_ctime_ns):
            return rows
    raise sqlite3.OperationalError


def previous_observation():
    try:
        content, _ = read_record(HISTORY)
    except FileNotFoundError:
        return None, {}
    record = json.loads(content)
    at, seen = record["at"], record["seen"]
    if (type(at) is not int or not isinstance(seen, dict)
            or any(not full_id(key) or type(start) is not int or not 0 <= start <= at for key, start in seen.items())):
        raise ValueError
    return at, seen


def queue_problems(jobs):
    now = int(time.monotonic())
    try:
        at, seen = previous_observation()
    except (ValueError, KeyError, TypeError, RecursionError):
        yield "błędna historia obserwacji kolejki"
        at, seen = None, {}
    new = jobs["failed"].difference(seen)
    if at is not None and new:
        yield f"nowe błędy zadań: {len(new)}"
    if at is None or not 0 <= now - at <= MAX_SAMPLE_GAP:
        seen = {}
    # A busy worker is allowed to leave all lower-priority queues waiting.
    watched = jobs["running"] or jobs["queued"]
    current = {key: seen.get(key, now) for key in watched | jobs["failed"]}
    elapsed = now - min((current[key] for key in watched), default=now)
    if len(jobs["running"]) > 1:
        yield "równoległe zadania running"
    elif jobs["running"]:
        if elapsed >= RUNNING_LIMIT:
            yield "zadanie running od co najmniej 4 h 15 min"
    elif elapsed >= IDLE_LIMIT:
        yield "kolejka czeka bez aktywnego zadania co najmniej 15 min"
    write_marker(HISTORY, json.dumps({"at": now, "seen": current}))


def main():
    if len(sys.argv) != 1:
        print("Song2Me: monitor nie przyjmuje parametrów")
        return 2
    problems = []
    try:
        problems.extend(containers())
    except (OSError, ValueError, subprocess.SubprocessError):
        problems.append("Compose: błąd odczytu stanu kontenerów")
    for unit in ("song2me-backup.timer", "song2me-backup.service", "song2me-s3.service"):
        try:
            issue = unit_problem(unit)
        except (OSError, ValueError, subprocess.SubprocessError):
            issue = "błąd odczytu stanu systemd"
        if issue:
            problems.append(f"{unit}: {issue}")
    for label, path in (("projekty", ROOT), ("Restic", REPO), ("kopia lokalna", VERIFIED.parent),
                        ("kopia S3", LAST_RESTORE.parent)):
        try:
            if shutil.disk_usage(path).free < RESERVE:
                problems.append(f"{label}: mniej niż 8 GiB wolnego miejsca")
        except OSError:
            problems.append(f"{label}: błąd kontroli miejsca")
    for path, limit in ((VERIFIED, LOCAL_LIMIT), (LAST_RESTORE, S3_LIMIT)):
        try:
            issue = marker_problem(path, limit)
        except (OSError, ValueError, RecursionError):
            issue = "brak lub błąd odczytu potwierdzenia"
        if issue:
            problems.append(f"{path.name}: {issue}")
    summary = ""
    try:
        jobs = {"running": set(), "queued": set(), "failed": set()}
        for row in queue_rows():
            # Include status and creation stamp for identity only. An old project
            # can be enqueued again without any change to projects.created.
            jobs[row[3]].add(hashlib.sha256(repr(row).encode()).hexdigest())
    except (OSError, sqlite3.Error, ValueError):
        problems.append("SQLite: błąd odczytu kolejki")
    else:
        summary = "; " + " ".join(f"{key}={len(values)}" for key, values in jobs.items())
        try:
            problems.extend(queue_problems(jobs))
        except OSError:
            problems.append("błąd dostępu do historii obserwacji kolejki")
    result = "ALARM: " + "; ".join(problems) if problems else "OK"
    print(f"Song2Me: {result}{summary}")
    return int(bool(problems))


if __name__ == "__main__":
    sys.exit(main())
