import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from session_client import signed_in
from song2me import piano_queue
from song2me.api import create_app
from song2me.store import Store


class PianoStudio(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root)
        self.project = self.store.reserve("keys.wav")
        self.store.update(self.project, "ready")
        self.directory = self.root / self.project
        (self.directory / "refined").mkdir(parents=True)
        for name in ["vocals.wav", "refined/piano.wav"]:
            with wave.open(str(self.directory / name), "wb") as target:
                target.setparams((1, 2, 8000, 0, "NONE", ""))
                target.writeframes(bytes(32000))
        self.client = signed_in(create_app(self.root, "secret"))
        self.base = f"/api/projects/{self.project}/piano"
        self.range = dict(start=0, end=2)
        self.attack = dict(time=.25, duration=.5, pitch=60, confidence=.82, velocity=93)
        self.raw = dict(notes=[self.attack], pedals=[dict(time=.2, end=1)])
        self.score = dict(**self.range, notes=[dict(**self.attack, hand=1, id="k0", voice=1,
                          originalTime=.25, originalDuration=.5)], beats=3, bpm=90, division=4,
                          anchor=.2, key="Dm", uncertain=False, changes=[], pedals=self.raw["pedals"])
        self.bundle = dict.fromkeys(("medium", "easy", "faithful"), self.score)

    def test_browser_and_revisions_are_independent(self):
        path = self.base + "/scores"
        self.assertEqual(self.client.put(self.base + "-score", json=self.score).status_code, 204)
        old = self.client.get(self.base + "-score").content
        result = self.client.post(path, json=dict(self.bundle, detected=self.raw))
        self.assertEqual(result.status_code, 201)
        key = result.json()["id"]
        self.assertEqual(self.client.get(self.base + "/analyses/" + key).json(), self.raw)
        medium = f"{path}/{key}/medium"
        edit = dict(revision=1, score=dict(self.score, bpm=105))
        self.assertEqual(self.client.put(medium, json=edit).json(), {"revision": 2})
        self.assertEqual(self.client.put(medium, json=edit).status_code, 409)
        self.assertEqual(self.client.get(medium+"?revision=1").json()["score"]["bpm"], 90)
        self.assertEqual(self.client.get(medium).json()["score"]["bpm"], 105)
        self.assertEqual(self.client.get(f"{path}/{key}/easy").json()["score"]["bpm"], 90)
        self.assertEqual(len(self.client.get(path).json()), 4)
        self.assertEqual(self.client.put(self.base + "-score", json=self.score).status_code, 409)
        self.assertEqual(self.client.get(self.base + "-score").content, old)
        self.store.forget(self.project)
        with self.store.connection() as db:
            for table in ["piano_jobs", "piano_revisions"]:
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_queue_exclusion_cancel_and_restart(self):
        url = self.base + "/analyses"
        def enqueue():
            return self.client.post(url, json=self.range)
        first = enqueue().json()["id"]
        self.assertEqual(enqueue().status_code, 409)
        self.assertFalse(self.store.mark_deleting(self.project))
        self.assertEqual(self.client.delete(url+"/"+first).status_code, 204)
        self.assertIsNone(piano_queue.claim(self.store))
        second = enqueue().json()["id"]
        self.assertTrue(self.store.enqueue_harmony(self.project))
        self.assertIsNone(piano_queue.claim(self.store))
        self.assertEqual(self.store.claim_harmony(), self.project)
        self.store.finish_harmony(self.project, "ready")
        job = piano_queue.claim(self.store)
        self.assertEqual(job["id"], second)
        self.assertTrue(self.store.enqueue_harmony(self.project))
        self.assertIsNone(self.store.claim_harmony())
        self.client.delete(url+"/"+second).raise_for_status()
        piano_queue.interrupt(self.store)
        self.assertEqual(self.client.get(url).json()[0]["status"], "cancelled")
        self.assertEqual(self.store.claim_harmony(), self.project)
        self.store.finish_harmony(self.project, "ready")
        enqueue().raise_for_status()
        piano_queue.claim(self.store)
        piano_queue.interrupt(self.store)
        self.assertEqual(self.client.get(url).json()[0]["status"], "failed")
        self.assertTrue(self.store.mark_deleting(self.project))

    def test_worker_result_survives_reload_and_cannot_be_overwritten(self):
        url = self.base + "/analyses"
        key = self.client.post(url, json=self.range).json()["id"]
        job = piano_queue.claim(self.store)
        with patch("song2me.piano_queue.subprocess.Popen") as popen:
            def create(command, **kwargs):
                self.assertEqual(Path(command[3]), self.directory / "refined/piano.wav")
                Path(command[-1]).write_text(json.dumps(self.raw))
                return process
            process = popen.return_value
            process.__enter__.return_value = process
            process.communicate.return_value = ("90", None)
            process.returncode = 0
            popen.side_effect = create
            piano_queue.run(self.store, job)
        self.assertEqual(self.client.get(url).json()[0]["progress"], 100)
        self.assertEqual(self.client.get(url+"/"+key).json(), self.raw)
        data = dict(self.bundle, analysis=key)
        self.assertEqual(self.client.post(self.base+"/scores", json=data).status_code, 201)
        self.assertEqual(self.client.post(self.base+"/scores", json=data).status_code, 409)
        self.assertEqual(len(self.client.get(self.base+"/scores").json()), 3)

    def test_range_validation_and_stem(self):
        path = self.base + "/scores"
        data = dict(self.bundle, detected=self.raw)
        for invalid in [dict(end=4), dict(notes=self.score["notes"] * 2),
                        dict(pedals=[dict(time=1, end=.5)]), dict(key="<script>")]:
            result = self.client.post(path, json=dict(data, easy=dict(self.score, **invalid)))
            self.assertEqual(result.status_code, 422)
        self.assertEqual(self.client.get(path).json(), [])
        (self.directory/"refined/piano.wav").unlink()
        self.assertEqual(self.client.post(self.base+"/analyses", json=self.range).status_code, 409)
