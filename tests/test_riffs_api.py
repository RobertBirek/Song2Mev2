import tempfile
import unittest
import wave
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from song2me.api import create_app
    from song2me.store import Store
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class RiffsApiTest(unittest.TestCase):
    def test_full_tab(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("Solo.wav")
            store.update(project, "ready")
            (root / project).mkdir(exist_ok=True)
            with wave.open(str(root / project / "vocals.wav"), "wb") as target:
                target.setparams((1, 2, 8000, 0, "NONE", ""))
                target.writeframes(bytes(61 * 16000))
            headers = {"X-Song2Me-Request": "1", "Authorization": "Basic c29uZzJtZTpzZWNyZXQ="}
            client = TestClient(create_app(root, "secret"), headers=headers)
            url = f"/api/projects/{project}/tabs/guitar"
            bass = f"/api/projects/{project}/tabs/bass"
            notes = [dict(time=i / 10, duration=.1, pitch=64, string=1, fret=0) for i in range(601)]
            self.assertEqual(client.put(url, json={"notes": notes}).status_code, 204)
            client = TestClient(create_app(root, "secret"), headers=headers)
            self.assertIsNone(client.get(bass).json())
            self.assertEqual(client.put(bass, json={"notes": [
                dict(time=60, duration=.2, pitch=28, string=4, fret=0)]}).status_code, 204)
            for patch in (dict(time=61), dict(string=2), dict(pitch=65, fret=1), dict(time=.01)):
                self.assertEqual(client.put(url, json={"notes": [notes[0], {**notes[0], **patch}]}).status_code, 422)
            self.assertEqual(client.get(url).json(), {"notes": notes})
            store.forget(project)
            self.assertIsNone(store.find_tab(project, "guitar"))

    def test_saves_edited_notes_only_for_their_fragment_and_instrument(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("Utwór.wav")
            store.update(project, "ready")
            fragment = store.add_fragment(project, "Riff", 10, 12)
            other = store.add_fragment(project, "Solo", 20, 22)
            base = f"/api/projects/{project}/fragments"
            guitar = f"{base}/{fragment['id']}/riffs/guitar"
            headers = {"X-Song2Me-Request": "1", "Authorization": "Basic c29uZzJtZTpzZWNyZXQ="}
            client = TestClient(create_app(root, "secret"), headers=headers)
            notes = [{"time": 10.1, "duration": 0.3, "pitch": 64, "string": 1, "fret": 0}]
            self.assertEqual(client.put(guitar, json={"notes": notes}, headers=headers).status_code, 204)
            client = TestClient(create_app(root, "secret"), headers=headers)
            self.assertEqual(client.get(guitar).json(), {"notes": notes})
            self.assertIsNone(client.get(f"{base}/{fragment['id']}/riffs/bass").json())
            self.assertIsNone(client.get(f"{base}/{other['id']}/riffs/guitar").json())
            for bad in [{"time": 9}, {"duration": 3}, {"fret": 2}]:
                self.assertEqual(client.put(guitar, json={"notes": [{**notes[0], **bad}]},
                                            headers=headers).status_code, 422)
            overlap = [notes[0], {**notes[0], "time": 10.2}]
            self.assertEqual(client.put(guitar, json={"notes": overlap}, headers=headers).status_code, 422)
            self.assertEqual(client.get(guitar).json(), {"notes": notes})
            rhythm = {"bpm": 120, "beats": 3, "division": 4, "firstBar": 10.25,
                      "corrections": [{"start": -1, "length": 2}]}
            result = {"notes": notes, "rhythm": rhythm}
            self.assertEqual(client.put(guitar, json=result).status_code, 204)
            self.assertEqual(TestClient(create_app(root, "secret"), headers=headers).get(guitar).json(), result)
            for bad in ({"corrections": []}, {"firstBar": 11.99},
                        {"corrections": [{"start": -4, "length": 1}]}):
                self.assertEqual(client.put(guitar, json={**result, "rhythm": {**rhythm, **bad}}).status_code, 422)
            self.assertEqual(client.get(guitar).json(), result)
            self.assertEqual(client.delete(f"{base}/{fragment['id']}", headers=headers).status_code, 204)
            self.assertEqual(client.get(guitar).status_code, 404)
