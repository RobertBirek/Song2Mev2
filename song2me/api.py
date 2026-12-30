import json
import os
import secrets
import shutil
import subprocess
import time
import wave
from contextlib import asynccontextmanager
from math import ceil, floor
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from . import piano_api, version_api, versions
from .auth import install_auth
from .audition import read_audition
from .audio_validation import REFINED, STEM_SETS
from .stem_export import open_archive
from .store import MAX_SECONDS, STEMS, STEMS_2, STEMS_6, STEMS_16, UPLOAD_BYTES, InsufficientSpace, Store


class TrackMix(BaseModel):
    gain: Annotated[float, Field(ge=0, le=1)]
    pan: Annotated[float, Field(ge=-1, le=1)] = 0
    eq: Annotated[list[Annotated[float, Field(ge=-12, le=12, strict=True)]],
                  Field(min_length=5, max_length=5)] = Field(default_factory=lambda: [0.0] * 5)
    mute: bool
    solo: bool


Tempo = Annotated[float, Field(strict=True, ge=30, le=300)]


class TempoChange(BaseModel):
    at: Annotated[float, Field(strict=True, gt=0, lt=MAX_SECONDS)]
    bpm: Tempo


class Rhythm(BaseModel):
    bpm: Tempo
    beats: Literal[2, 3, 4]
    anchor: Annotated[float, Field(strict=True, ge=0, le=MAX_SECONDS)]
    grid: bool = Field(strict=True)
    snap: bool = Field(strict=True)
    click: bool = Field(strict=True)
    changes: list[TempoChange] = Field(default_factory=list, max_length=64)

    @field_validator("changes")
    @classmethod
    def ordered(cls, changes):
        if any(b.at - a.at < .1 - 1e-8 for a, b in zip(changes, changes[1:])):
            raise ValueError("Zachowaj kolejność zmian tempa i co najmniej 0,1 s odstępu.")
        return changes


class Mix(BaseModel):
    rhythm: Rhythm | None = None
    tracks: dict[str, TrackMix]
    master: Annotated[float, Field(ge=0, le=1)] = 1
    limiter: bool = Field(default=False, strict=True)
    start: Annotated[float, Field(ge=0, le=MAX_SECONDS)]
    end: Annotated[float, Field(ge=0, le=MAX_SECONDS)]


