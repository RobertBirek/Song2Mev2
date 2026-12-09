import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch


class TranscriptionTest(unittest.TestCase):
    def test_extracts_words_with_timestamps_without_touching_input(self):
        from song2me.transcription import transcribe
        model_options = []
        class FakeModel:
            def __init__(self, *args, **kwargs):
                model_options.append(kwargs)
            def transcribe(self, source, **kwargs):
                assert kwargs["word_timestamps"] is True
                word = types.SimpleNamespace(word="Hej", start=0.1, end=0.5)
                return iter([types.SimpleNamespace(words=[word])]), None
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "vocals.wav"
            with wave.open(str(source), "wb") as file:
                file.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                file.writeframes(bytes(44100 * 4))
            before = source.read_bytes()
            with patch.dict(sys.modules, {"faster_whisper": types.SimpleNamespace(WhisperModel=FakeModel)}):
                result = transcribe(source)
            self.assertEqual(result, [{"text": "Hej", "start": 0.1, "end": 0.5, "line": 0}])
            self.assertEqual(model_options[0]["revision"], "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66")
            self.assertEqual((model_options[0]["device"], model_options[0]["cpu_threads"]), ("cpu", 2))
            self.assertEqual(source.read_bytes(), before)
