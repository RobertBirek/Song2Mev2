import tempfile
import unittest
import wave
import subprocess
import shutil
from pathlib import Path
from unittest.mock import patch

from song2me.separate import separate_karaoke


class KaraokeTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Wymaga ffmpeg")
    def test_ten_minute_mp3_decodes_without_truncation(self):
        from song2me.separate import decode
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=44100:duration=600",
                            "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k",
                            "-f", "mp3", str(folder / "original")], check=True, timeout=90)
            with wave.open(str(decode(folder))) as audio:
                self.assertEqual(audio.getnframes(), 600 * 44100)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Wymaga ffmpeg")
    def test_mp3_longer_than_ten_minutes_is_rejected(self):
        from song2me.separate import decode
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=44100:duration=600.1",
                            "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k",
                            "-f", "mp3", str(folder / "original")], check=True, timeout=90)
            with self.assertRaises(ValueError):
                decode(folder)

    def test_decode_accepts_ten_minute_audio(self):
        from types import SimpleNamespace
        from song2me.separate import decode

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "original").touch()
            def command(args, **kwargs):
                if args[0] == "ffprobe":
                    return SimpleNamespace(stdout="600")
                with wave.open(str(folder / "input.wav"), "wb") as target:
                    target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                    target.writeframes(bytes(4))
                return SimpleNamespace()
            with patch("song2me.separate.subprocess.run", side_effect=command):
                self.assertEqual(decode(folder), folder / "input.wav")

    def test_rejects_stems_that_do_not_match_input_length(self):
        class FakeSession:
            def __init__(self, device):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def infer(self, input_folder, *, store_dir, output_format):
                paths = []
                for stem in ("vocals", "instrumental"):
                    path = Path(store_dir) / f"{stem}.wav"
                    with wave.open(str(path), "wb") as file:
                        file.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                        file.writeframes(bytes(44000 * 4))
                    paths.append({"output_id": stem, "output_path": str(path)})
                return paths
        import types
        import sys
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "input.wav"
            with wave.open(str(source), "wb") as file:
                file.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                file.writeframes(bytes(44100 * 4))
            with patch.dict(sys.modules, {"mel_band_roformer": types.SimpleNamespace(MelBandRoformerSession=FakeSession)}):
                with self.assertRaisesRegex(ValueError, "długość"):
                    separate_karaoke(folder, source)
            self.assertEqual({p.name for p in folder.iterdir()}, {"input.wav"})

    def test_rejects_mismatched_stem_lengths_without_publishing(self):
        class FakeSession:
            def __init__(self, device):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def infer(self, input_folder, *, store_dir, output_format):
                result = []
                for stem, frames in (("vocals", 44100), ("instrumental", 44000)):
                    path = Path(store_dir) / f"{stem}.wav"
                    with wave.open(str(path), "wb") as file:
                        file.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                        file.writeframes(bytes(frames * 4))
                    result.append({"output_id": stem, "output_path": str(path)})
                return result
        import types
        import sys
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "input.wav"
            source.write_bytes(b"fixture")
            with patch.dict(sys.modules, {"mel_band_roformer": types.SimpleNamespace(MelBandRoformerSession=FakeSession)}):
                with self.assertRaisesRegex(ValueError, "Niezsynchronizowane"):
                    separate_karaoke(folder, source)
            self.assertEqual({p.name for p in folder.iterdir()}, {"input.wav"})

    def test_removes_work_directory_when_inference_fails(self):
        class FakeSession:
            def __init__(self, device):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def infer(self, *args, **kwargs):
                raise RuntimeError("model error")
        import types
        import sys
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "input.wav"
            source.write_bytes(b"fixture")
            with patch.dict(sys.modules, {"mel_band_roformer": types.SimpleNamespace(MelBandRoformerSession=FakeSession)}):
                with self.assertRaisesRegex(RuntimeError, "model error"):
                    separate_karaoke(folder, source)
            self.assertTrue(source.exists())
            self.assertFalse((folder / "karaoke-work").exists())

    def test_publishes_only_valid_two_stems(self):
        class FakeSession:
            def __init__(self, device):
                assert device == "cpu"
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def infer(self, input_folder, *, store_dir, output_format):
                assert output_format == "wav_s16"
                result = []
                for stem in ("vocals", "instrumental"):
                    path = Path(store_dir) / f"{stem}.wav"
                    with wave.open(str(path), "wb") as file:
                        file.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                        file.writeframes(bytes(44100 * 4))
                    result.append({"output_id": stem, "output_path": str(path)})
                return result
        import types
        import sys
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "input.wav"
            with wave.open(str(source), "wb") as file:
                file.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                file.writeframes(bytes(44100 * 4))
            with patch.dict(sys.modules, {"mel_band_roformer": types.SimpleNamespace(MelBandRoformerSession=FakeSession)}):
                separate_karaoke(folder, source)
            self.assertEqual({p.name for p in folder.iterdir()}, {"vocals.wav", "instrumental.wav"})