class MixPreset(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    mix: Mix


class Fragment(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    start: Annotated[float, Field(ge=0, le=MAX_SECONDS)]
    end: Annotated[float, Field(ge=0, le=MAX_SECONDS)]


class SongMetadata(BaseModel):
    title: Annotated[str, Field(max_length=255)] = ""
    artist: Annotated[str, Field(max_length=255)] = ""
    album: Annotated[str, Field(max_length=255)] = ""
    release_date: Annotated[str, Field(max_length=64)] = ""
    cover_url: Annotated[str, Field(max_length=2048)] = ""
    genres: Annotated[str, Field(max_length=255)] = ""
    label: Annotated[str, Field(max_length=255)] = ""
    isrc: Annotated[str, Field(max_length=64)] = ""
    spotify_id: Annotated[str, Field(max_length=64)] = ""
    acr_id: Annotated[str, Field(max_length=128)] = ""


class SpotifyLink(BaseModel):
    url: Annotated[str, Field(max_length=2048)]


class YouTubeLink(BaseModel):
    url: Annotated[str, Field(max_length=2048)]
    skip_fields: Annotated[list[Literal["title", "artist", "album", "release_date"]], Field(max_length=4)] = []


class LyricWord(BaseModel):
    text: Annotated[str, Field(min_length=1, max_length=200)]
    start: float
    end: float
    line: Annotated[int, Field(ge=0)]


class Lyrics(BaseModel):
    words: Annotated[list[LyricWord], Field(max_length=5000)]


PitchName = r"(?:C#?|D|Eb|E|F#?|G|Ab|A|Bb|B)"
KeyName = Annotated[str, Field(pattern=rf"^(?:{PitchName}m?)?$")]
ChordName = Annotated[str, Field(pattern=rf"^(?:{PitchName}(?:m|7|maj7|m7)?)?$")]


class ChordChange(BaseModel):
    time: Annotated[float, Field(ge=0, le=MAX_SECONDS)]
    chord: ChordName


class Harmony(BaseModel):
    key: KeyName
    uncertain: bool
    changes: Annotated[list[ChordChange], Field(max_length=1200)]


RiffInstrument = Literal["guitar", "bass"]
RIFF_TUNING = {"guitar": (64, 59, 55, 50, 45, 40), "bass": (43, 38, 33, 28)}


class RiffNote(BaseModel):
    time: Annotated[float, Field(ge=0, le=MAX_SECONDS)]
    duration: Annotated[float, Field(gt=0, le=30)]
    pitch: Annotated[int, Field(ge=0, le=127)]
    string: Annotated[int, Field(ge=1, le=6)] | None
    fret: Annotated[int, Field(ge=0, le=24)] | None


class PianoNote(BaseModel):
    time: float = Field(ge=0, le=MAX_SECONDS)
    duration: float = Field(gt=0, le=MAX_SECONDS)
    pitch: int = Field(ge=21, le=108)
    hand: Literal[1, 2]


class PianoTempo(BaseModel):
    at: float = Field(ge=0, le=MAX_SECONDS)
    bpm: float = Field(ge=30, le=300)


class PianoScore(BaseModel):
    notes: list[PianoNote] = Field(min_length=1, max_length=20000)
    bpm: float = Field(ge=30, le=300)
    beats: Literal[2, 3, 4]
    division: Literal[2, 4]
    anchor: float = Field(ge=0, le=MAX_SECONDS)
    changes: list[PianoTempo] = Field(max_length=64)
    start: float = Field(ge=0, le=MAX_SECONDS)
    end: float = Field(gt=0, le=MAX_SECONDS)


class SongTab(BaseModel):
    notes: Annotated[list[RiffNote], Field(max_length=20000)]


class RiffCorrection(BaseModel):
    start: int
    length: Annotated[int, Field(gt=0)]


class RiffRhythm(BaseModel):
    bpm: Annotated[float, Field(ge=30, le=300)]
    beats: Literal[2, 3, 4]
    division: Literal[2, 4]
    firstBar: Annotated[float, Field(ge=0, le=MAX_SECONDS)]
    corrections: Annotated[list[RiffCorrection | None], Field(max_length=600)]


class Riff(BaseModel):
    notes: Annotated[list[RiffNote], Field(max_length=600)]
    rhythm: RiffRhythm | None = None


class SetlistContent(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    project_ids: Annotated[list[Annotated[str, Field(min_length=1, max_length=128)]], Field(max_length=256)]


class NewSetlist(SetlistContent):
    legacy: bool = False


class UpdateSetlist(SetlistContent):
    revision: Annotated[int, Field(ge=1)]


def create_app(root: Path, password: str, static: Path | None = None, *, probe: str | None = None):
    store = Store(root)
    extended_harmony = os.environ.get("SONG2ME_EXTENDED_HARMONY") == "1"
    youtube_import_lock = Lock()
    if not password:
        raise ValueError("Brak hasła Song2Me")

    @asynccontextmanager
    async def lifespan(_app):
        for project in store.list():
            if project["status"] in {"uploading", "deleting"}:
                remove(project["id"])
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(InsufficientSpace)
    async def insufficient_space(_request, _error):
        return JSONResponse(status_code=507, content={"detail": "Brak miejsca na separację. Zwolnij miejsce i ponów próbę."})

    def remove(project):
        folder = root / project
        if folder.exists():
            shutil.rmtree(folder)
        store.forget(project)

    install_auth(app, root, password, static, probe)

    @app.get("/api/health")
    def health():
        with store.connection() as db:
            db.execute("SELECT id FROM projects LIMIT 1").fetchone()
        return {"version": os.getenv("SONG2ME_VERSION", "dev")}

    @app.get("/api/projects")
    def projects():
        # A single snapshot for the library and its jobs, even while a worker
        # is publishing a refinement. Progress files change independently.
        with store.connection() as db:
            rows = db.execute("""
                SELECT p.*, r.status AS refinement_status, r.error AS refinement_error,
                    v.selected AS version_selected, v.code AS version_code, v.status AS version_status,
                    v.error AS version_error, v.cancel AS version_cancel
                FROM projects AS p LEFT JOIN refinement_jobs AS r ON r.project = p.id
                LEFT JOIN version_jobs AS v ON v.project = p.id
                WHERE p.status NOT IN ('uploading', 'deleting')
                ORDER BY p.created DESC, p.rowid DESC
            """).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            project = item["id"]
            for key in ("mix", "metadata", "lyrics"):
                item[key] = json.loads(item[key]) if item[key] else None
            item["refinement"] = refinement_status_value(
                project, item.pop("refinement_status"), item.pop("refinement_error"))
            version_api.describe(root, item, read_demucs_progress)
            item["separation_progress"] = (read_demucs_progress(project, "separation")
                                           if item["status"] == "running" else None)
            item["audition"] = (read_audition(root / project)
                                if item["status"] == "uploaded" and item["model"] == "audition" else None)
            item["has_cover"] = (root / project / "cover.jpg").is_file()
            item["progress"] = read_progress(row)
            result.append(item)
        return result

    def setlist_content(body):
        name = body.name.strip()
        if not name or len(set(body.project_ids)) != len(body.project_ids):
            raise HTTPException(422, "Podaj nazwę setlisty i dodaj każdy utwór tylko raz.")
        return name, body.project_ids

    @app.get("/api/setlists")
    def list_setlists():
        return store.list_setlists()

    @app.post("/api/setlists", status_code=201)
    def add_setlist(body: NewSetlist):
        return store.add_setlist(*setlist_content(body), legacy=body.legacy)

    @app.put("/api/setlists/{setlist_id}")
    def update_setlist(setlist_id: str, body: UpdateSetlist):
        updated = store.update_setlist(setlist_id, *setlist_content(body), body.revision)
        if updated is None:
            raise HTTPException(409, "Setlista zmieniła się w innej karcie. Sprawdź aktualną kolejność i ponów zmianę.")
        return updated

    def refinement_status_value(project, status, error):
        if status is None:
            return {"status": "none", "error": None}
        return {"status": status, "error": error,
                "progress": read_demucs_progress(project, "refinement") if status == "running" else None}

    def read_demucs_progress(project, task):
        try:
            progress = json.loads((root / project / f"{task}-progress.json").read_text())
            progress["elapsed_seconds"] = max(0, int(time.time() - progress.pop("started_at")))
            return progress
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def read_progress(row):
        if row["stem_count"] != 16 or row["status"] != "running":
            return None
        try:
            value = (root / row["id"] / "progress").read_text()
            return int(value) if value in ("1", "2", "3") else None
        except OSError:
            return None

    @app.post("/api/projects", status_code=202)
    async def upload(request: Request, x_filename: Annotated[str, Header()]):
        from urllib.parse import unquote

        name = Path(unquote(x_filename)).name
        if len(name) > 255 or Path(name).suffix.lower() not in {".mp3", ".wav", ".flac", ".m4a"}:
            raise HTTPException(415, "Wybierz plik MP3, WAV, FLAC lub M4A.")
        declared = request.headers.get("content-length")
        if declared and (not declared.isdecimal() or int(declared) > UPLOAD_BYTES):
            raise HTTPException(413, "Plik przekracza limit 100 MiB.")
        project = await run_in_threadpool(store.reserve, name)
        if project is None:
            raise HTTPException(507, "Brak miejsca w bibliotece. Usuń niepotrzebny projekt.")
        folder = root / project
        size = 0
        accepted = False
        try:
            folder.mkdir(mode=0o700)
            with (folder / "original").open("xb") as target:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > UPLOAD_BYTES:
                        raise HTTPException(413, "Plik przekracza limit 100 MiB.")
                    await run_in_threadpool(target.write, chunk)
            if not size:
                raise HTTPException(400, "Plik jest pusty.")
            from .metadata import probe_upload, read_cover, read_tags
            try:
                duration, probe = await run_in_threadpool(probe_upload, folder / "original")
            except (ValueError, subprocess.CalledProcessError) as error:
                raise HTTPException(422, "Nie udało się odczytać ścieżki audio.") from error
            except (OSError, subprocess.TimeoutExpired) as error:
                raise HTTPException(503, "Nie udało się sprawdzić nagrania. Spróbuj ponownie.") from error
            if duration > MAX_SECONDS + 0.1:  # Padding enkodera; worker sprawdza też liczbę próbek.
                raise HTTPException(422, "Nagranie przekracza limit 10 minut.")
            metadata = None
            try:
                tags = read_tags(folder / "original", probe=probe)
                metadata = SongMetadata(**tags).model_dump_json()
                cover = await run_in_threadpool(read_cover, folder / "original", probe=probe)
                if cover:
                    (folder / "cover.jpg").write_bytes(cover)
            except Exception:
                pass  # Metadata is optional; the uploaded original must remain usable.
            accepted = await run_in_threadpool(store.finish_import, project, name, metadata)
            if not accepted:
                raise HTTPException(409, "Nie udało się zapisać projektu.")
            return {"id": project}
        finally:
            if not accepted:
                remove(project)

    @app.post("/api/projects/import-youtube", status_code=201)
    def import_youtube(link: YouTubeLink):
        from .youtube import YouTubeImportError, download_mp3, song_metadata, video_id

        try:
            identifier = video_id(link.url)
        except ValueError:
            raise HTTPException(422, "Wklej adres HTTPS pojedynczego filmu z YouTube.")
        if not youtube_import_lock.acquire(blocking=False):
            raise HTTPException(409, "Trwa import innego filmu. Poczekaj na jego zakończenie.")
        project = None
        accepted = False
        try:
            project = store.reserve("Import z YouTube.mp3")
            if project is None:
                raise HTTPException(507, "Brak miejsca w bibliotece. Usuń niepotrzebny projekt.")
            folder = root / project
            folder.mkdir(mode=0o700)
            info = SongMetadata(**song_metadata(download_mp3(identifier, folder / "original")))
            title = "".join("_" if c in '/\\<>:"|?*' or ord(c) < 32 else c for c in info.title).strip(" .")
            title = title.encode()[:240].decode(errors="ignore").rstrip(" .")
            name = f"{title or 'Import z YouTube'}.mp3"
            accepted = store.finish_import(project, name, info.model_dump_json())
            if not accepted:
                raise HTTPException(409, "Nie udało się zapisać projektu.")
            return {"id": project}
        except YouTubeImportError as error:
            raise HTTPException(error.status, str(error)) from error
        except OSError as error:
            raise HTTPException(502, "Nie udało się zapisać pliku MP3.") from error
        finally:
            try:
                if project and not accepted:
                    remove(project)
            finally:
                youtube_import_lock.release()

    class Separation(BaseModel):
        stem_count: Literal[4] = 4
        model: Literal["demucs", "demucs_6s", "audition"] = "demucs"

    @app.post("/api/projects/{project}/separate", status_code=202)
    def enqueue(project: str, choice: Separation):
        if not store.enqueue(project, choice.stem_count, choice.model):
            raise HTTPException(409, "Nie można teraz rozpocząć separacji.")
        return {"id": project}

    @app.post("/api/projects/{project}/refinement", status_code=202)
    def enqueue_refinement(project: str):
        row = store.find(project)
        if not row or row["status"] != "ready":
            raise HTTPException(404, "Brak gotowego projektu.")
        if row["stem_count"] != 4 or not (root / project / "other.wav").is_file():
            raise HTTPException(409, "Brak ścieżki Pozostałe z separacji 4s.")
        if not store.enqueue_refinement(project):
            raise HTTPException(409, "Dodatkowa separacja jest już zlecona lub zakończona.")
        return {"id": project}

    @app.get("/api/projects/{project}/refinement")
    def refinement_status(project: str):
        row = store.find(project)
        if not row or row["status"] != "ready":
            raise HTTPException(404, "Brak gotowego projektu.")
        job = store.find_refinement(project)
        return refinement_status_value(project, job["status"] if job else None, job["error"] if job else None)

    @app.get("/api/projects/{project}/audition/{variant}")
    def audition_audio(project: str, variant: Literal["a", "b"]):
        row = store.find(project)
        if (not row or row["status"] != "uploaded" or row["model"] != "audition"
                or not read_audition(root / project)):
            raise HTTPException(404, "Próbki wokalu nie są dostępne.")
        return FileResponse(root / project / f"audition-{variant}.wav", media_type="audio/wav")

    @app.get("/api/projects/{project}/original")
    def original_audio(project: str):
        row = store.find(project)
        if not row or row["status"] in {"uploading", "deleting"}:
            raise HTTPException(404, "Utwór nie jest dostępny.")
        path = root / project / "original"
        if not path.is_file():
            raise HTTPException(404, "Utwór nie jest dostępny.")
        extension = Path(row["name"]).suffix.lower()
        media = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".flac": "audio/flac", ".m4a": "audio/mp4"}
        return FileResponse(path, media_type=media.get(extension, "application/octet-stream"))

    @app.put("/api/projects/{project}/metadata", status_code=204)
    def save_metadata(project: str, metadata: SongMetadata):
        if not store.save_metadata(project, metadata.model_dump_json()):
            raise HTTPException(404, "Brak projektu.")

    @app.post("/api/projects/{project}/metadata-from-youtube")
    def metadata_from_youtube(project: str, link: YouTubeLink):
        from .youtube import metadata_from_video, video_id

        row = store.find(project)
        if not row or row["status"] in {"uploading", "deleting"} or not (root / project / "original").is_file():
            raise HTTPException(404, "Utwór nie jest dostępny.")
        try:
            identifier = video_id(link.url)
        except ValueError:
            raise HTTPException(422, "Wklej adres HTTPS pojedynczego filmu z YouTube.")
        try:
            found = metadata_from_video(identifier)
        except (OSError, ValueError):
            raise HTTPException(502, "Nie udało się odczytać tytułu z YouTube. Sprawdź link lub spróbuj później.")
        added = store.fill_metadata(project, {field: value for field, value in found.items() if field not in link.skip_fields})
        if added is None:
            raise HTTPException(404, "Utwór nie jest dostępny.")
        return added

    def ready_project(project):
        row = store.find(project)
        if not row or row["status"] != "ready":
            raise HTTPException(404, "Brak gotowego projektu.")
        return row

    def project_duration(row):
        stem = "a_vocals.wav" if row["stem_count"] == 16 else "vocals.wav"
        with wave.open(str(root / row["id"] / stem), "rb") as audio:
            return audio.getnframes() / audio.getframerate()

    @app.get("/api/projects/{project}/fragments")
    def list_fragments(project: str):
        ready_project(project)
        return store.list_fragments(project)

    @app.post("/api/projects/{project}/fragments", status_code=201)
    def add_fragment(project: str, fragment: Fragment):
        row = ready_project(project)
        name = fragment.name.strip()
        try:
            duration = project_duration(row)
        except (OSError, EOFError, wave.Error, ZeroDivisionError):
            raise HTTPException(409, "Nie można odczytać długości utworu.")
        if not name or fragment.end - fragment.start < 0.05 or fragment.end > duration:
            raise HTTPException(422, "Podaj nazwę i wybierz prawidłowy fragment A–B.")
        saved = store.add_fragment(project, name, fragment.start, fragment.end)
        if saved is None:
            raise HTTPException(404, "Brak gotowego projektu.")
        return saved

    @app.delete("/api/projects/{project}/fragments/{fragment}", status_code=204)
    def delete_fragment(project: str, fragment: str):
        if not store.delete_fragment(project, fragment):
            raise HTTPException(404, "Brak zapisanego fragmentu.")

    @app.get("/api/projects/{project}/harmony")
    def get_harmony(project: str):
        ready_project(project)
        return store.find_harmony(project)

    @app.get("/api/projects/{project}/harmony/analysis")
    def harmony_analysis_status(project: str):
        ready_project(project)
        row = store.find_harmony_job(project)
        return {
            "available": extended_harmony,
            "status": row["status"] if row else "none",
            "error": row["error"] if row else None,
            "result": json.loads(row["result"]) if row and row["result"] else None,
        }

    @app.post("/api/projects/{project}/harmony/analysis", status_code=202)
    def enqueue_harmony_analysis(project: str):
        ready_project(project)
        if not extended_harmony:
            raise HTTPException(503, "Rozszerzona analiza akordów jest wyłączona.")
        if not store.enqueue_harmony(project):
            raise HTTPException(409, "Analiza tego utworu już czeka w kolejce lub trwa.")
        return {"id": project}

    @app.get("/api/projects/{project}/fragments/{fragment}/riffs/{instrument}")
    def get_riff(project: str, fragment: str, instrument: RiffInstrument):
        ready_project(project)
        row = store.find_riff(project, fragment, instrument)
        if row is None:
            raise HTTPException(404, "Brak zapisanego fragmentu.")
        return json.loads(row["result"]) if row["result"] else None

    @app.put("/api/projects/{project}/fragments/{fragment}/riffs/{instrument}", status_code=204)
    def save_riff(project: str, fragment: str, instrument: RiffInstrument, riff: Riff):
        ready_project(project)
        bounds = store.find_fragment(project, fragment)
        if bounds is None:
            raise HTTPException(404, "Brak zapisanego fragmentu.")
        if bounds["end"] - bounds["start"] > 30.000001:
            raise HTTPException(422, "Wybierz fragment o długości do 30 sekund.")
        validate_notes(riff.notes, instrument, bounds["start"], bounds["end"])
        rhythm = riff.rhythm
        if rhythm is not None:
            if not bounds["start"] <= rhythm.firstBar < bounds["end"] or len(rhythm.corrections) != len(riff.notes):
                raise HTTPException(422, "Siatka rytmiczna musi odpowiadać fragmentowi i zapisanym nutom.")
            step = 60 / rhythm.bpm / rhythm.division
            first = ceil((bounds["start"] - rhythm.firstBar) / step - 1e-8)
            last = floor((bounds["end"] - rhythm.firstBar) / step + 1e-8)
            if first >= last or any(correction is not None and
                                    (correction.start < first or correction.start + correction.length > last)
                                    for correction in rhythm.corrections):
                raise HTTPException(422, "Korekty rytmu muszą mieścić się na siatce fragmentu.")
        omitted = {"rhythm"} if rhythm is None else set()
        if not store.save_riff(project, fragment, instrument, riff.model_dump_json(exclude=omitted)):
            raise HTTPException(404, "Brak gotowego projektu lub zapisanego fragmentu.")

    def validate_notes(notes, instrument, start, end, full=False):
        tuning = RIFF_TUNING[instrument]
        ends, strings = {}, {}
        for note in sorted(notes, key=lambda note: note.time):
            if note.time < start or note.time + note.duration > end + 0.000001:
                raise HTTPException(422, "Nuty muszą mieścić się w wybranym zakresie.")
            if note.time < ends.get(note.pitch, 0) - 0.000001:
                raise HTTPException(422, "Nuty o tej samej wysokości nie mogą się nakładać.")
            ends[note.pitch] = note.time + note.duration
            if (note.string is None) != (note.fret is None) or (
                note.string is not None and (
                    note.string > len(tuning) or tuning[note.string - 1] + note.fret != note.pitch
                )
            ):
                raise HTTPException(422, "Struna i próg muszą odpowiadać wysokości nuty.")
            if full and note.string is not None:
                if note.time < strings.get(note.string, 0) - 0.000001:
                    raise HTTPException(422, "Dwie nuty na jednej strunie nie mogą się nakładać.")
                strings[note.string] = note.time + note.duration

    version_api.install(app, store, ready_project)
    piano_api.install(app, store, ready_project, project_duration)

    @app.get("/api/projects/{project}/piano-score")
    def piano_score(project: str):
        ready_project(project)
        with store.connection() as db:
            row = db.execute("SELECT result FROM piano_scores WHERE project=?", (project,)).fetchone()
        return json.loads(row[0]) if row else None

    @app.put("/api/projects/{project}/piano-score", status_code=204)
    def save_piano(project: str, score: PianoScore):
        try:
            duration = project_duration(ready_project(project))
        except (OSError, EOFError, wave.Error, ZeroDivisionError):
            raise HTTPException(409, "Nie można odczytać długości utworu.")
        if (score.end > duration + .001 or score.anchor > duration or
                any(n.time < score.start or n.time + n.duration > score.end + .00001 for n in score.notes)
                or any(c.at > duration or (i and c.at <= score.changes[i-1].at)
                       for i, c in enumerate(score.changes))):
            raise HTTPException(422, "Sprawdź zakres nut i tempo.")
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM piano_revisions WHERE project=? LIMIT 1", (project,)).fetchone():
                raise HTTPException(409, "Pierwotna partytura jest w archiwum. Zapisz poprawki w Pianinie 2.0.")
            if not db.execute("""
                INSERT OR REPLACE INTO piano_scores(project,result)
                SELECT id, ? FROM projects WHERE id=? AND status='ready'
            """, (score.model_dump_json(), project)).rowcount:
                raise HTTPException(404, "Brak gotowego projektu.")

    @app.get("/api/projects/{project}/tabs/{instrument}")
    def get_tab(project: str, instrument: RiffInstrument):
        ready_project(project)
        saved = store.find_tab(project, instrument)
        return json.loads(saved) if saved else None

    @app.put("/api/projects/{project}/tabs/{instrument}", status_code=204)
    def save_tab(project: str, instrument: RiffInstrument, tab: SongTab):
        row = ready_project(project)
        try:
            duration = project_duration(row)
        except (ValueError, OSError, EOFError, wave.Error, ZeroDivisionError):
            raise HTTPException(409, "Nie można odczytać długości utworu.")
        validate_notes(tab.notes, instrument, 0, duration, full=True)
        if not store.save_tab(project, instrument, tab.model_dump_json()):
            raise HTTPException(404, "Brak gotowego projektu.")

    @app.put("/api/projects/{project}/harmony", status_code=204)
    def save_harmony(project: str, harmony: Harmony):
        row = ready_project(project)
        try:
            duration = project_duration(row)
        except (ValueError, OSError, EOFError, wave.Error, ZeroDivisionError):
            raise HTTPException(409, "Nie można odczytać długości utworu.")
        previous = -1.0
        for change in harmony.changes:
            if not previous < change.time < duration:
                raise HTTPException(422, "Czasy akordów muszą rosnąć i mieścić się w obrębie utworu.")
            previous = change.time
        if not store.save_harmony(project, harmony.model_dump_json()):
            raise HTTPException(404, "Brak gotowego projektu.")

    @app.put("/api/projects/{project}/lyrics", status_code=204)
    def save_lyrics(project: str, lyrics: Lyrics):
        row = ready_project(project)
        try:
            duration = project_duration(row)
            from .lyrics import validate_lyrics
            validate_lyrics([word.model_dump() for word in lyrics.words], duration)
        except (ValueError, OSError, EOFError, wave.Error, ZeroDivisionError):
            raise HTTPException(422, "Niepoprawny tekst lub znaczniki czasu.")
        if not store.save_lyrics(project, lyrics.model_dump_json()):
            raise HTTPException(404, "Brak gotowego projektu.")

    @app.post("/api/projects/{project}/lyrics/transcribe", status_code=202)
    def enqueue_transcription(project: str):
        row = store.find(project)
        if not row or row["status"] != "ready":
            raise HTTPException(404, "Brak gotowego projektu.")
        name = "a_vocals.wav" if row["stem_count"] == 16 else "vocals.wav"
        if not (root / project / name).is_file():
            raise HTTPException(409, "Brak ścieżki wokalu.")
        if not store.enqueue_lyrics(project):
            raise HTTPException(409, "Transkrypcja jest już w kolejce lub trwa.")
        return {"id": project}

    @app.get("/api/projects/{project}/lyrics/transcription")
    def transcription_status(project: str):
        project_row = store.find(project)
        if not project_row or project_row["status"] != "ready":
            raise HTTPException(404, "Brak gotowego projektu.")
        row = store.find_lyrics_job(project)
        if not row:
            return {"status": "none", "error": None, "result": None}
        return {"status": row["status"], "error": row["error"],
                "result": json.loads(row["result"]) if row["result"] else None}

    @app.get("/api/projects/{project}/lyrics.lrc")
    def export_lyrics(project: str):
        row = store.find(project)
        if not row or row["status"] != "ready" or not row["lyrics"]:
            raise HTTPException(404, "Brak zapisanego tekstu.")
        from .lyrics import to_enhanced_lrc
        words = json.loads(row["lyrics"])["words"]
        return PlainTextResponse(to_enhanced_lrc(words), headers={
            "Content-Disposition": 'attachment; filename="song2me-karaoke.lrc"'
        })

    @app.get("/api/projects/{project}/cover")
    def cover_audio(project: str):
        row = store.find(project)
        path = root / project / "cover.jpg"
        if not row or row["status"] in {"uploading", "deleting"} or not path.is_file():
            raise HTTPException(404, "Brak okładki.")
        return FileResponse(path, media_type="image/jpeg")

    @app.post("/api/projects/{project}/metadata-from-spotify")
    def metadata_from_spotify(project: str, link: SpotifyLink):
        row = store.find(project)
        if not row or row["status"] in {"uploading", "deleting"}:
            raise HTTPException(404, "Brak projektu.")
        token_path = os.environ.get("SONG2ME_ACR_METADATA_TOKEN")
        if not token_path or not Path(token_path).is_file():
            raise HTTPException(503, "ACRCloud Metadata API nie jest skonfigurowane.")
        try:
            from .metadata import lookup_spotify_link
            result = lookup_spotify_link(link.url, Path(token_path).read_text().strip())
        except ValueError:
            raise HTTPException(422, "Podaj prawidłowy link do utworu Spotify.")
        except Exception:
            raise HTTPException(502, "Nie udało się pobrać informacji z ACRCloud.")
        if not result:
            raise HTTPException(404, "Nie znaleziono danych dla tego utworu.")
        return SongMetadata(**result)

    @app.post("/api/projects/{project}/recognize")
    def recognize_project(project: str):
        row = store.find(project)
        if not row or row["status"] in {"uploading", "deleting"}:
            raise HTTPException(404, "Brak projektu.")
        config = os.environ.get("SONG2ME_ACR_CONFIG")
        if not config or not Path(config).is_file():
            raise HTTPException(503, "Rozpoznawanie ACRCloud nie jest skonfigurowane.")
        try:
            from .metadata import recognize_candidates
            credentials = json.loads(Path(config).read_text())
            results = recognize_candidates(root / project / "original", credentials)
        except Exception:
            raise HTTPException(502, "Nie udało się rozpoznać utworu. Sprawdź konfigurację i spróbuj ponownie.")
        if not results:
            raise HTTPException(404, "Nie znaleziono pasującego utworu.")
        enriched = []
        for result in results:
            token_path = os.environ.get("SONG2ME_ACR_METADATA_TOKEN")
            if token_path and result.get("acr_id") and Path(token_path).is_file():
                try:
                    from .metadata import lookup_acr_metadata
                    extra = lookup_acr_metadata(result["acr_id"], Path(token_path).read_text().strip(),
                                                spotify_id=result.get("spotify_id", ""))
                    for key, value in extra.items():
                        if value and not result.get(key):
                            result[key] = value
                except Exception:
                    pass  # The recognition result remains useful without enrichment.
            spotify_path = os.environ.get("SONG2ME_SPOTIFY_CONFIG")
            if spotify_path and not result.get("cover_url") and result.get("spotify_id") and Path(spotify_path).is_file():
                try:
                    from .metadata import spotify_cover
                    spotify = json.loads(Path(spotify_path).read_text())
                    result["cover_url"] = spotify_cover(result["spotify_id"], spotify["client_id"], spotify["client_secret"])
                except Exception:
                    pass
            enriched.append(SongMetadata(**result))
        return enriched[0] if len(enriched) == 1 else {"candidates": enriched}

    def validate_mix(project, mix):
        row = store.find(project)
        expected = STEMS_16 if row and row["stem_count"] == 16 else STEMS_2 if row and row["stem_count"] == 2 else STEMS_6 if row and row["stem_count"] == 6 else STEMS
        job = store.find_refinement(project) if row and row["stem_count"] == 4 else None
        allowed = [set(expected)]
        if job and job["status"] == "ready":
            allowed.append(set(STEMS_6))
        if set(mix.tracks) not in allowed or mix.end < mix.start:
            raise HTTPException(422, "Niepoprawne ustawienia miksu.")

    @app.put("/api/projects/{project}/mix", status_code=204)
    def save(project: str, mix: Mix):
        validate_mix(project, mix)
        if not store.save_mix(project, mix.model_dump_json(exclude_unset=True)):
            raise HTTPException(404, "Brak gotowego projektu.")

    @app.get("/api/projects/{project}/mix-presets")
    def list_mix_presets(project: str):
        ready_project(project)
        return store.list_mix_presets(project)

    @app.post("/api/projects/{project}/mix-presets", status_code=201)
    def add_mix_preset(project: str, preset: MixPreset):
        ready_project(project)
        name = preset.name.strip()
        if not name:
            raise HTTPException(422, "Podaj nazwę miksu.")
        validate_mix(project, preset.mix)
        identifier = store.add_mix_preset(project, name, preset.mix.model_dump_json(exclude_unset=True))
        if identifier is None:
            ready_project(project)
            raise HTTPException(409, "Miks o tej nazwie już istnieje.")
        return {"id": identifier, "name": name, "mix": preset.mix.model_dump(exclude_unset=True)}

    @app.delete("/api/projects/{project}/mix-presets/{preset}", status_code=204)
    def delete_mix_preset(project: str, preset: str):
        if not store.delete_mix_preset(project, preset):
            raise HTTPException(404, "Nie znaleziono zapisanego miksu.")

    def stem_paths(project, layout, version):
        row = ready_project(project)
        count = row["stem_count"]
        # A four-track mixer may still be open when refinement finishes.
        job = store.find_refinement(project) if count == 4 and layout != 4 else None
        refined = bool(job and job["status"] == "ready")
        names = STEM_SETS[6 if refined else count]
        if layout is not None and layout != len(names):
            raise HTTPException(409, "Wczytaj ponownie ścieżki projektu.")
        folder = root / project
        if refined:
            if version is None:
                with store.connection() as db:
                    choice = db.execute("SELECT selected FROM version_jobs WHERE project=?", (project,)).fetchone()
                    version = choice[0] if choice else versions.STANDARD
            if version != versions.STANDARD:
                if not versions.available(folder, version):
                    raise HTTPException(409, "Wczytaj ponownie ścieżki projektu.")
                return versions.paths(folder, version)
        elif version and version != versions.STANDARD:
            raise HTTPException(409, "Brak takiej wersji.")
        return {name: folder / ("refined" if refined and name in REFINED else "") / f"{name}.wav"
                for name in names}

    @app.get("/api/projects/{project}/stems/{stem}")
    def stem_audio(project: str, stem: str, layout: int | None = None,
                   loaded: Annotated[int | None, Header(alias="X-Song2Me-Layout")] = None,
                   version: str | None = None):
        path = stem_paths(project, layout if layout is not None else loaded, version).get(stem)
        if path is None or not path.is_file():
            raise HTTPException(404, "Ścieżka nie jest dostępna.")
        return FileResponse(path, media_type="audio/wav")

    @app.get("/api/projects/{project}/stems.zip")
    def download_stems(project: str, layout: int | None = None, version: str | None = None):
        paths = stem_paths(project, layout, version)
        try:
            chunks = open_archive(paths)
        except (ValueError, wave.Error, EOFError, OSError):
            raise HTTPException(409, "Nie można pobrać kompletu zsynchronizowanych ścieżek.") from None
        return StreamingResponse(chunks, media_type="application/zip", headers={"Content-Disposition": "attachment"})

    @app.delete("/api/projects/{project}", status_code=204)
    def delete(project: str):
        if not store.mark_deleting(project):
            raise HTTPException(409, "Nie można teraz usunąć projektu.")
        remove(project)

    if static is not None:
        app.mount("/", StaticFiles(directory=static, html=True), name="web")
    return app


if password_file := os.environ.get("SONG2ME_PASSWORD_FILE"):
    probe_token = secrets.token_urlsafe(32)
    probe_path = Path("/tmp/song2me-health")
    probe_path.unlink(missing_ok=True)
    with probe_path.open("x") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(probe_token)
    app = create_app(Path("/data"), Path(password_file).read_text().strip(), Path("/app/web"), probe=probe_token)
