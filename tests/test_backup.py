import sqlite3
import tempfile
import unittest
import wave
from pathlib import Path

from song2me.store import Store
from deploy.backup import file_hashes, snapshot, verify, verify_restore


class BackupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "projects"
        self.out = self.root.parent / "copy"
        self.out.mkdir()
        Store(self.root)
        self.db = sqlite3.connect(self.root / "projects.sqlite3")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("INSERT INTO projects(id,name,status,stem_count) VALUES (?, 'test', 'ready', 2)", ("a"*32,))
        self.db.commit()
        self.folder = self.root / ("a"*32)
        self.folder.mkdir()
        (self.folder / "original").write_bytes(b"music")
        for stem in ("vocals", "instrumental"):
            with wave.open(str(self.folder / (stem + ".wav")), "wb") as w:
                w.setparams((2, 2, 44100, 0, "NONE", ""))
                w.writeframes(bytes(400))

    def copy(self):
        snapshot(self.root, self.out)

    def test_wal_and_independent_files(self):
        self.copy()
        (self.folder / "original").unlink()
        self.assertEqual((self.out / self.folder.name / "original").read_bytes(), b"music")
        with sqlite3.connect(self.out / "projects.sqlite3") as db:
            self.assertEqual(db.execute("SELECT name FROM projects").fetchone(), ("test",))

    def test_restore_rejects_modified_audio_even_if_lengths_match(self):
        self.copy()
        expected = file_hashes(self.out)
        self.assertEqual(verify_restore(self.out, expected), (1, 2))
        with (self.out / self.folder.name / "vocals.wav").open("r+b") as audio:
            audio.seek(80)
            audio.write(b"\x01")
        self.assertEqual(verify(self.out), (1, 2))
        with self.assertRaisesRegex(ValueError, "różnią"):
            verify_restore(self.out, expected)

    def test_restore_rejects_different_database_with_same_project_count(self):
        self.copy()
        expected = file_hashes(self.out)
        with sqlite3.connect(self.out / "projects.sqlite3") as db:
            db.execute("UPDATE projects SET name='other'")
        db.close()
        self.assertEqual(verify(self.out), (1, 2))
        with self.assertRaisesRegex(ValueError, "różnią"):
            verify_restore(self.out, expected)

    def test_restore_rejects_link_to_identical_source(self):
        self.copy()
        expected = file_hashes(self.out)
        path = self.out / self.folder.name / "original"
        path.unlink()
        path.symlink_to(self.folder / "original")
        with self.assertRaisesRegex(ValueError, "Dowiązanie"):
            verify_restore(self.out, expected)

    def test_busy_worker(self):
        self.db.execute("UPDATE projects SET status='running'")
        self.db.commit()
        with self.assertRaises(BlockingIOError):
            self.copy()

    def test_missing_stem(self):
        (self.folder / "vocals.wav").unlink()
        with self.assertRaises(FileNotFoundError):
            self.copy()

    def test_failed_project_still_needs_original_for_retry(self):
        self.db.execute("UPDATE projects SET status='failed'")
        self.db.commit()
        (self.folder / "original").unlink()
        with self.assertRaises(FileNotFoundError):
            self.copy()

    def test_rejects_complete_wav_with_different_length(self):
        with wave.open(str(self.folder / "vocals.wav"), "wb") as w:
            w.setparams((2, 2, 44100, 0, "NONE", ""))
            w.writeframes(bytes(396))
        with self.assertRaisesRegex(ValueError, "Niezsynchronizowane"):
            self.copy()
