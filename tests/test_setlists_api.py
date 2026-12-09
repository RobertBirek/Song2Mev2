import tempfile
import unittest
from pathlib import Path

try:
    from fastapi import HTTPException
    from song2me.api import create_app
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class SetlistsApiTest(unittest.TestCase):
    def test_import_copy_and_concurrent_edit_preserve_order(self):
        with tempfile.TemporaryDirectory() as temp:
            def routes():
                app = create_app(Path(temp), "secret")
                return {(r.path, method): r for r in app.routes for method in (getattr(r, "methods", None) or [])}

            path = "/api/setlists"
            handlers = routes()
            self.assertIn((path, "GET"), handlers)
            self.assertEqual(handlers[path, "GET"].endpoint(), [])
            create = handlers[path, "POST"]
            payload = create.body_field.type_
            legacy = payload(name="Moja setlista", project_ids=["second", "missing", "first"], legacy=True)
            original = create.endpoint(legacy)
            self.assertEqual(create.endpoint(legacy), original)
            copied = create.endpoint(payload(name="Występ", project_ids=original["project_ids"]))
            self.assertNotEqual(copied["id"], original["id"])
            change = handlers[path + "/{setlist_id}", "PUT"]
            updated = change.endpoint(copied["id"], change.body_field.type_(
                name="Koncert", project_ids=["first", "second"], revision=copied["revision"]))
            with self.assertRaises(HTTPException) as stale:
                change.endpoint(copied["id"], change.body_field.type_(
                    name="Próba", project_ids=[], revision=copied["revision"]))
            self.assertEqual(stale.exception.status_code, 409)
            self.assertEqual(routes()[path, "GET"].endpoint(), [original, updated])
