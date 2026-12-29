import tempfile
import unittest
import wave
from pathlib import Path

from fastapi.testclient import TestClient
from song2me.api import create_app
from song2me.store import Store


class PianoTest(unittest.TestCase):
    def test_roundtrip_bounds_and_deletion(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = Store(root)
            project = store.reserve("Keys.wav")
            store.update(project, "ready")
            (root / project).mkdir(exist_ok=True)
            with wave.open(str(root / project / "vocals.wav"), "wb") as target:
                target.setparams((1, 2, 8000, 0, "NONE", ""))
                target.writeframes(bytes(32000))
            headers = {"X-Song2Me-Request": "1", "Authorization": "Basic c29uZzJtZTpzZWNyZXQ="}
            client = TestClient(create_app(root, "secret"), headers=headers)
            url = f"/api/projects/{project}/piano-score"
            self.assertIsNone(client.get(url).json())
            score = dict(start=0, end=2, bpm=90, beats=3, division=4, anchor=.12, changes=[],
                         notes=[dict(hand=h, pitch=p, time=.1, duration=d)
                                for h, p, d in [(1, 72, .5), (1, 76, .75), (2, 48, 1.5)]])
            self.assertEqual(client.put(url, json=score).status_code, 204)
            for patch in [dict(end=3), dict(end=1), dict(notes=[]), dict(bpm=0),
                          dict(notes=[dict(score["notes"][0], pitch=109)])]:
                self.assertEqual(client.put(url, json=score | patch).status_code, 422)
            self.assertEqual(client.get(url).json(), score)
            store.forget(project)
            with store.connection() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM piano_scores").fetchone()[0], 0)
