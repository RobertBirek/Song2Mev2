import unittest
import tempfile
from pathlib import Path


class LyricsTest(unittest.TestCase):
    def test_interrupted_transcription_is_failed_without_touching_saved_text(self):
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            project = store.reserve("test.wav")
            store.update(project, "ready")
            store.save_lyrics(project, '{"words":[]}')
            store.enqueue_lyrics(project)
            self.assertEqual(store.claim_lyrics(), project)
            store.interrupt_lyrics_jobs()
            self.assertEqual(store.find_lyrics_job(project)["status"], "failed")
            self.assertEqual(store.find(project)["lyrics"], '{"words":[]}')

    def test_completed_transcription_is_a_proposal_not_an_overwrite(self):
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            project = store.reserve("test.wav")
            store.update(project, "ready")
            store.save_lyrics(project, '{"words":[]}')
            self.assertTrue(store.enqueue_lyrics(project))
            self.assertEqual(store.claim_lyrics(), project)
            self.assertTrue(store.finish_lyrics(project, "ready", result='{"words":[{"text":"Hej"}]}'))
            self.assertEqual(store.find(project)["lyrics"], '{"words":[]}')
            self.assertIn("Hej", store.find_lyrics_job(project)["result"])

    def test_separation_and_transcription_never_run_concurrently(self):
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            first = store.reserve("first.wav")
            second = store.reserve("second.wav")
            store.update(first, "ready")
            store.update(second, "uploaded")
            self.assertTrue(store.enqueue_lyrics(first))
            self.assertTrue(store.enqueue(second, 4))
            self.assertIsNone(store.claim_lyrics())
            self.assertEqual(store.claim(), second)
            self.assertIsNone(store.claim_lyrics())
            store.update(second, "ready")
            self.assertEqual(store.claim_lyrics(), first)
            third = store.reserve("third.wav")
            store.update(third, "uploaded")
            self.assertTrue(store.enqueue(third, 4))
            self.assertIsNone(store.claim())

    def test_transcription_queue_preserves_ready_status_and_excludes_deletion(self):
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            project = store.reserve("test.wav")
            store.update(project, "ready")
            self.assertTrue(store.enqueue_lyrics(project))
            self.assertEqual(store.find(project)["status"], "ready")
            self.assertEqual(store.claim_lyrics(), project)
            self.assertFalse(store.mark_deleting(project))
            self.assertIsNone(store.claim())
            store.finish_lyrics(project, "failed", "error")
            self.assertTrue(store.mark_deleting(project))

    def test_enhanced_lrc_includes_each_word_timestamp(self):
        from song2me.lyrics import to_enhanced_lrc
        words = [
            {"text": "Raz", "start": 1.25, "end": 1.55, "line": 0},
            {"text": "dwa", "start": 1.7, "end": 2.2, "line": 0},
            {"text": "Trzy", "start": 5.0, "end": 5.4, "line": 1},
        ]
        self.assertEqual(to_enhanced_lrc(words), "[00:01.25]<00:01.25>Raz<00:01.55> <00:01.70>dwa<00:02.20>\n[00:05.00]<00:05.00>Trzy<00:05.40>\n")

    def test_save_lyrics_only_for_ready_project(self):
        from song2me.store import Store
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            project = store.reserve("test.wav")
            store.update(project, "uploaded")
            self.assertFalse(store.save_lyrics(project, "[]"))
            store.update(project, "ready")
            self.assertTrue(store.save_lyrics(project, "[]"))
            self.assertEqual(store.find(project)["lyrics"], "[]")
            self.assertFalse(store.save_lyrics("missing", "[]"))

    def test_word_timing_must_be_finite_ordered_and_within_recording(self):
        from song2me.lyrics import validate_lyrics
        words = [
            {"text": "Pierwsze", "start": 1.0, "end": 1.5, "line": 0},
            {"text": "słowo", "start": 1.6, "end": 2.0, "line": 0},
        ]
        self.assertEqual(validate_lyrics(words, 10), words)
        for replacement in (float("nan"), -1, 11):
            bad = [words[0], {**words[1], "end": replacement}]
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                validate_lyrics(bad, 10)

    def test_instrumental_gaps_have_no_active_word(self):
        from song2me.lyrics import active_word
        words = [{"text": "Hej", "start": 1.0, "end": 2.0, "line": 0}]
        self.assertIsNone(active_word(words, 0.5))
        self.assertEqual(active_word(words, 1.5), 0)
        self.assertIsNone(active_word(words, 2.0))

    def test_invalid_entries_and_zero_length_words_are_rejected(self):
        from song2me.lyrics import validate_lyrics
        for item in (None, {"text": "Hej", "start": 1.0, "end": 1.0, "line": 0},
                     {"text": "Hej", "start": 1.0, "end": 2.0, "line": -1}):
            with self.subTest(item=item), self.assertRaises(ValueError):
                validate_lyrics([item], 10)
