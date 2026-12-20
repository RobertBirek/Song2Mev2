import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from measure_separation import onair, read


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
