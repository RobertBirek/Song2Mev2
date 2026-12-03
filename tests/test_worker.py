import unittest
import tempfile
from pathlib import Path

from song2me.worker import cleanup, job_timeout


class WorkerTest(unittest.TestCase):
    def test_comparison_cleanup_preserves_original(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("original", "a_vocals.wav", "b_guitar.wav", "c_piano.wav", "progress", "progress.tmp"):
                (folder / name).touch()
            cleanup(folder)
            self.assertEqual({path.name for path in folder.iterdir()}, {"original"})

    def test_comparison_has_time_for_three_passes(self):
        self.assertEqual(job_timeout(16, "demucs"), 45 * 60)

    def test_karaoke_gets_longer_timeout_without_changing_demucs(self):
        self.assertEqual(job_timeout(2), 4 * 60 * 60)
        self.assertEqual(job_timeout(4), 15 * 60)
        self.assertEqual(job_timeout(6), 15 * 60)
        self.assertEqual(job_timeout(2, "demucs"), 15 * 60)
        self.assertEqual(job_timeout(2, "melband"), 4 * 60 * 60)
