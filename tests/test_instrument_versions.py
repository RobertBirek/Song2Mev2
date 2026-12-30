import io
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from session_client import signed_in
from song2me import versions as v, piano_queue, version_worker
from song2me.api import create_app
from song2me.instrument_audio import output, read_pcm, render
from song2me.store import Store


class InstrumentVersions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        self.key = self.store.reserve("song.wav")
        self.base = "/api/projects/" + self.key
        self.folder = self.root / self.key
        (self.folder / "refined").mkdir(parents=True)
        for stem, path in v.paths(self.folder, v.STANDARD).items():
            with output(path) as stream:
                stream.writeframes(np.full(2*44100, 50, '<i2').tobytes())
        (self.folder / 'other.wav').write_bytes((self.folder / 'refined/other.wav').read_bytes())
        (self.folder / 'original').write_bytes((self.folder / 'other.wav').read_bytes())
        self.store.update(self.key, "ready")
        self.store.enqueue_refinement(self.key)
        self.store.claim_refinement()
        self.store.finish_refinement(self.key, "ready")
        self.api = self.enterContext(signed_in(create_app(self.root, "secret")))

    def alternative(self):
        folder = self.folder / "versions" / v.DIRECT
        folder.mkdir(parents=True)
        render(self.folder, v.DIRECT, {s: np.full((2, 44100), 75.) for s in v.STEMS}, folder)
        return folder

    def summary(self):
        return self.api.get('/api/projects').json()[0]["refinement"]["versions"]

    def choose(self, code, previous=v.STANDARD):
        return self.api.post(self.base + "/versions", json=dict(code=code, previous=previous, apply=True))

    def test_preview_pinned_exports_piano_and_restore(self):
        folder = self.alternative()
        self.assertIn(v.DIRECT, self.summary()["ready"])
        clip = self.api.get(self.base + "/versions/ddddd/piano?start=0.1")
        self.assertEqual(clip.content, (folder / "piano.wav").read_bytes())
        self.assertEqual(self.choose(v.DIRECT).status_code, 202)
        self.assertEqual(self.summary()["selected"], v.DIRECT)
        self.assertEqual(self.choose(v.STANDARD).status_code, 409)
        self.assertEqual(self.api.get(self.base + "/stems/piano").content, clip.content)
        self.assertNotEqual(self.api.get(self.base + "/stems/piano?version=sssss").content, clip.content)
        self.api.post(self.base + "/piano/analyses", json=dict(start=0, end=1, version=v.DIRECT)).raise_for_status()
        self.choose(v.STANDARD, previous=v.DIRECT).raise_for_status()
        job = piano_queue.claim(self.store)
        self.assertEqual(piano_queue.source(self.folder, 4, job["version"]), folder / "piano.wav")
        self.assertEqual(self.summary()["selected"], v.STANDARD)
        archive = self.api.get(self.base + "/stems.zip?layout=6&version=ddddd")
        with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
            self.assertIn(clip.content, [z.read(n) for n in z.namelist()])
        self.assertEqual(self.api.get(self.base + "/stems/piano?version=../../foo").status_code, 409)
        self.assertEqual(self.choose("bssss").status_code, 422)
        self.assertEqual(self.choose("ssssc").status_code, 409)

    def test_hybrid_worker_and_queue(self):
        self.alternative()
        self.choose("ssssd").raise_for_status()
        self.assertFalse(self.store.mark_deleting(self.key))
        self.assertEqual(self.choose(v.STANDARD).status_code, 409)
        job = v.claim(self.store)
        self.assertTrue(self.store.enqueue_harmony(self.key))
        self.assertIsNone(self.store.claim_harmony())
        version_worker.run(self.store, job)
        self.assertEqual(self.summary()["selected"], "ssssd")
        combo = v.paths(self.folder, "ssssd")
        self.assertEqual(int(read_pcm(combo['piano'])[0, 0]), 75)
        self.assertEqual(int(read_pcm(combo['other'])[0, 0]), 25)
        self.assertEqual(self.store.claim_harmony(), self.key)
        self.assertEqual(self.summary()["status"], "ready")

    def test_cancel_recovery_and_disk_reserve(self):
        url = self.base + "/versions"
        with patch("song2me.store.Store._has_space", return_value=False):
            self.assertEqual(self.api.post(url, json=dict(code=v.DIRECT)).status_code, 507)
        self.api.post(url, json=dict(code=v.DIRECT)).raise_for_status()
        self.api.delete(url).raise_for_status()
        self.assertIsNone(v.claim(self.store))
        self.assertEqual(self.summary()["status"], "cancelled")
        self.api.post(url, json=dict(code=v.DIRECT)).raise_for_status()
        v.claim(self.store)
        version_worker.recover(self.store)
        self.assertEqual(self.summary()["status"], "failed")
        self.assertEqual(self.summary()["selected"], v.STANDARD)
        self.assertTrue(self.store.mark_deleting(self.key))
        self.store.forget(self.key)
        self.assertEqual(self.api.get("/api/projects").json(), [])

    def test_extreme_peaks_and_channel_synchronization(self):
        temp = self.folder / 'out'
        temp.mkdir()
        estimates = {name: np.full((2, 44100), -50000.) for name in ('piano','guitar')}
        self.assertEqual(render(self.folder, v.BANQUET, estimates, temp), 44100)
        actual = sum(read_pcm(path).astype(np.int32) for path in temp.glob('*.wav'))
        self.assertTrue(np.all(actual == 150))
        estimates["piano"][0, 1] = np.nan
        with self.assertRaises(ValueError):
            render(self.folder, v.BANQUET, estimates, temp)

    def test_quiet_example_is_not_used(self):
        from song2me.banquet import example
        self.assertIsNone(example(np.zeros((2, 500))))
        self.assertEqual(tuple(example(np.ones((2, 44100))*64).shape), (2, 441000))
