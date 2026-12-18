import struct
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch


def source_wav(path, value):
    with wave.open(str(path), "wb") as target:
        target.setparams((2, 2, 44100, 0, "NONE", ""))
        target.writeframes(struct.pack("<h", round(value * 32768)) * 64)


class RefinementTest(unittest.TestCase):
    def test_refinement_rejects_clipping_instead_of_losing_audio(self):
        try:
            import torch
        except ImportError:
            self.skipTest("Test wymaga torch w obrazie workera")
        from song2me.refinement import refine

        class FakeSeparator:
            def __init__(self, **kwargs):
                pass

            def separate_audio_file(self, path):
                source = torch.full((2, 32), 0.9)
                return source, {"guitar": torch.full((2, 32), -0.5),
                                "piano": torch.zeros((2, 32))}

        modules = {"demucs": types.ModuleType("demucs"), "demucs.api": types.SimpleNamespace(Separator=FakeSeparator)}
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules, modules):
            folder = Path(temp)
            source = folder / "source.wav"
            source_wav(source, 0.9)
            with self.assertRaisesRegex(ValueError, "zakres audio"):
                refine(source, folder)
            self.assertTrue(source.exists())

    def test_refined_tracks_reconstruct_original_other(self):
        try:
            import torch
        except ImportError:
            self.skipTest("Test wymaga torch w obrazie workera")
        from song2me.refinement import refine

        class FakeSeparator:
            def __init__(self, model, **kwargs):
                assert model == "htdemucs_6s"

            def separate_audio_file(self, path):
                source = torch.full((2, 32), 0.3)
                tracks = {name: torch.full((2, 32), 0.1) for name in
                          ("vocals", "bass", "drums", "guitar", "piano", "other")}
                return source, tracks

        modules = {"demucs": types.ModuleType("demucs"), "demucs.api": types.SimpleNamespace(Separator=FakeSeparator)}
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules, modules):
            folder = Path(temp)
            source = folder / "source.wav"
            source_wav(source, 0.3)
            refine(source, folder)
            values = []
            for name in ("guitar", "piano", "other"):
                with wave.open(str(folder / f"{name}.wav"), "rb") as audio:
                    self.assertEqual((audio.getnframes(), audio.getframerate(), audio.getnchannels()), (32, 44100, 2))
                    values.append(int.from_bytes(audio.readframes(1)[:2], "little", signed=True))
            self.assertEqual(sum(values), round(0.3 * 32768))
