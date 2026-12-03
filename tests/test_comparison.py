import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch


class ComparisonTest(unittest.TestCase):
    def test_three_passes_use_original_original_then_first_other(self):
        try:
            import torch
        except ImportError:
            self.skipTest("Test wymaga torch w obrazie workera")
        from song2me.separate import separate
        calls = []

        class FakeSeparator:
            def __init__(self, model, **kwargs):
                self.model = model

            def separate_audio_file(self, path):
                calls.append((self.model, "original"))
                value = .1 if self.model == "htdemucs" else .2
                names = ("vocals", "bass", "drums", "other") if value == .1 else ("vocals", "bass", "drums", "guitar", "piano", "other")
                return None, {name: torch.full((2, 100), value) for name in names}

            def separate_tensor(self, audio, rate):
                calls.append((self.model, "other"))
                self_test.assertTrue(torch.allclose(audio, torch.full((2, 100), .1)))
                return None, {name: torch.full((2, 100), .3) for name in ("vocals", "bass", "drums", "guitar", "piano", "other")}

        self_test = self
        modules = {"demucs": types.ModuleType("demucs"), "demucs.api": types.SimpleNamespace(Separator=FakeSeparator)}
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules, modules):
            folder = Path(temp)
            source = folder / "input.wav"
            source.write_bytes(b"fixture")
            separate(folder, source, 16, "demucs")
            self.assertEqual(calls, [("htdemucs", "original"), ("htdemucs_6s", "original"), ("htdemucs_6s", "other")])
            files = list(folder.glob("*.wav"))
            self.assertEqual(len(files), 16)
            for path in files:
                with wave.open(str(path)) as wav:
                    self.assertEqual((wav.getnframes(), wav.getframerate(), wav.getnchannels()), (100, 44100, 2))
            self.assertTrue((folder / "c_piano.wav").exists())
