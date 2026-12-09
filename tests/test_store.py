import tempfile
import unittest
from pathlib import Path

from song2me.store import LIMIT, Store


class StoreTest(unittest.TestCase):
    def test_running_refinement_blocks_other_jobs_and_restart_fails_it(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            first = store.reserve("first.wav")
            second = store.reserve("second.wav")
            store.update(first, "ready")
            store.update(second, "ready")
            self.assertTrue(store.enqueue_refinement(first))
            self.assertEqual(store.claim_refinement(), first)
            self.assertTrue(store.enqueue_lyrics(second))
            self.assertIsNone(store.claim_lyrics())
            store.interrupt_refinement_jobs()
            self.assertEqual(store.find_refinement(first)["status"], "failed")
            self.assertEqual(store.claim_lyrics(), second)

    def test_refinement_uses_queue_without_replacing_ready_project(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            project = store.reserve("song.wav")
            store.update(project, "ready")
            self.assertTrue(store.enqueue_refinement(project))
            self.assertFalse(store.enqueue_refinement(project))
            self.assertEqual(store.find(project)["status"], "ready")
            self.assertEqual(store.mark_deleting(project), 0)
            self.assertEqual(store.claim_refinement(), project)
            self.assertIsNone(store.claim_refinement())
            self.assertTrue(store.finish_refinement(project, "failed", "Błąd"))
            self.assertEqual(store.find(project)["status"], "ready")
            self.assertEqual(store.find_refinement(project)["status"], "failed")

    def test_ten_minute_projects_fit_reserved_storage_budget(self):
        pcm_bytes = 600 * 44100 * 2 * 2
        ordinary_worst_case = 100 * 1024**2 + 7 * pcm_bytes
        comparison_worst_case = 100 * 1024**2 + 17 * pcm_bytes
        self.assertLessEqual(ordinary_worst_case, 1024**3)
        self.assertLessEqual(comparison_worst_case, 2 * 1024**3)
        self.assertLessEqual(LIMIT * 1024**3, 5 * 1024**3)

    def test_comparison_mode_is_explicit_and_saved(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            project = store.reserve("comparison.wav")
            store.update(project, "uploaded")
            self.assertTrue(store.enqueue(project, 16, "demucs"))
            self.assertEqual(store.find(project)["stem_count"], 16)
            self.assertEqual(store.find(project)["model"], "demucs")
            self.assertEqual(store.claim(), project)

    def test_comparison_mode_rejects_melband(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            project = store.reserve("comparison.wav")
            store.update(project, "uploaded")
            self.assertFalse(store.enqueue(project, 16, "melband"))

    def test_comparison_reserves_two_project_slots(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            project = store.reserve("comparison.wav")
            store.update(project, "uploaded")
            self.assertTrue(store.enqueue(project, 16, "demucs"))
            for index in range(LIMIT - 2):
                self.assertIsNotNone(store.reserve(f"{index}.wav"))
            self.assertIsNone(store.reserve("overflow.wav"))

    def test_comparison_rejected_when_reservation_is_full(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            projects = [store.reserve(f"{index}.wav") for index in range(LIMIT)]
            store.update(projects[0], "uploaded")
            self.assertFalse(store.enqueue(projects[0], 16, "demucs"))
            self.assertEqual(store.find(projects[0])["status"], "uploaded")

    def test_selecting_demucs_karaoke_and_preserving_legacy_default(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            fast = store.reserve("fast.wav")
            old = store.reserve("old.wav")
            store.update(fast, "uploaded")
            store.update(old, "uploaded")
            self.assertTrue(store.enqueue(fast, 2, "demucs"))
            self.assertTrue(store.enqueue(old, 2))
            self.assertEqual(store.find(fast)["model"], "demucs")
            self.assertEqual(store.find(old)["model"], "melband")
            self.assertFalse(store.enqueue(store.reserve("x.wav"), 4, "bad"))

    def test_karaoke_mode_is_explicit_and_saved_per_project(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            project = store.reserve("karaoke.wav")
            store.update(project, "uploaded")
            self.assertTrue(store.enqueue(project, 2))
            self.assertEqual(store.find(project)["stem_count"], 2)
            self.assertEqual(store.claim(), project)

    def test_explicit_queue_and_legacy_migration(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            with sqlite3.connect(path / "projects.sqlite3") as db:
                db.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT, status TEXT, error TEXT, mix TEXT, created TEXT)")
                db.execute("INSERT INTO projects VALUES ('old','old.wav','ready',NULL,NULL,'2026')")
            store = Store(path)
            self.assertEqual(store.find("old")["stem_count"], 4)
            project = store.reserve("new.wav")
            store.update(project, "uploaded")
            self.assertIsNone(store.claim())
            self.assertTrue(store.enqueue(project, 6))
            self.assertFalse(store.enqueue(project, 4))
            self.assertEqual(store.find(project)["stem_count"], 6)
            self.assertEqual(store.claim(), project)

    def test_only_one_job_is_claimed_at_a_time(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            first = store.reserve("first.wav")
            second = store.reserve("second.wav")
            store.update(first, "queued")
            store.update(second, "queued")
            self.assertEqual(store.claim(), first)
            self.assertIsNone(store.claim())
            store.update(first, "ready")
            self.assertEqual(store.claim(), second)

    def test_storage_reservations_cannot_exceed_budget(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            for index in range(LIMIT):
                self.assertIsNotNone(store.reserve(f"{index}.wav"))
            self.assertIsNone(store.reserve("overflow.wav"))
