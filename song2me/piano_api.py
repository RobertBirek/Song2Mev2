"""Authenticated piano job, source and score history endpoints."""
import json
import sqlite3
import uuid
import wave
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .piano_queue import source
from . import versions
from .store import MAX_SECONDS

Variant = Literal["faithful", "medium", "easy"]


class Range(BaseModel):
    start: float = Field(ge=0, lt=MAX_SECONDS)
    end: float = Field(gt=0, le=MAX_SECONDS)


class Analysis(Range):
    version: str = Field(default=versions.STANDARD, pattern=r"^[sd]{3}[sdbc]{2}$")


class KeyPress(BaseModel):
    time: float = Field(ge=0, le=MAX_SECONDS)
    duration: float = Field(gt=0, le=MAX_SECONDS)
    pitch: int = Field(ge=21, le=108)
    velocity: int = Field(ge=1, le=127)
    confidence: float = Field(ge=0, le=1)


class Pedal(BaseModel):
    time: float = Field(ge=0, lt=MAX_SECONDS)
    end: float = Field(gt=0, le=MAX_SECONDS)


class Detections(BaseModel):
    notes: list[KeyPress] = Field(min_length=1, max_length=20000)
    pedals: list[Pedal] = Field(default_factory=list, max_length=5000)


class Note(KeyPress):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    hand: Literal[1, 2]
    voice: int = Field(ge=1, le=88)
    originalTime: float = Field(ge=0, le=MAX_SECONDS)
    originalDuration: float = Field(gt=0, le=MAX_SECONDS)


class Change(BaseModel):
    at: float = Field(gt=0, le=MAX_SECONDS)
    bpm: float = Field(ge=30, le=300)


class Flag(BaseModel):
    time: float = Field(ge=0, le=MAX_SECONDS)
    pitch: int = Field(ge=21, le=108)
    reason: Literal["span", "removed", "held", "weak", "rhythm", "noise"]


class Score(Range):
    notes: list[Note] = Field(min_length=1, max_length=20000)
    pedals: list[Pedal] = Field(default_factory=list, max_length=5000)
    flags: list[Flag] = Field(default_factory=list, max_length=80000)
    changes: list[Change] = Field(max_length=64)
    bpm: float = Field(ge=30, le=300)
    beats: Literal[2, 3, 4]
    division: Literal[2, 3, 4]
    anchor: float = Field(ge=0, le=MAX_SECONDS)
    key: str = Field(pattern=r"^([A-G][#b]?m?)?$")
    uncertain: bool
    chords: bool = False
    written: bool = False


class Bundle(BaseModel):
    version: str = Field(default=versions.STANDARD, pattern=r"^[sd]{3}[sdbc]{2}$")
    analysis: str | None = None
    detected: Detections | None = None
    medium: Score
    faithful: Score
    easy: Score


class Edit(BaseModel):
    revision: int = Field(ge=1)
    score: Score


def validate(score, start, end):
    if (score.start != start or score.end != end or score.anchor > MAX_SECONDS or
            len({n.id for n in score.notes}) != len(score.notes) or
            any(b.at <= a.at for a, b in zip(score.changes, score.changes[1:]))):
        raise HTTPException(422, "Sprawdź zakres nut i tempo.")
    validate_events(score, start, end)


def validate_events(events, start, end):
    if (any(n.time < start-.00001 or n.time+n.duration > end+.00001 for n in events.notes)
            or any(not start <= p.time < p.end <= end for p in events.pedals)):
        raise HTTPException(422, "Nuty lub pedał poza zakresem nagrania.")


