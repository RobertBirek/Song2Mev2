"""Authenticated controls for non-destructive instrument versions."""
import io
import wave

from fastapi import HTTPException, Response
from pydantic import BaseModel, Field

from . import versions as v


class Choice(BaseModel):
    code: str = Field(pattern=r"^[sd]{3}[sdbc]{2}$")
    previous: str = Field(default=v.STANDARD, pattern=r"^[sd]{3}[sdbc]{2}$")
    apply: bool = False


def describe(root, item, progress):
    project = item["id"]
    job = {key: item.pop("version_" + key) for key in ("selected", "status", "code", "error", "cancel")}
    if item["refinement"]["status"] != "ready" or not (root / project / "original").is_file():
        return
    job["selected"] = job["selected"] or v.STANDARD
    job["engines"] = v.engines(root)
    job["ready"] = [c for c in v.SOURCES.values() if v.available(root / project, c)]
    try:
        job["fallback"] = (root / project / "versions" / v.BANQUET / "fallback").read_text().split()
    except OSError:
        job["fallback"] = []
    job["progress"] = progress(project, "versions") if job["status"] == "running" else None
    item["refinement"]["versions"] = job


def install(app, store, ready):
    base = "/api/projects/{project}/versions"

    @app.post(base, status_code=202)
    def prepare(project: str, choice: Choice):
        ready(project)
        if not v.enqueue(store, project, choice.code, choice.apply, choice.previous):
            raise HTTPException(409, "Wersja niedostępna lub zmieniona. Odśwież projekt i spróbuj ponownie.")
        return {"code": choice.code}

    @app.delete(base, status_code=204)
    def stop(project: str):
        if not v.cancel(store, project):
            raise HTTPException(409, "Zadanie zostało już zakończone.")

    @app.get(base + "/{code}/{stem}")
    def preview(project: str, code: str, stem: str, start: float = 0):
        job = store.find_refinement(project)
        folder = store.root / project
        if (ready(project)["stem_count"] != 4 or not job or job["status"] != "ready"
                or code not in (v.STANDARD, *v.SOURCES.values()) or stem not in v.STEMS
                or not v.available(folder, code) or not 0 <= start < 600):
            raise HTTPException(404, "Próbka niedostępna.")
        result = io.BytesIO()
        try:
            with wave.open(str(v.inputs(folder, code)[stem])) as src, wave.open(result, "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                src.setpos(min(round(start * 44100), max(0, src.getnframes() - 12 * 44100)))
                target.writeframes(src.readframes(12 * 44100))
        except (OSError, EOFError, wave.Error):
            raise HTTPException(409, "Błąd odczytu próbki.") from None
        return Response(result.getvalue(), media_type="audio/wav")
