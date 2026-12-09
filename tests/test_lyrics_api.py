import tempfile
import unittest
import wave
from pathlib import Path

try:
    from fastapi import HTTPException
except ImportError:
    HTTPException = None


@unittest.skipIf(HTTPException is None, "Test wymaga zależności API")
class LyricsApiTest(unittest.TestCase):
    def test_transcription_result_can_be_read_without_replacing_saved_text(self):
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            store.save_lyrics(project, '{"words":[]}')
            store.enqueue_lyrics(project)
            store.claim_lyrics()
            store.finish_lyrics(project, "ready", result='{"words":[{"text":"Hej","start":0.1,"end":0.5,"line":0}]}')
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/lyrics/transcription" and "GET" in route.methods)
            result = route(project)
            self.assertEqual(result["status"], "ready")
            self.assertEqual(result["result"]["words"][0]["text"], "Hej")
            self.assertEqual(store.find(project)["lyrics"], '{"words":[]}')

    def test_explicit_transcription_enqueues_without_changing_project(self):
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            folder = root / project
            folder.mkdir()
            (folder / "vocals.wav").write_bytes(b"fixture")
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/lyrics/transcribe")
            route(project)
            self.assertEqual(store.find(project)["status"], "ready")
            self.assertEqual(store.claim_lyrics(), project)

    def test_exports_saved_word_timestamps_as_enhanced_lrc(self):
        from song2me.api import create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            store.save_lyrics(project, '{"words":[{"text":"Hej","start":0.1,"end":0.5,"line":0}]}')
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/lyrics.lrc")
            response = route(project)
            self.assertIn(b"[00:00.10]<00:00.10>Hej<00:00.50>", response.body)

    def test_saves_valid_words_and_rejects_out_of_range(self):
        from song2me.api import Lyrics, create_app
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            folder = root / project
            folder.mkdir()
            with wave.open(str(folder / "vocals.wav"), "wb") as file:
                file.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                file.writeframes(bytes(44100 * 4))
            app = create_app(root, "secret")
            route = next(route.endpoint for route in app.routes if route.path == "/api/projects/{project}/lyrics")
            valid = Lyrics(words=[{"text": "Hej", "start": 0.1, "end": 0.5, "line": 0}])
            route(project, valid)
            before = store.find(project)["lyrics"]
            with self.assertRaises(HTTPException) as error:
                route(project, Lyrics(words=[{"text": "Hej", "start": 0.1, "end": 1.5, "line": 0}]))
            self.assertEqual(error.exception.status_code, 422)
            self.assertEqual(store.find(project)["lyrics"], before)
