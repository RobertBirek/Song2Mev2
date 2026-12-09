import tempfile
import unittest
from pathlib import Path

try:
    from fastapi import HTTPException
    from song2me.api import create_app
    from song2me.store import Store
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class MixPresetApiTest(unittest.TestCase):
    def test_named_mixes_persist_without_replacing_the_default_mix(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            first, second = [store.reserve(name) for name in ("first.wav", "second.wav")]
            for project in (first, second):
                store.update(project, "ready")

            def routes():
                app = create_app(root, "secret")
                return {(r.path, method): r for r in app.routes for method in (getattr(r, "methods", None) or [])}

            path = "/api/projects/{project}/mix-presets"
            handlers = routes()
            self.assertIn((path, "POST"), handlers)
            create = handlers[path, "POST"]
            payload = create.body_field.type_
            store.save_mix(first, '{"start":0,"end":1}')
            mix = {"start": 0.1, "end": 0.8, "tracks": {
                stem: {"gain": 0.5, "mute": stem == "vocals", "solo": False}
                for stem in ("vocals", "bass", "drums", "other")
            }}
            karaoke = create.endpoint(first, payload(name=" Karaoke ", mix=mix))
            rehearsal = create.endpoint(first, payload(name="Próba", mix=mix))
            self.assertEqual(karaoke["name"], "Karaoke")
            self.assertEqual(karaoke["mix"], mix)
            self.assertEqual(store.find(first)["mix"], '{"start":0,"end":1}')
            with self.assertRaises(HTTPException) as duplicate:
                create.endpoint(first, payload(name="Karaoke", mix=mix))
            self.assertEqual(duplicate.exception.status_code, 409)

            handlers = routes()
            self.assertEqual(handlers[path, "GET"].endpoint(first), [karaoke, rehearsal])
            self.assertEqual(handlers[path, "GET"].endpoint(second), [])
            delete = handlers[path + "/{preset}", "DELETE"].endpoint
            with self.assertRaises(HTTPException):
                delete(second, karaoke["id"])
            delete(first, karaoke["id"])
            self.assertEqual(handlers[path, "GET"].endpoint(first), [rehearsal])
