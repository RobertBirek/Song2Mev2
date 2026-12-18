import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from song2me.pcm import write_stems


class PCMTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = self.folder / "input.wav"
        self.original = np.array([[31000, -29999], [-4000, 29100], [0, -1700]] * 22000, dtype="<i2")
        with wave.open(str(self.source), "wb") as file:
            file.setparams((2, 2, 44100, 0, "NONE", ""))
            file.writeframes(self.original.tobytes())
        self.part = self.original.T.astype(np.float32) / 32768

    def read(self, name):
        with wave.open(str(self.folder / f"{name}.wav")) as file:
            self.assertEqual(file.getparams()[:4], (2, 2, 44100, len(self.original)))
            return np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").reshape(-1, 2).astype(int)

    def test_alternate_model_outputs_four_stems_and_preserves_input(self):
        from song2me.separate import separate

        class Tensor:
            def __init__(self, value):
                self.value = value

            def detach(self):
                return self

            def numpy(self):
                return self.value

        models = []
        tracks = {name: Tensor(self.part * gain) for name, gain in
                  (("vocals", .5), ("bass", .1), ("drums", .2), ("guitar", .15), ("piano", .05))}

        class Separator:
            def __init__(self, model, **kwargs):
                models.append(model)

            def separate_audio_file(self, path):
                return None, tracks

        modules = {"torch": types.SimpleNamespace(set_num_threads=lambda n: None, set_num_interop_threads=lambda n: None),
                   "demucs": types.ModuleType("demucs"), "demucs.api": types.SimpleNamespace(Separator=Separator)}
        with patch.dict(sys.modules, modules):
            separate(self.folder, self.source, 4, "demucs_6s")
        self.assertEqual(models, ["htdemucs_6s"])
        names = {"vocals", "bass", "drums", "other"}
        self.assertEqual({p.stem for p in self.folder.glob("*.wav")}, names)
        np.testing.assert_array_equal(self.read("vocals"), np.rint(self.original * .5))
        np.testing.assert_array_equal(sum(self.read(name) for name in names), self.original)

    def test_rounding_errors_cancel_across_block_boundary(self):
        stems = {"bass": self.part * .11, "drums": self.part * .33, "vocals": self.part * .23}
        self.assertEqual(write_stems(self.source, self.folder, stems, "other", allow_attenuation=True), 1)
        np.testing.assert_array_equal(sum(self.read(name) for name in (*stems, "other")), self.original)

    def test_common_attenuation_prevents_clipping_without_changing_balance(self):
        parts = {"vocals": self.part * 2, "bass": self.part * -.5}
        gain = write_stems(self.source, self.folder, parts, "other", allow_attenuation=True)
        self.assertTrue(0 < gain < 1)
        np.testing.assert_array_equal(self.read("vocals"), np.rint(self.original.astype(float) * 2 * gain))
        np.testing.assert_array_equal(self.read("vocals") + self.read("bass") + self.read("other"),
                                      np.rint(self.original * gain))

    def test_invalid_or_short_stems_cannot_be_published(self):
        for part in (self.part[:, :-1], self.part[:1], self.part * np.nan):
            with self.assertRaises(ValueError):
                write_stems(self.source, self.folder, {"bass": part}, "other", allow_attenuation=True)
        self.assertEqual(list(self.folder.iterdir()), [self.source])
