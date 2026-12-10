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


@unittest.skipIf(create_app is None, "Test wymaga FastAPI")
class YouTubeImportTest(unittest.TestCase):
    def test_import_publishes_only_finished_mp3(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            routes = {route.path: route.endpoint for route in create_app(root, "secret").routes}
            self.assertIn("/api/projects/import-youtube", routes)
            import_audio = routes["/api/projects/import-youtube"]
            link = YouTubeLink(url="https://youtu.be/GJVwbyAY4Sk?si=private")

            def downloaded(identifier, destination):
                self.assertEqual(identifier, "GJVwbyAY4Sk")
                destination.write_bytes(b"fixture")
                return "Artysta - Utwór"

            with patch("song2me.youtube.download_mp3", side_effect=downloaded), \
                 patch("song2me.youtube.song_metadata", return_value={"title": "Utwór", "artist": "Artysta"}):
                project = import_audio(link)["id"]
            self.assertEqual(store.find(project)["status"], "uploaded")
            self.assertEqual(store.find(project)["name"], "Utwór.mp3")
            self.assertEqual((root / project / "original").read_bytes(), b"fixture")
            with patch("song2me.youtube.download_mp3", side_effect=OSError), self.assertRaises(HTTPException):
                import_audio(link)
            self.assertEqual([row["id"] for row in store.list()], [project])
