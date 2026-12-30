"""Version codes are immutable choices in vocals, bass, drums, guitar, piano order."""
import re

STEMS = ('vocals', 'bass', 'drums', 'guitar', 'piano')
STANDARD = "sssss"
DIRECT = "ddddd"
BANQUET = "sssbb"
CUSTOM = "ssscc"
SOURCES = {'d': DIRECT, 'b': BANQUET, 'c': CUSTOM}


def valid(code):
    return isinstance(code, str) and re.fullmatch('[sd]{3}[sdbc]{2}', code) is not None


def inputs(folder, code, *, candidates=False):
    if not valid(code):
        raise ValueError("Invalid version")
    paths = {}
    for stem, choice in zip(STEMS, code):
        base = folder / 'refined' if stem in ('guitar', 'piano') else folder
        if choice != 's':
            base = folder / 'versions' / (SOURCES[choice] if candidates else code)
        paths[stem] = base / (stem + '.wav')
    return paths


def paths(folder, code):
    return {**inputs(folder, code), "other": (folder / "refined" if code == STANDARD
                                           else folder / "versions" / code) / "other.wav"}


def available(folder, code):
    if not valid(code):
        return False
    return all(not p.is_symlink() and not p.parent.is_symlink() and p.is_file()
               for p in paths(folder, code).values()) and not (folder / "versions").is_symlink()


def engines(root):
    # The worker is the only service with access to the private model cache.
    try:
        extra = (root / "instrument-engines").read_text().split()
    except OSError:
        extra = []
    return [DIRECT] + [e for e in (BANQUET, CUSTOM) if e in extra]


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS version_jobs (
        project TEXT PRIMARY KEY, selected TEXT NOT NULL DEFAULT 'sssss',
        code TEXT NOT NULL, status TEXT NOT NULL, error TEXT, apply INTEGER NOT NULL,
        cancel INTEGER NOT NULL DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP
    )""")


def enqueue(store, project, code, apply, previous):
    from .store import InsufficientSpace
    if not valid(code) or (not apply and code not in SOURCES.values()):
        return False
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT v.status, v.selected FROM projects p
            JOIN refinement_jobs r ON r.project=p.id LEFT JOIN version_jobs v ON v.project=p.id
            WHERE p.id=? AND p.status='ready' AND p.stem_count=4 AND r.status='ready'""", (project,)).fetchone()
        if not row or row["status"] in ("queued", "running") or (row["selected"] or STANDARD) != previous:
            return False
        folder = store.root / project
        if folder.is_symlink() or not available(folder, STANDARD):
            return False
        if apply:
            if any(not available(folder, SOURCES[s]) for s in set(code) - {'s'}):
                return False
        elif code not in engines(store.root) or not (folder / "original").is_file():
            return False
        done = available(folder, code)
        if not done and not store._has_space(db, 1024):
            raise InsufficientSpace
        db.execute("""INSERT INTO version_jobs(project,selected,code,status,apply) VALUES (?,?,?,?,?)
            ON CONFLICT(project) DO UPDATE SET code=excluded.code, selected=excluded.selected,
            status=excluded.status,apply=excluded.apply,error=NULL,cancel=0,created=CURRENT_TIMESTAMP""",
                   (project, code if done and apply else previous, code, "ready" if done else "queued", apply))
    return True


def claim(store):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        for table in ("projects", "refinement_jobs", "lyrics_jobs", "harmony_jobs", "piano_jobs"):
            if db.execute(f"SELECT 1 FROM {table} WHERE status IN ('queued','running')").fetchone():
                return None
        row = db.execute("""SELECT project,code FROM version_jobs WHERE status='queued'
            AND NOT EXISTS (SELECT 1 FROM version_jobs WHERE status='running')
            ORDER BY created,rowid LIMIT 1""").fetchone()
        if row:
            db.execute("UPDATE version_jobs SET status='running' WHERE project=?", (row["project"],))
            return row


def cancel(store, project):
    with store.connection() as db:
        return bool(db.execute("""UPDATE version_jobs SET cancel=1,
            status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END
            WHERE project=? AND status IN ('running','queued')""", (project,)).rowcount)
