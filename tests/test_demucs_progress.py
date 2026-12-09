import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class DemucsProgressTest(unittest.TestCase):
    def test_publishes_phases_progress_and_estimate(self):
        from song2me.demucs_progress import DemucsProgress

        with tempfile.TemporaryDirectory() as temp, patch("song2me.demucs_progress.time") as clock:
            path = Path(temp) / "progress.json"
            clock.monotonic.return_value = 10
            clock.time.return_value = 100
            progress = DemucsProgress(path)
            self.assertEqual(json.loads(path.read_text())["phase"], "loading")
            progress.start()
            clock.monotonic.return_value = 30
            chunk = {"state": "end", "segment_offset": 10, "audio_length": 100}
            progress.chunk(chunk)
            self.assertIsNone(json.loads(path.read_text())["remaining_seconds"])
            clock.monotonic.return_value = 50
            progress.chunk({**chunk, "segment_offset": 25})
            state = json.loads(path.read_text())
            self.assertEqual(state["percent"], 25)
            self.assertEqual(state["remaining_seconds"], 120)
            progress.saving()
            self.assertEqual(json.loads(path.read_text())["phase"], "saving")