def install(app, store, ready, duration):
    path = "/api/projects/{project}/piano"
    conflict = "Zapis zmienił się na innym urządzeniu. Wczytaj bieżącą wersję przed zapisem."

    def check_range(project, bounds, version=versions.STANDARD):
        row = ready(project)
        try:
            if bounds.start >= bounds.end or bounds.end > duration(row) + .001:
                raise HTTPException(422, "Niepoprawny zakres pianina.")
        except (OSError, EOFError, wave.Error, ZeroDivisionError):
            raise HTTPException(409, "Nie można odczytać długości utworu.")
        if version != versions.STANDARD and (row["stem_count"] != 4 or not versions.available(store.root / project, version)):
            raise HTTPException(409, "Brak wybranej wersji ścieżki.")
        if not source(store.root / project, row["stem_count"], version).is_file():
            raise HTTPException(409, "Najpierw wydziel ścieżkę pianina.")

    @app.post(path + "/analyses", status_code=202)
    def enqueue(project: str, bounds: Analysis):
        check_range(project, bounds, bounds.version)
        key = uuid.uuid4().hex
        with store.connection() as db:
            if not db.execute("""INSERT OR IGNORE INTO piano_jobs(id,project,status,start,end,engine,version)
                    SELECT ?,id,'queued',?,?,'crnn',? FROM projects WHERE id=? AND status='ready'""",
                    (key, bounds.start, bounds.end, bounds.version, project)).rowcount:
                raise HTTPException(409, "Projekt jest niedostępny lub trwa analiza pianina.")
        return {"id": key}

    @app.get(path + "/analyses")
    def jobs(project: str):
        ready(project)
        with store.connection() as db:
            return [dict(row) for row in db.execute("""SELECT id,status,start,end,engine,error,progress,version,
                cancel,created,EXISTS(SELECT 1 FROM piano_revisions WHERE analysis=j.id) AS saved
                FROM piano_jobs j WHERE project=? ORDER BY rowid DESC""", (project,))]

    @app.get(path + "/analyses/{key}")
    def raw(project: str, key: str):
        ready(project)
        with store.connection() as db:
            row = db.execute("SELECT result FROM piano_jobs WHERE project=? AND id=? AND status='ready'",
                             (project, key)).fetchone()
            if not row:
                raise HTTPException(404, "Brak wyniku analizy.")
            return json.loads(row[0])

    @app.delete(path + "/analyses/{key}", status_code=204)
    def cancel(project: str, key: str):
        with store.connection() as db:
            if not db.execute("""UPDATE piano_jobs SET cancel=1,
                  status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END
                  WHERE project=? AND id=? AND status IN ('queued','running')""", (project, key)).rowcount:
                raise HTTPException(409, "Analiza już zakończona.")

    @app.post(path + "/scores", status_code=201)
    def create(project: str, body: Bundle):
        start, end = body.medium.start, body.medium.end
        check_range(project, body.medium, body.version)
        for score in [body.medium, body.faithful, body.easy]:
            validate(score, start, end)
        key = body.analysis or uuid.uuid4().hex
        if bool(body.analysis) == bool(body.detected):
            raise HTTPException(422, "Wybierz jedno źródło analizy.")
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if body.detected:
                validate_events(body.detected, start, end)
                if not db.execute("""INSERT INTO piano_jobs(id,project,status,start,end,engine,result,progress,version)
                    SELECT ?,id,'ready',?,?,'basic',?,100,? FROM projects WHERE id=? AND status='ready'""",
                    (key, start, end, body.detected.model_dump_json(), body.version, project)).rowcount:
                    raise HTTPException(404, "Brak projektu.")
            elif not db.execute("""SELECT 1 FROM piano_jobs j JOIN projects p ON p.id=j.project
                WHERE j.id=? AND j.project=? AND j.status='ready' AND p.status='ready'
                AND j.start=? AND j.end=? AND j.version=?""", (key, project, start, end, body.version)).fetchone():
                raise HTTPException(409, "Brak pasującej analizy.")
            try:
                db.executemany("""INSERT INTO piano_revisions(project,analysis,variant,revision,score)
                    VALUES (?,?,?,1,?)""", [(project, key, v, getattr(body, v).model_dump_json())
                                            for v in ("medium", "faithful", "easy")])
            except sqlite3.IntegrityError:
                raise HTTPException(409, conflict)
        return {"id": key, "revision": 1}

    @app.get(path + "/scores")
    def scores(project: str):
        ready(project)
        with store.connection() as db:
            return [dict(row) for row in db.execute("""SELECT analysis,variant,revision,created
                FROM piano_revisions WHERE project=? ORDER BY rowid DESC""", (project,))]

    @app.get(path + "/scores/{key}/{variant}")
    def get_score(project: str, key: str, variant: Variant, revision: int | None = None):
        ready(project)
        with store.connection() as db:
            row = db.execute("""SELECT revision,score FROM piano_revisions
                WHERE project=? AND analysis=? AND variant=? AND (? IS NULL OR revision=?)
                ORDER BY revision DESC LIMIT 1""", (project, key, variant, revision, revision)).fetchone()
            if not row:
                raise HTTPException(404, "Nie znaleziono partytury.")
            return {"revision": row[0], "score": json.loads(row[1])}

    @app.put(path + "/scores/{key}/{variant}")
    def edit(project: str, key: str, variant: Variant, body: Edit):
        ready(project)
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT start,end FROM piano_jobs WHERE project=? AND id=? AND
                (SELECT MAX(revision) FROM piano_revisions WHERE analysis=? AND variant=?)=?""",
                (project, key, key, variant, body.revision)).fetchone()
            if not row:
                raise HTTPException(409, conflict)
            validate(body.score, *row)
            db.execute("""INSERT INTO piano_revisions(project,analysis,variant,revision,score)
                VALUES (?,?,?,?,?)""", (project, key, variant, body.revision+1, body.score.model_dump_json()))
        return {"revision": body.revision+1}
