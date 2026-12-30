"""One serial queue, immutable detection runs and append-only score revisions."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import versions

TIMEOUT = 30 * 60


def schema(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS piano_jobs (
          id TEXT PRIMARY KEY, project TEXT NOT NULL, status TEXT NOT NULL,
          start REAL NOT NULL, end REAL NOT NULL, engine TEXT NOT NULL, result TEXT,
          error TEXT, progress INTEGER DEFAULT 0, cancel INTEGER DEFAULT 0,
          created TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    if "version" not in {row[1] for row in db.execute("PRAGMA table_info(piano_jobs)")}:
        try:
            db.execute("ALTER TABLE piano_jobs ADD COLUMN version TEXT NOT NULL DEFAULT 'sssss'")
        except sqlite3.OperationalError as error:
            if "duplicate column name" not in str(error):
                raise
    db.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS piano_active ON piano_jobs(project)
        WHERE status IN ('queued','running')
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS piano_revisions (
          project TEXT NOT NULL, analysis TEXT NOT NULL, variant TEXT NOT NULL,
          revision INTEGER NOT NULL, score TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (project, analysis, variant, revision)
        )
    """)


def source(folder, count, version=versions.STANDARD):
    if count == 4 and version != versions.STANDARD:
        return versions.inputs(folder, version)["piano"]
    names = {4: "refined/piano.wav", 6: "piano.wav", 16: "b_piano.wav"}
    path = folder / names.get(count, "missing")
    if count == 16 and not path.is_file():
        path = folder / "c_piano.wav"
    return path


def claim(store):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM version_jobs WHERE status='running'").fetchone():
            return None
        for table in ("projects", "refinement_jobs", "lyrics_jobs", "harmony_jobs"):
            if db.execute(f"SELECT 1 FROM {table} WHERE status IN ('queued','running')").fetchone():
                return None
        row = db.execute("""
            SELECT j.*, p.stem_count FROM piano_jobs j JOIN projects p ON p.id=j.project
            WHERE j.status='queued' AND NOT EXISTS (SELECT 1 FROM piano_jobs WHERE status='running')
            ORDER BY j.rowid LIMIT 1
        """).fetchone()
        if row:
            db.execute("UPDATE piano_jobs SET status='running' WHERE id=?", (row["id"],))
            return row


def interrupt(store):
    with store.connection() as db:
        db.execute("""UPDATE piano_jobs SET status=CASE WHEN cancel THEN 'cancelled' ELSE 'failed' END,
                   error=CASE WHEN NOT cancel THEN 'Restart przerwał analizę. Ponów próbę.' END
                   WHERE status='running'""")


def run(store, job):
    path = source(store.root / job["project"], job["stem_count"], job["version"])
    key = job["id"]
    result, error = None, None
    try:
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "notes.json"
            command = [sys.executable, "-m", "song2me.piano_inference", str(path),
                       str(job["start"]), str(job["end"]), str(output)]
            deadline = time.monotonic() + TIMEOUT
            with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as child:
                try:
                    while True:
                        try:
                            child.communicate(timeout=1)
                            break
                        except subprocess.TimeoutExpired as pending:
                            lines = (pending.output or b"").splitlines()
                            progress = min(95, int(lines[-1])) if lines and lines[-1].isdigit() else 0
                            with store.connection() as db:
                                active = db.execute("""UPDATE piano_jobs SET progress=?
                                    WHERE id=? AND status='running' AND cancel=0""", (progress, key)).rowcount
                            if not active or time.monotonic() > deadline:
                                raise TimeoutError
                finally:
                    if child.poll() is None:
                        child.kill()
                if child.returncode:
                    raise ValueError
            result = output.read_text()
            notes = json.loads(result)["notes"]
            if not 0 < len(notes) <= 20000:
                error = "Brak nut lub zbyt wiele zdarzeń. Sprawdź nagranie i wybierz inny zakres."
                result = None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        error = "Analiza pianina nie powiodła się. Ponów próbę lub wybierz analizę w przeglądarce."
        result = None
    status = "failed" if error else "ready"
    with store.connection() as db:
        db.execute("""
            UPDATE piano_jobs SET status=CASE WHEN cancel THEN 'cancelled' ELSE ? END,
              result=CASE WHEN NOT cancel THEN ? END, error=CASE WHEN NOT cancel THEN ? END,
              progress=CASE WHEN NOT cancel AND ?='ready' THEN 100 ELSE progress END
            WHERE id=? AND status='running'
        """, (status, result, error, status, key))
