import base64
import json
import os
import secrets
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .store import MAX_SECONDS, STEMS, STEMS_2, STEMS_6, STEMS_16, UPLOAD_BYTES, Store


class TrackMix(BaseModel):
    gain: Annotated[float, Field(ge=0, le=1)]
    mute: bool
    solo: bool


class Mix(BaseModel):
    tracks: dict[str, TrackMix]
    start: Annotated[float, Field(ge=0, le=MAX_SECONDS)]
    end: Annotated[float, Field(ge=0, le=MAX_SECONDS)]


def create_app(root: Path, password: str, static: Path | None = None):
    store = Store(root)
    if not password:
        raise ValueError("Brak hasła Song2Me")
    expected = b"Basic " + base64.b64encode(f"song2me:{password}".encode())

    @asynccontextmanager
    async def lifespan(_app):
        for project in store.list():
            if project["status"] in {"uploading", "deleting"}:
                remove(project["id"])
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def remove(project):
        folder = root / project
        if folder.exists():
            shutil.rmtree(folder)
        store.forget(project)

    @app.middleware("http")
    async def private_access(request: Request, call_next):
        supplied = request.headers.get("authorization", "").encode()
        if not secrets.compare_digest(supplied, expected):
            return PlainTextResponse("Song2Me wymaga logowania.", status_code=401,
                                     headers={"WWW-Authenticate": 'Basic realm="Song2Me"'})
        if request.method in {"POST", "PUT", "DELETE"}:
            if request.headers.get("x-song2me-request") != "1":
                return PlainTextResponse("Niedozwolone żądanie.", status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/api/projects")
    def projects():
        return [{**dict(row), "mix": json.loads(row["mix"]) if row["mix"] else None,
                 "progress": read_progress(row)}
                for row in store.list() if row["status"] not in {"uploading", "deleting"}]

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
        project = store.reserve(name)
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
                    target.write(chunk)
            if not size:
                raise HTTPException(400, "Plik jest pusty.")
            store.update(project, "uploaded")
            accepted = True
            return {"id": project}
        finally:
            if not accepted:
                remove(project)

    class Separation(BaseModel):
        stem_count: Literal[2, 4, 6, 16]
        model: Literal["melband", "demucs"] = "melband"

    @app.post("/api/projects/{project}/separate", status_code=202)
    def enqueue(project: str, choice: Separation):
        if not store.enqueue(project, choice.stem_count, choice.model):
            raise HTTPException(409, "Nie można teraz rozpocząć separacji.")
        return {"id": project}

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

    @app.put("/api/projects/{project}/mix", status_code=204)
    def save(project: str, mix: Mix):
        row = store.find(project)
        expected = STEMS_16 if row and row["stem_count"] == 16 else STEMS_2 if row and row["stem_count"] == 2 else STEMS_6 if row and row["stem_count"] == 6 else STEMS
        if set(mix.tracks) != set(expected) or mix.end < mix.start:
            raise HTTPException(422, "Niepoprawne ustawienia miksu.")
        if not store.save_mix(project, mix.model_dump_json()):
            raise HTTPException(404, "Brak gotowego projektu.")

    @app.get("/api/projects/{project}/stems/{stem}")
    def stem_audio(project: str, stem: str):
        row = store.find(project)
        if not row or row["status"] != "ready" or stem not in (STEMS_16 if row["stem_count"] == 16 else STEMS_2 if row["stem_count"] == 2 else STEMS_6 if row["stem_count"] == 6 else STEMS):
            raise HTTPException(404, "Ścieżka nie jest dostępna.")
        path = root / project / f"{stem}.wav"
        if not path.is_file():
            raise HTTPException(404, "Ścieżka nie jest dostępna.")
        return FileResponse(path, media_type="audio/wav")

    @app.delete("/api/projects/{project}", status_code=204)
    def delete(project: str):
        if not store.mark_deleting(project):
            raise HTTPException(409, "Nie można teraz usunąć projektu.")
        remove(project)

    if static is not None:
        app.mount("/", StaticFiles(directory=static, html=True), name="web")
    return app


if password_file := os.environ.get("SONG2ME_PASSWORD_FILE"):
    app = create_app(Path("/data"), Path(password_file).read_text().strip(), Path("/app/web"))
