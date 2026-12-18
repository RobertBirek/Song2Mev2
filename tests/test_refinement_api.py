import tempfile
import unittest
import wave
from pathlib import Path

try:
    from fastapi import HTTPException
    from song2me.api import create_app
    from song2me.store import Store
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class RefinementApiTest(unittest.TestCase):
    def test_running_project_exposes_demucs_progress(self):
        import json
        import time
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "running")
            folder = root / project
            folder.mkdir()
            (folder / "separation-progress.json").write_text(json.dumps({
                "phase": "separating", "percent": 40, "started_at": time.time() - 90,
                "remaining_seconds": 135,
            }))
            app = create_app(root, "secret")
            projects = next(route.endpoint for route in app.routes if route.path == "/api/projects" and "GET" in route.methods)
            progress = projects()[0]["separation_progress"]
            self.assertEqual((progress["phase"], progress["percent"], progress["remaining_seconds"]), ("separating", 40, 135))
            self.assertGreaterEqual(progress["elapsed_seconds"], 90)
            store.update(project, "ready")
            self.assertIsNone(projects()[0]["separation_progress"])

    def test_new_separation_accepts_only_four_stem_demucs(self):
        from pydantic import ValidationError
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            first = store.reserve("first.wav")
            second = store.reserve("second.wav")
            store.update(first, "uploaded")
            store.update(second, "uploaded")
            app = create_app(root, "secret")
            route = next(route for route in app.routes if route.path == "/api/projects/{project}/separate")
            choice = route.body_field.type_
            with self.assertRaises(ValidationError):
                choice(stem_count=2, model="melband")
            with self.assertRaises(ValidationError):
                choice(stem_count=4, model="other")
            self.assertFalse(store.enqueue(first, 2, "demucs_6s"))
            route.endpoint(first, choice(stem_count=4, model="demucs_6s"))
            self.assertEqual(store.find(first)["model"], "demucs_6s")
            route.endpoint(second, choice(stem_count=4, model="demucs"))
            self.assertEqual(store.find(second)["model"], "demucs")

    def test_refinement_queue_and_refined_stem_access(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            folder = root / project
            folder.mkdir()
            with wave.open(str(folder / "other.wav"), "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                target.writeframes(bytes(40))
            app = create_app(root, "secret")
            routes = {(route.path, method): route.endpoint for route in app.routes for method in (getattr(route, "methods", None) or [])}
            enqueue = routes[("/api/projects/{project}/refinement", "POST")]
            status = routes[("/api/projects/{project}/refinement", "GET")]
            stem = routes[("/api/projects/{project}/stems/{stem}", "GET")]
            self.assertEqual(enqueue(project), {"id": project})
            self.assertEqual(status(project)["status"], "queued")
            with self.assertRaises(HTTPException):
                enqueue(project)
            with self.assertRaises(HTTPException):
                stem(project, "guitar")
            store.claim_refinement()
            (folder / "refined").mkdir()
            for name in ("guitar", "piano", "other"):
                (folder / "refined" / f"{name}.wav").write_bytes(b"fixture")
            store.finish_refinement(project, "ready")
            self.assertEqual(stem(project, "guitar").path, folder / "refined" / "guitar.wav")
            self.assertEqual(stem(project, "other").path, folder / "refined" / "other.wav")
