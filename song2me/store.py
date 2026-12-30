import hashlib
import json
import shutil
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import piano_queue, versions

STEMS = ("vocals", "bass", "drums", "other")
STEMS_2 = ("vocals", "instrumental")
STEMS_6 = ("vocals", "bass", "drums", "guitar", "piano", "other")
STEMS_16 = tuple(f"{group}_{stem}" for group, stems in (("a", STEMS), ("b", STEMS_6), ("c", STEMS_6)) for stem in stems)
UPLOAD_BYTES = 100 * 1024**2
MAX_SECONDS = 600
# Up to 100 MiB original plus ten minutes of decoded PCM and six stems
# fits within 1 GiB. The 16-stem comparison reserves two such slots.
LIMIT = 5


class InsufficientSpace(Exception):
    """The volume cannot accommodate all reserved and requested audio."""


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
            db.execute("""
                CREATE TABLE IF NOT EXISTS lyrics_jobs (
                    project TEXT PRIMARY KEY, status TEXT NOT NULL, error TEXT,
                    result TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS refinement_jobs (
                    project TEXT PRIMARY KEY, status TEXT NOT NULL, error TEXT,
                    created TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS fragments (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, name TEXT NOT NULL,
                    start REAL NOT NULL, end REAL NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS mix_presets (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, name TEXT NOT NULL,
                    mix TEXT NOT NULL, UNIQUE(project, name)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS harmony (
                    project TEXT PRIMARY KEY, result TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS harmony_jobs (
                    project TEXT PRIMARY KEY, status TEXT NOT NULL, error TEXT, result TEXT,
                    created TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS piano_scores (
                    project TEXT PRIMARY KEY, result TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS song_tabs (
                    project TEXT NOT NULL, instrument TEXT NOT NULL, result TEXT NOT NULL,
                    PRIMARY KEY(project, instrument)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS riffs (
                    fragment TEXT NOT NULL, instrument TEXT NOT NULL, result TEXT NOT NULL,
                    PRIMARY KEY(fragment, instrument)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS setlists (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, project_ids TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1
                )
            """)
            piano_queue.schema(db)
            versions.schema(db)
            job_columns = {row["name"] for row in db.execute("PRAGMA table_info(lyrics_jobs)")}
            if "result" not in job_columns:
                try:
                    db.execute("ALTER TABLE lyrics_jobs ADD COLUMN result TEXT")
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error):
                        raise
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
            if "metadata" not in columns:
                try:
                    db.execute("ALTER TABLE projects ADD COLUMN metadata TEXT")
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error):
                        raise
            if "lyrics" not in columns:
                try:
                    db.execute("ALTER TABLE projects ADD COLUMN lyrics TEXT")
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

    def _has_space(self, db, needed_mib, replacing=None):
        # The caller holds BEGIN IMMEDIATE. Count retries once and account
        # for work accepted since a file was originally uploaded.
        pending = db.execute("""
            SELECT COALESCE(SUM(CASE WHEN stem_count=16 THEN 2 ELSE 1 END),0)
            FROM projects WHERE status IN ('uploading','uploaded','queued','running')
            AND id IS NOT ?
        """, (replacing,)).fetchone()[0]
        refinements = db.execute(
            "SELECT COUNT(*) FROM refinement_jobs WHERE status IN ('queued','running')"
        ).fetchone()[0]
        pending += db.execute("SELECT COUNT(*) FROM version_jobs WHERE status IN ('queued','running')").fetchone()[0]
        return shutil.disk_usage(self.root).free >= (pending * 1024 + needed_mib + refinements * 512) * 1024**2

    def reserve(self, name):
        project = uuid.uuid4().hex
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._has_space(db, 1024):
                return None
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
            if (db.execute("SELECT 1 FROM projects WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM lyrics_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM refinement_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM harmony_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM version_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM piano_jobs WHERE status='running'").fetchone()):
                return None
            row = db.execute(
                "SELECT id FROM projects WHERE status='queued' ORDER BY created,rowid LIMIT 1"
            ).fetchone()
            if row:
                db.execute("UPDATE projects SET status='running' WHERE id=?", (row["id"],))
                return row["id"]
        return None

    def enqueue(self, project, stem_count, model="melband"):
        if stem_count not in (2, 4, 6, 16) or model not in ("melband", "demucs", "demucs_6s", "audition"):
            return False
        if (stem_count == 16 and model != "demucs") or (model in ("demucs_6s", "audition") and stem_count != 4):
            return False
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT stem_count, status FROM projects WHERE id=?", (project,)).fetchone()
            if not row or row["status"] not in ("uploaded", "failed"):
                return False
            used = db.execute("SELECT COALESCE(SUM(CASE WHEN stem_count=16 THEN 2 ELSE 1 END),0) FROM projects").fetchone()[0]
            if used - (2 if row["stem_count"] == 16 else 1) + (2 if stem_count == 16 else 1) > LIMIT:
                return False
            if not self._has_space(db, 2048 if stem_count == 16 else 1024, replacing=project):
                raise InsufficientSpace
            return db.execute(
                "UPDATE projects SET status='queued', stem_count=?, model=?, error=NULL "
                "WHERE id=? AND status IN ('uploaded','failed')",
                (stem_count, model, project),
            ).rowcount == 1

    def list(self):
        with self.connection() as db:
            return db.execute("SELECT * FROM projects ORDER BY created DESC,rowid DESC").fetchall()

    @staticmethod
    def _setlist(row):
        return {**dict(row), "project_ids": json.loads(row["project_ids"])}

    def list_setlists(self):
        with self.connection() as db:
            return [self._setlist(row) for row in db.execute("SELECT * FROM setlists ORDER BY rowid")]

    def add_setlist(self, name, project_ids, *, legacy=False):
        encoded = json.dumps(project_ids, ensure_ascii=True)
        identifier = "legacy-" + hashlib.sha256(encoded.encode()).hexdigest() if legacy else uuid.uuid4().hex
        with self.connection() as db:
            db.execute("INSERT INTO setlists(id,name,project_ids) VALUES (?,?,?) ON CONFLICT(id) DO NOTHING",
                       (identifier, name, encoded))
            return self._setlist(db.execute("SELECT * FROM setlists WHERE id=?", (identifier,)).fetchone())

    def update_setlist(self, identifier, name, project_ids, revision):
        with self.connection() as db:
            row = db.execute("""
                UPDATE setlists SET name=?,project_ids=?,revision=revision+1
                WHERE id=? AND revision=? RETURNING *
            """, (name, json.dumps(project_ids), identifier, revision)).fetchone()
            return self._setlist(row) if row is not None else None

    def find(self, project):
        with self.connection() as db:
            return db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()

    def save_mix(self, project, mix):
        with self.connection() as db:
            return db.execute("UPDATE projects SET mix=? WHERE id=? AND status='ready'",
                              (mix, project)).rowcount

    def finish_import(self, project, name, metadata):
        with self.connection() as db:
            return db.execute(
                "UPDATE projects SET name=?,metadata=?,status='uploaded' WHERE id=? AND status='uploading'",
                (name, metadata, project),
            ).rowcount == 1

    def list_mix_presets(self, project):
        with self.connection() as db:
            rows = db.execute("SELECT id,name,mix FROM mix_presets WHERE project=? ORDER BY rowid", (project,))
            return [{"id": row["id"], "name": row["name"], "mix": json.loads(row["mix"])} for row in rows]

    def add_mix_preset(self, project, name, mix):
        preset = uuid.uuid4().hex
        with self.connection() as db:
            added = db.execute("""
                INSERT INTO mix_presets(id,project,name,mix)
                SELECT ?,id,?,? FROM projects WHERE id=? AND status='ready'
                ON CONFLICT(project,name) DO NOTHING
            """, (preset, name, mix, project)).rowcount
        return preset if added else None

    def delete_mix_preset(self, project, preset):
        with self.connection() as db:
            return db.execute("DELETE FROM mix_presets WHERE project=? AND id=?", (project, preset)).rowcount == 1

    def save_metadata(self, project, metadata):
        with self.connection() as db:
            return db.execute("UPDATE projects SET metadata=? WHERE id=? AND status NOT IN ('uploading','deleting')",
                              (metadata, project)).rowcount == 1

    def fill_metadata(self, project, candidates):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT metadata FROM projects WHERE id=? AND status NOT IN ('uploading','deleting')",
                             (project,)).fetchone()
            if row is None:
                return None
            metadata = json.loads(row["metadata"]) if row["metadata"] else {}
            added = {field: value for field, value in candidates.items() if not (metadata.get(field) or "").strip()}
            if added:
                db.execute("UPDATE projects SET metadata=? WHERE id=?",
                           (json.dumps({**metadata, **added}, ensure_ascii=False), project))
            return added

    def save_lyrics(self, project, lyrics):
        with self.connection() as db:
            return db.execute("UPDATE projects SET lyrics=? WHERE id=? AND status='ready'",
                              (lyrics, project)).rowcount == 1

    def find_harmony(self, project):
        with self.connection() as db:
            row = db.execute("SELECT result FROM harmony WHERE project=?", (project,)).fetchone()
            return json.loads(row["result"]) if row else None

    def save_harmony(self, project, result):
        with self.connection() as db:
            return db.execute("""
                INSERT INTO harmony(project,result)
                SELECT id,? FROM projects WHERE id=? AND status='ready'
                ON CONFLICT(project) DO UPDATE SET result=excluded.result
            """, (result, project)).rowcount == 1

    def enqueue_harmony(self, project):
        with self.connection() as db:
            return db.execute("""
                INSERT INTO harmony_jobs(project,status,error,result)
                SELECT id,'queued',NULL,NULL FROM projects WHERE id=? AND status='ready'
                ON CONFLICT(project) DO UPDATE SET status='queued',error=NULL,result=NULL,created=CURRENT_TIMESTAMP
                WHERE harmony_jobs.status NOT IN ('queued','running')
            """, (project,)).rowcount == 1

    def find_harmony_job(self, project):
        with self.connection() as db:
            return db.execute("SELECT status,error,result FROM harmony_jobs WHERE project=?", (project,)).fetchone()

    def claim_harmony(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if (db.execute("SELECT 1 FROM projects WHERE status IN ('queued','running')").fetchone() or
                    db.execute("SELECT 1 FROM lyrics_jobs WHERE status IN ('queued','running')").fetchone() or
                    db.execute("SELECT 1 FROM refinement_jobs WHERE status IN ('queued','running')").fetchone() or
                    db.execute("SELECT 1 FROM harmony_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM version_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM piano_jobs WHERE status='running'").fetchone()):
                return None
            row = db.execute("SELECT project FROM harmony_jobs WHERE status='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE harmony_jobs SET status='running' WHERE project=?", (row["project"],))
                return row["project"]
        return None

    def finish_harmony(self, project, status, error=None, result=None):
        with self.connection() as db:
            return db.execute("UPDATE harmony_jobs SET status=?,error=?,result=? WHERE project=? AND status='running'",
                              (status, error, result, project)).rowcount == 1

    def interrupt_harmony_jobs(self):
        with self.connection() as db:
            db.execute("UPDATE harmony_jobs SET status='failed',error=? WHERE status='running'",
                       ("Analizę akordów przerwano przez restart serwera.",))

    def list_fragments(self, project):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,name,start,end FROM fragments WHERE project=? ORDER BY start,rowid", (project,)
            )]

    def add_fragment(self, project, name, start, end):
        fragment = uuid.uuid4().hex
        with self.connection() as db:
            inserted = db.execute(
                "INSERT INTO fragments(id,project,name,start,end) "
                "SELECT ?,id,?,?,? FROM projects WHERE id=? AND status='ready'",
                (fragment, name, start, end, project),
            ).rowcount
        return {"id": fragment, "name": name, "start": start, "end": end} if inserted else None

    def delete_fragment(self, project, fragment):
        with self.connection() as db:
            deleted = db.execute("DELETE FROM fragments WHERE project=? AND id=?", (project, fragment)).rowcount
            if deleted:
                db.execute("DELETE FROM riffs WHERE fragment=?", (fragment,))
            return deleted == 1

    def find_fragment(self, project, fragment):
        with self.connection() as db:
            return db.execute("SELECT start,end FROM fragments WHERE project=? AND id=?",
                              (project, fragment)).fetchone()

    def find_tab(self, project, instrument):
        with self.connection() as db:
            row = db.execute("SELECT result FROM song_tabs WHERE project=? AND instrument=?",
                             (project, instrument)).fetchone()
            return row["result"] if row else None

    def save_tab(self, project, instrument, result):
        with self.connection() as db:
            return db.execute("""
                INSERT INTO song_tabs(project,instrument,result)
                SELECT id,?,? FROM projects WHERE id=? AND status='ready'
                ON CONFLICT(project,instrument) DO UPDATE SET result=excluded.result
            """, (instrument, result, project)).rowcount == 1

    def find_riff(self, project, fragment, instrument):
        with self.connection() as db:
            return db.execute("""
                SELECT r.result FROM fragments f LEFT JOIN riffs r ON r.fragment=f.id AND r.instrument=?
                WHERE f.project=? AND f.id=?
            """, (instrument, project, fragment)).fetchone()

    def save_riff(self, project, fragment, instrument, result):
        with self.connection() as db:
            return db.execute("""
                INSERT INTO riffs(fragment,instrument,result)
                SELECT f.id,?,? FROM fragments f JOIN projects p ON p.id=f.project
                WHERE f.project=? AND f.id=? AND p.status='ready'
                ON CONFLICT(fragment,instrument) DO UPDATE SET result=excluded.result
            """, (instrument, result, project, fragment)).rowcount == 1

    def enqueue_lyrics(self, project):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM projects WHERE id=?", (project,)).fetchone()
            if not row or row["status"] != "ready":
                return False
            current = db.execute("SELECT status FROM lyrics_jobs WHERE project=?", (project,)).fetchone()
            if current and current["status"] in ("queued", "running"):
                return False
            db.execute("INSERT INTO lyrics_jobs(project,status,error,result,created) VALUES (?,'queued',NULL,NULL,CURRENT_TIMESTAMP) "
                       "ON CONFLICT(project) DO UPDATE SET status='queued',error=NULL,result=NULL,created=CURRENT_TIMESTAMP", (project,))
            return True

    def claim_lyrics(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if (db.execute("SELECT 1 FROM projects WHERE status IN ('queued','running')").fetchone() or
                    db.execute("SELECT 1 FROM lyrics_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM refinement_jobs WHERE status IN ('queued','running')").fetchone() or
                    db.execute("SELECT 1 FROM harmony_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM version_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM piano_jobs WHERE status='running'").fetchone()):
                return None
            row = db.execute("SELECT project FROM lyrics_jobs WHERE status='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE lyrics_jobs SET status='running' WHERE project=?", (row["project"],))
            return row["project"]

    def finish_lyrics(self, project, status, error=None, result=None):
        if status not in ("ready", "failed"):
            raise ValueError("Niepoprawny stan transkrypcji.")
        with self.connection() as db:
            return db.execute("UPDATE lyrics_jobs SET status=?,error=?,result=? WHERE project=? AND status='running'",
                              (status, error, result, project)).rowcount == 1

    def find_lyrics_job(self, project):
        with self.connection() as db:
            return db.execute("SELECT * FROM lyrics_jobs WHERE project=?", (project,)).fetchone()

    def interrupt_lyrics_jobs(self):
        with self.connection() as db:
            db.execute("UPDATE lyrics_jobs SET status='failed',error=? WHERE status='running'",
                       ("Transkrypcję przerwano przez restart serwera.",))

    def enqueue_refinement(self, project):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status, stem_count FROM projects WHERE id=?", (project,)).fetchone()
            if not row or row["status"] != "ready" or row["stem_count"] != 4:
                return False
            current = db.execute("SELECT status FROM refinement_jobs WHERE project=?", (project,)).fetchone()
            if current and current["status"] in ("queued", "running", "ready"):
                return False
            if not self._has_space(db, 512):
                raise InsufficientSpace
            db.execute("INSERT INTO refinement_jobs(project,status,error,created) VALUES (?,'queued',NULL,CURRENT_TIMESTAMP) "
                       "ON CONFLICT(project) DO UPDATE SET status='queued',error=NULL,created=CURRENT_TIMESTAMP", (project,))
            return True

    def claim_refinement(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if (db.execute("SELECT 1 FROM projects WHERE status IN ('queued','running')").fetchone() or
                    db.execute("SELECT 1 FROM lyrics_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM refinement_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM harmony_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM version_jobs WHERE status='running'").fetchone() or
                    db.execute("SELECT 1 FROM piano_jobs WHERE status='running'").fetchone()):
                return None
            row = db.execute("SELECT project FROM refinement_jobs WHERE status='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE refinement_jobs SET status='running' WHERE project=?", (row["project"],))
                return row["project"]
        return None

    def finish_refinement(self, project, status, error=None):
        if status not in ("ready", "failed"):
            raise ValueError("Niepoprawny stan separacji.")
        with self.connection() as db:
            return db.execute("UPDATE refinement_jobs SET status=?,error=? WHERE project=? AND status='running'",
                              (status, error, project)).rowcount == 1

    def find_refinement(self, project):
        with self.connection() as db:
            return db.execute("SELECT * FROM refinement_jobs WHERE project=?", (project,)).fetchone()

    def interrupt_refinement_jobs(self):
        with self.connection() as db:
            db.execute("UPDATE refinement_jobs SET status='failed',error=? WHERE status='running'",
                       ("Dodatkową separację przerwano przez restart serwera.",))

    def mark_deleting(self, project):
        with self.connection() as db:
            return db.execute("""
                UPDATE projects SET status='deleting'
                WHERE id=? AND status IN ('uploaded','queued','ready','failed')
                  AND NOT EXISTS (SELECT 1 FROM lyrics_jobs WHERE project=? AND status IN ('queued','running'))
                  AND NOT EXISTS (SELECT 1 FROM refinement_jobs WHERE project=? AND status IN ('queued','running'))
                  AND NOT EXISTS (SELECT 1 FROM version_jobs WHERE project=projects.id AND status IN ('queued','running'))
                  AND NOT EXISTS (SELECT 1 FROM piano_jobs WHERE project=projects.id AND status IN ('queued','running'))
                  AND NOT EXISTS (SELECT 1 FROM harmony_jobs WHERE project=? AND status IN ('queued','running'))
            """, (project, project, project, project)).rowcount

    def forget(self, project):
        with self.connection() as db:
            db.execute("DELETE FROM harmony WHERE project=?", (project,))
            db.execute("DELETE FROM harmony_jobs WHERE project=?", (project,))
            db.execute("DELETE FROM mix_presets WHERE project=?", (project,))
            db.execute("DELETE FROM version_jobs WHERE project=?", (project,))
            db.execute("DELETE FROM piano_jobs WHERE project=?", (project,))
            db.execute("DELETE FROM piano_revisions WHERE project=?", (project,))
            db.execute("DELETE FROM piano_scores WHERE project=?", (project,))
            db.execute("DELETE FROM song_tabs WHERE project=?", (project,))
            db.execute("DELETE FROM riffs WHERE fragment IN (SELECT id FROM fragments WHERE project=?)", (project,))
            db.execute("DELETE FROM fragments WHERE project=?", (project,))
            db.execute("DELETE FROM lyrics_jobs WHERE project=?", (project,))
            db.execute("DELETE FROM refinement_jobs WHERE project=?", (project,))
            db.execute("DELETE FROM projects WHERE id=?", (project,))
