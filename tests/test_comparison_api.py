import tempfile
import unittest
from pathlib import Path

try:
    from fastapi import HTTPException
    from song2me.api import Mix, create_app
    from song2me.store import Store
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class ComparisonApiTest(unittest.TestCase):
    def test_running_comparison_reports_stage(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "uploaded")
            self.assertTrue(store.enqueue(project, 16, "demucs"))
            self.assertEqual(store.claim(), project)
            (root / project).mkdir()
            (root / project / "progress").write_text("2")
            app = create_app(root, "secret")
            endpoint = next(route.endpoint for route in app.routes if route.path == "/api/projects" and "GET" in route.methods)
            self.assertEqual(endpoint()[0]["progress"], 2)

    def test_comparison_stems_and_mix_are_scoped_to_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "uploaded")
            self.assertTrue(store.enqueue(project, 16, "demucs"))
            store.update(project, "ready")
            folder = root / project
            folder.mkdir()
            (folder / "a_vocals.wav").write_bytes(b"wav")
            app = create_app(root, "secret")
            routes = {route.path: route.endpoint for route in app.routes}
            get_stem = routes["/api/projects/{project}/stems/{stem}"]
            self.assertEqual(get_stem(project, "a_vocals").path, folder / "a_vocals.wav")
            with self.assertRaises(HTTPException):
                get_stem(project, "instrumental")
            names = [f"{group}_{stem}" for group, stems in (
                ("a", ("vocals", "bass", "drums", "other")),
                ("b", ("vocals", "bass", "drums", "guitar", "piano", "other")),
                ("c", ("vocals", "bass", "drums", "guitar", "piano", "other")),
            ) for stem in stems]
            mix = Mix(tracks={name: {"gain": 1, "mute": False, "solo": False} for name in names}, start=0, end=1)
            routes["/api/projects/{project}/mix"](project, mix)
            self.assertIsNotNone(store.find(project)["mix"])
