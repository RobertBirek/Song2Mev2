import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from fastapi import HTTPException
except ImportError:
    HTTPException = None


@unittest.skipIf(HTTPException is None, "Test wymaga zależności API")
class MetadataApiTest(unittest.TestCase):
    def test_spotify_link_returns_suggestion_without_saving_or_reading_audio(self):
        from song2me.api import SpotifyLink, create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            store.update(project, "uploaded")
            token = root / "token"
            token.write_text("test-token")
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/metadata-from-spotify")
            with patch.dict("os.environ", {"SONG2ME_ACR_METADATA_TOKEN": str(token)}, clear=True):
                with patch("song2me.metadata.lookup_spotify_link", return_value={"title": "Tytuł", "artist": "Keane"}):
                    response = route(project, SpotifyLink(url="https://open.spotify.com/track/0ll8uFnc0nANY35E0Lfxvg"))
            self.assertEqual(response.artist, "Keane")
            self.assertIsNone(store.find(project)["metadata"])

    def test_conflicting_recognitions_are_returned_without_changing_project(self):
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            store.update(project, "uploaded")
            (root / project).mkdir()
            (root / project / "original").write_bytes(b"fixture")
            config = root / "acr.json"
            config.write_text("{}")
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/recognize")
            choices = [{"title": "Somewhere", "artist": "Clever Lopez"}, {"title": "Somewhere", "artist": "Keane"}]
            with patch.dict("os.environ", {"SONG2ME_ACR_CONFIG": str(config)}, clear=True):
                with patch("song2me.metadata.recognize_candidates", return_value=choices):
                    response = route(project)
            self.assertEqual([item.artist for item in response["candidates"]], ["Clever Lopez", "Keane"])
            self.assertIsNone(store.find(project)["metadata"])

    def test_acr_metadata_enriches_without_overwriting_existing_data(self):
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            store.update(project, "uploaded")
            (root / project).mkdir()
            (root / project / "original").write_bytes(b"fixture")
            config = root / "acr.json"
            config.write_text("{}")
            token = root / "token"
            token.write_text("test-token")
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/recognize")
            result = {"title": "Original", "artist": "Artist", "acr_id": "123abc", "genres": "Rock"}
            with patch.dict("os.environ", {"SONG2ME_ACR_CONFIG": str(config), "SONG2ME_ACR_METADATA_TOKEN": str(token)}):
                with patch("song2me.metadata.recognize_candidates", return_value=[result]), patch("song2me.metadata.lookup_acr_metadata", return_value={"genres": "Pop", "label": "Label"}):
                    response = route(project)
            self.assertEqual(response.genres, "Rock")
            self.assertEqual(response.label, "Label")
            self.assertIsNone(store.find(project)["metadata"])

    def test_recognition_optionally_enriches_and_returns_extra_fields(self):
        import json
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            store.update(project, "uploaded")
            (root / project).mkdir()
            (root / project / "original").write_bytes(b"fixture")
            config = root / "acr.json"
            config.write_text("{}")
            spotify = root / "spotify.json"
            spotify.write_text(json.dumps({"client_id": "id", "client_secret": "secret"}))
            result = {"title": "Tytuł", "artist": "Artysta", "genres": "Rock", "label": "Label",
                      "isrc": "US1234567890", "spotify_id": "0123456789ABCDEFGHIJKL"}
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/recognize")
            with patch.dict("os.environ", {"SONG2ME_ACR_CONFIG": str(config), "SONG2ME_SPOTIFY_CONFIG": str(spotify)}):
                with patch("song2me.metadata.recognize_candidates", return_value=[result]), patch("song2me.metadata.spotify_cover", return_value="https://i.scdn.co/image/abc"):
                    response = route(project)
            self.assertEqual(response.genres, "Rock")
            self.assertEqual(response.isrc, "US1234567890")
            self.assertEqual(response.cover_url, "https://i.scdn.co/image/abc")

    def test_cover_is_only_returned_for_existing_project(self):
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            store.update(project, "uploaded")
            (root / project).mkdir()
            (root / project / "cover.jpg").write_bytes(b"fixture")
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/cover")
            self.assertEqual(route(project).path, root / project / "cover.jpg")
            with self.assertRaises(HTTPException):
                route("missing")

    def test_recognition_without_configuration_is_clear_and_preserves_original(self):
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            store.update(project, "uploaded")
            (root / project).mkdir()
            original = root / project / "original"
            original.write_bytes(b"untouched")
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/recognize")
            with patch.dict("os.environ", {}, clear=True), self.assertRaises(HTTPException) as error:
                route(project)
            self.assertEqual(error.exception.status_code, 503)
            self.assertEqual(original.read_bytes(), b"untouched")

    def test_edit_metadata_is_saved_and_missing_project_is_rejected(self):
        from song2me.api import SongMetadata, create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.mp3")
            store.update(project, "uploaded")
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/metadata")
            route(project, SongMetadata(title="Tytuł", artist="Artysta"))
            self.assertIn("Tytuł", store.find(project)["metadata"])
            with self.assertRaises(HTTPException):
                route("missing", SongMetadata())
