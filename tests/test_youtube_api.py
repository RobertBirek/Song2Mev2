import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from fastapi import HTTPException
    from song2me.api import YouTubeLink, create_app
    from song2me.store import Store
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class YouTubeApiTest(unittest.TestCase):
    def test_metadata_fills_only_missing_fields_using_the_latest_saved_values(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = create_app(root, "secret")
            routes = {route.path: route.endpoint for route in app.routes}
            fill = routes["/api/projects/{project}/metadata-from-youtube"]
            store = Store(root)
            project = store.reserve("Utwór.wav")
            store.update(project, "uploaded")
            folder = root / project
            folder.mkdir()
            original = folder / "original"
            original.write_bytes(b"untouched")
            store.save_metadata(project, '{"title":"Własny tytuł","genres":"Pop"}')

            def lookup(identifier):
                self.assertEqual(identifier, "abcd1234_EF")
                store.save_metadata(project, '{"title":"Własny tytuł","artist":"Własny wykonawca","genres":"Pop"}')
                return {"title": "Inny tytuł", "artist": "Inny wykonawca", "album": "Płyta", "release_date": "2020"}

            link = YouTubeLink(url="https://youtu.be/abcd1234_EF", skip_fields=["release_date"])
            with patch("song2me.youtube.metadata_from_video", side_effect=lookup):
                result = fill(project, link)
            self.assertEqual(result, {"album": "Płyta"})
            self.assertEqual(json.loads(store.find(project)["metadata"]),
                             {"title": "Własny tytuł", "artist": "Własny wykonawca", "genres": "Pop", "album": "Płyta"})
            self.assertEqual(original.read_bytes(), b"untouched")

    def test_invalid_link_and_unavailable_video_do_not_change_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = create_app(root, "secret")
            routes = {route.path: route.endpoint for route in app.routes}
            fill = routes["/api/projects/{project}/metadata-from-youtube"]
            store = Store(root)
            project = store.reserve("Utwór.wav")
            store.update(project, "uploaded")
            folder = root / project
            folder.mkdir()
            (folder / "original").write_bytes(b"untouched")
            with self.assertRaises(HTTPException) as invalid:
                fill(project, YouTubeLink(url="https://youtube.com.example.org/watch?v=abcd1234_EF"))
            self.assertEqual(invalid.exception.status_code, 422)
            with patch("song2me.youtube.metadata_from_video", side_effect=OSError), self.assertRaises(HTTPException) as unavailable:
                fill(project, YouTubeLink(url="https://youtu.be/abcd1234_EF"))
            self.assertEqual(unavailable.exception.status_code, 502)
            self.assertIsNone(store.find(project)["metadata"])
