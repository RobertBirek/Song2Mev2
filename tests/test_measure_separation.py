import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from measure_pipeline import check_stems
from measure_separation import onair, read
from song2me.pcm import write_stems


class ReferenceAudioTest(unittest.TestCase):
    def test_entire_song_includes_partial_final_second_and_excludes_master(self):
        # Nine stems at 1000, plus an unrelated mastered mix. The final frame
        # is louder in the vocal only; gain must be common to all sources.
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("Vox", "Bass", "Kick", "Snare", "Build Drums", "Hats",
                         "Ambience, FX, Drones", "Lead Fill", "Pluck", "Master"):
                samples = np.full((44101, 2), 1000, dtype="<i2")
                if name == "Vox":
                    samples[-1, 0] = 4000
                with wave.open(str(folder / f"{name}.wav"), "wb") as target:
                    target.setparams((2, 2, 44100, 0, "NONE", ""))
                    target.writeframes(samples.tobytes())
            mix, groups = onair(folder, 0, seconds=None)
            self.assertEqual(mix.shape, (44101, 2))
            self.assertEqual(mix[-1].tolist(), [24000, 18000])
            self.assertEqual(groups["vocals"][-1].tolist(), [8000, 2000])
            self.assertEqual(groups["drums"][0].tolist(), [8000, 8000])
            self.assertEqual(groups["other"][0].tolist(), [6000, 6000])

    def test_truncated_last_frame_fails_measurement(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "short.wav"
            with wave.open(str(source), "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", ""))
                target.writeframes(bytes(44100 * 4))
            source.write_bytes(source.read_bytes()[:-4])
            with self.assertRaises(ValueError):
                read(source, 1)


class StemSynchronizationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        rng = np.random.default_rng(17)
        self.refs = {name: rng.integers(-1000, 1001, (89200, 2), dtype=np.int32)
                     for name in ("vocals", "bass", "drums", "other")}
        # A short burst after silence, crossing into a partial final second.
        # Opposite channel polarities would cancel in a mono downmix.
        vocals = self.refs["vocals"]
        vocals[:88100] = vocals[88300:] = 0
        vocals[:, 1] = -vocals[:, 0]
        self.mix = sum(self.refs.values()).astype("<i2")
        self.source = self.folder / "input.wav"
        with wave.open(str(self.source), "wb") as target:
            target.setparams((2, 2, 44100, 0, "NONE", ""))
            target.writeframes(self.mix.tobytes())

    def measure(self, vocals):
        parts = {"vocals": vocals, "bass": self.refs["bass"], "drums": self.refs["drums"]}
        write_stems(self.source, self.folder, {k: v.T / 32768 for k, v in parts.items()},
                    "other", allow_attenuation=False)
        reconstructed = sum(read(self.folder / f"{name}.wav", None) for name in self.refs)
        np.testing.assert_array_equal(reconstructed, self.mix)
        return check_stems(self.folder, self.mix, self.refs)

    def test_reports_signed_frame_lag_per_source(self):
        result = self.measure(np.roll(self.refs["vocals"], -3, axis=0))
        self.assertEqual(result.get("lag_frames"), {"vocals": -3, "bass": 0, "drums": 0, "other": 0})

    def test_rejects_early_and_late_vocals_despite_exact_pcm_sum(self):
        for offset, diagnostic in ((-441, "-441"), (441, r"\+441")):
            with self.subTest(offset=offset), self.assertRaisesRegex(AssertionError, f"vocals.*{diagnostic}"):
                self.measure(np.roll(self.refs["vocals"], offset, axis=0))

    def test_silent_estimate_cannot_pass_as_synchronized(self):
        with self.assertRaisesRegex(AssertionError, "vocals.*signal"):
            self.measure(np.zeros_like(self.refs["vocals"]))
