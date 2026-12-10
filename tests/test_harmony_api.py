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


@unittest.skipIf(create_app is None, "Test wymaga FastAPI")
class HarmonyTest(unittest.TestCase):
    def test_saves_only_valid_ordered_markers_on_project_timeline(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("Utwór.wav")
            store.update(project, "ready")
            (root / project).mkdir()
            with wave.open(str(root / project / "vocals.wav"), "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                target.writeframes(bytes(44100 * 4))

            routes = {method: route for route in create_app(root, "secret").routes
                      if route.path == "/api/projects/{project}/harmony" for method in route.methods}
            self.assertIn("PUT", routes)
            self.assertIsNone(routes["GET"].endpoint(project))
            payload = routes["PUT"].body_field.type_
            draft = {"key": "Am", "uncertain": False, "changes": [{"time": 0.1, "chord": "Am"}]}
            routes["PUT"].endpoint(project, payload(**draft))
            with self.assertRaises(HTTPException) as error:
                routes["PUT"].endpoint(project, payload(**{**draft, "changes": [{"time": 1.1, "chord": "Am"}]}))
            self.assertEqual(error.exception.status_code, 422)
            self.assertEqual(routes["GET"].endpoint(project), draft)
