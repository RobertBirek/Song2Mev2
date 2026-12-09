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
class FragmentsApiTest(unittest.TestCase):
    def test_fragment_persists_independently_of_mix_and_is_scoped_to_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            first, second = [store.reserve(name) for name in ("first.wav", "second.wav")]
            for project in (first, second):
                store.update(project, "ready")
                (root / project).mkdir()
                with wave.open(str(root / project / "vocals.wav"), "wb") as target:
                    target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                    target.writeframes(bytes(44100 * 4))

            def routes():
                app = create_app(root, "secret")
                return {(r.path, method): r for r in app.routes for method in (getattr(r, "methods", None) or [])}

            path = "/api/projects/{project}/fragments"
            handlers = routes()
            create = handlers[path, "POST"]
            payload = create.body_field.type_
            store.save_mix(first, '{"start":0,"end":1}')
            fragment = create.endpoint(first, payload(name=" Refren ", start=0.25, end=0.75))
            self.assertEqual(fragment["name"], "Refren")
            with self.assertRaises(HTTPException) as invalid:
                create.endpoint(first, payload(name="Za długo", start=0.25, end=1.1))
            self.assertEqual(invalid.exception.status_code, 422)
            self.assertEqual(store.find(first)["mix"], '{"start":0,"end":1}')

            handlers = routes()
            self.assertEqual(handlers[path, "GET"].endpoint(first), [fragment])
            self.assertEqual(handlers[path, "GET"].endpoint(second), [])
            delete = handlers[path + "/{fragment}", "DELETE"].endpoint
            with self.assertRaises(HTTPException):
                delete(second, fragment["id"])
            delete(first, fragment["id"])
            self.assertEqual(handlers[path, "GET"].endpoint(first), [])
