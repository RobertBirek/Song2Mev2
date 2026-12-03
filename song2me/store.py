import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

STEMS = ("vocals", "bass", "drums", "other")
STEMS_2 = ("vocals", "instrumental")
STEMS_6 = ("vocals", "bass", "drums", "guitar", "piano", "other")
STEMS_16 = tuple(f"{group}_{stem}" for group, stems in (("a", STEMS), ("b", STEMS_6), ("c", STEMS_6)) for stem in stems)
UPLOAD_BYTES = 100 * 1024**2
MAX_SECONDS = 300
# Original (100 MiB) + decoded stereo PCM and up to six 51 MiB stems.
# Reserve space for the larger mode before accepting an upload.
LIMIT = 5120 // 512


class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL,
                    error TEXT, mix TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(projects)")}
            if "stem_count" not in columns:
                try:
                    db.execute("ALTER TABLE projects ADD COLUMN stem_count INTEGER NOT NULL DEFAULT 4")
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error):
                        raise
            if "model" not in columns:
                try:
                    db.execute("ALTER TABLE projects ADD COLUMN model TEXT NOT NULL DEFAULT 'melband'")
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error):
                        raise

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.root / "projects.sqlite3", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def reserve(self, name):
        project = uuid.uuid4().hex
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COALESCE(SUM(CASE WHEN stem_count=16 THEN 2 ELSE 1 END),0) FROM projects").fetchone()[0] >= LIMIT:
                return None
            db.execute("INSERT INTO projects(id,name,status) VALUES (?,?,'uploading')",
                       (project, name))
        return project

    def update(self, project, status, error=None):
        with self.connection() as db:
            db.execute("UPDATE projects SET status=?,error=? WHERE id=?", (status, error, project))

    def claim(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM projects WHERE status='running'").fetchone():
                return None
            row = db.execute(
                "SELECT id FROM projects WHERE status='queued' ORDER BY created,rowid LIMIT 1"
            ).fetchone()
            if row:
                db.execute("UPDATE projects SET status='running' WHERE id=?", (row["id"],))
                return row["id"]
        return None

    def enqueue(self, project, stem_count, model="melband"):
        if stem_count not in (2, 4, 6, 16) or model not in ("melband", "demucs") or (stem_count == 16 and model != "demucs"):
            return False
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT stem_count, status FROM projects WHERE id=?", (project,)).fetchone()
            if not row or row["status"] not in ("uploaded", "failed"):
                return False
            used = db.execute("SELECT COALESCE(SUM(CASE WHEN stem_count=16 THEN 2 ELSE 1 END),0) FROM projects").fetchone()[0]
            if used - (2 if row["stem_count"] == 16 else 1) + (2 if stem_count == 16 else 1) > LIMIT:
                return False
            return db.execute(
                "UPDATE projects SET status='queued', stem_count=?, model=?, error=NULL "
                "WHERE id=? AND status IN ('uploaded','failed')",
                (stem_count, model, project),
            ).rowcount == 1

    def list(self):
        with self.connection() as db:
            return db.execute("SELECT * FROM projects ORDER BY created DESC,rowid DESC").fetchall()

    def find(self, project):
        with self.connection() as db:
            return db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()

    def save_mix(self, project, mix):
        with self.connection() as db:
            return db.execute("UPDATE projects SET mix=? WHERE id=? AND status='ready'",
                              (mix, project)).rowcount

    def mark_deleting(self, project):
        with self.connection() as db:
            return db.execute("""
                UPDATE projects SET status='deleting'
                WHERE id=? AND status IN ('uploaded','queued','ready','failed')
            """, (project,)).rowcount

    def forget(self, project):
        with self.connection() as db:
            db.execute("DELETE FROM projects WHERE id=?", (project,))
