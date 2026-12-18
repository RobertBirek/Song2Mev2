import fcntl
import unittest
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from song2me.worker import cleanup, job_timeout


class WorkerTest(unittest.TestCase):
    def test_worker_deadline_covers_long_job_and_resets_to_idle(self):
        from song2me.health import WORKER_GRACE, refresh_worker, worker_running
        from song2me.worker import KARAOKE_TIMEOUT
        with tempfile.TemporaryDirectory() as temp, (Path(temp) / "worker.lock").open("w+b") as lock, \
                patch("song2me.health.time.monotonic") as clock:
            root = Path(temp)
            fcntl.flock(lock, fcntl.LOCK_EX)
            clock.return_value = 100
            refresh_worker(lock, KARAOKE_TIMEOUT)
            clock.return_value = 100 + KARAOKE_TIMEOUT
            self.assertTrue(worker_running(root))
            clock.return_value += WORKER_GRACE
            self.assertFalse(worker_running(root))
            refresh_worker(lock, KARAOKE_TIMEOUT)
            refresh_worker(lock)
            self.assertTrue(worker_running(root))
            clock.return_value += WORKER_GRACE
            self.assertFalse(worker_running(root))

    def interrupted_refinement(self):
        from song2me.store import Store
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(Path(temp.name))
        key = store.reserve("test.wav")
        store.update(key, "ready")
        folder = store.root / key
        (folder / "refined").mkdir(parents=True)
        with wave.open(str(folder / "other.wav"), "wb") as audio:
            audio.setparams((2, 2, 44100, 0, "NONE", ""))
            audio.writeframes(bytes(400))
        (folder / "refined/guitar.wav").write_bytes(b"partial")
        self.assertTrue(store.enqueue_refinement(key))
        self.assertEqual(store.claim_refinement(), key)
        return store, key, folder

    @staticmethod
    def generate_refinement(args, **kwargs):
        for stem in ("guitar", "piano", "other"):
            (Path(args[-1]) / f"{stem}.wav").write_bytes(Path(args[-2]).read_bytes())
        return SimpleNamespace(returncode=0)

    def test_interrupted_refinement_can_be_retried_after_restart(self):
        from song2me.health import refresh_worker
        from song2me.worker import REFINEMENT_TIMEOUT, recover_refinement_jobs, run
        store, key, folder = self.interrupted_refinement()
        original = (folder / "other.wav").read_bytes()
        recover_refinement_jobs(store)
        self.assertEqual(store.find_refinement(key)["status"], "failed")
        self.assertTrue(store.enqueue_refinement(key))
        with (store.root / "worker.lock").open("w+b") as lock, \
                patch("song2me.worker.refresh_worker", wraps=refresh_worker) as heartbeat, \
                patch("song2me.worker.subprocess.run", side_effect=self.generate_refinement), \
                patch("song2me.worker.time.sleep", side_effect=StopIteration), self.assertRaises(StopIteration):
            run(store, lock)
        heartbeat.assert_any_call(lock, REFINEMENT_TIMEOUT)
        heartbeat.assert_called_with(lock)
        self.assertEqual(store.find_refinement(key)["status"], "ready")
        for name in ("other", "refined/guitar", "refined/piano", "refined/other"):
            self.assertEqual((folder / f"{name}.wav").read_bytes(), original)
        self.assertFalse(list(folder.glob(".refinement-*")))

    def test_failed_publication_restores_previous_output(self):
        from song2me.worker import run_refinement_job
        store, key, folder = self.interrupted_refinement()
        with patch("song2me.worker.subprocess.run", side_effect=self.generate_refinement), \
                patch("song2me.worker.os.rename", side_effect=OSError("publication failed")) as publish:
            run_refinement_job(store, key)
        publish.assert_called_once()
        self.assertEqual(store.find_refinement(key)["status"], "failed")
        self.assertEqual((folder / "refined/guitar.wav").read_bytes(), b"partial")

    def test_retry_reuses_valid_output_and_preserves_unknown_files(self):
        from song2me.worker import run_refinement_job
        store, key, folder = self.interrupted_refinement()
        unknown = folder / "refined/notes"
        unknown.write_bytes(b"keep")
        with patch("song2me.worker.subprocess.run") as process:
            run_refinement_job(store, key)
            self.assertEqual(store.find_refinement(key)["status"], "failed")
            self.assertEqual(unknown.read_bytes(), b"keep")
            unknown.unlink()
            self.generate_refinement([folder / "other.wav", folder / "refined"])
            self.assertTrue(store.enqueue_refinement(key))
            self.assertEqual(store.claim_refinement(), key)
            run_refinement_job(store, key)
            self.assertEqual(store.find_refinement(key)["status"], "ready")
            process.assert_not_called()

    def test_recovery_only_removes_known_scratch_audio(self):
        from song2me.worker import recover_refinement_jobs
        store, key, folder = self.interrupted_refinement()
        scratch = Path(tempfile.mkdtemp(prefix=".refinement-", dir=folder))
        (scratch / "guitar.wav").write_bytes(b"unfinished")
        unknown = folder / ".refinement-99999999"
        unknown.mkdir()
        (unknown / "notes").write_bytes(b"keep")
        link = folder / ".refinement-12345678"
        link.symlink_to(folder / "refined")
        recover_refinement_jobs(store)
        self.assertFalse(scratch.exists())
        self.assertEqual((unknown / "notes").read_bytes(), b"keep")
        self.assertTrue(link.is_symlink())
        self.assertEqual((link / "guitar.wav").read_bytes(), b"partial")

    def test_refinement_timeout_allows_slow_ten_minute_audio(self):
        from song2me.worker import REFINEMENT_TIMEOUT
        self.assertEqual(REFINEMENT_TIMEOUT, 60 * 60)

    def test_restart_recovers_refinement_published_before_database_update(self):
        from song2me.store import Store
        from song2me.worker import recover_refinement_jobs
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            folder = root / project
            (folder / "refined").mkdir(parents=True)
            for path in [folder / "other.wav", *(folder / "refined" / f"{stem}.wav" for stem in ("guitar", "piano", "other"))]:
                with wave.open(str(path), "wb") as target:
                    target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                    target.writeframes(bytes(40))
            self.assertTrue(store.enqueue_refinement(project))
            store.claim_refinement()
            recover_refinement_jobs(store)
            self.assertEqual(store.find_refinement(project)["status"], "ready")
            self.assertEqual(store.find(project)["status"], "ready")

    def test_refinement_publishes_all_three_stems_after_validation(self):
        from song2me.store import Store
        from song2me.worker import run_refinement_job
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            folder = root / project
            folder.mkdir()
            def wav(path):
                with wave.open(str(path), "wb") as target:
                    target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                    target.writeframes(bytes(40))
            wav(folder / "other.wav")
            self.assertTrue(store.enqueue_refinement(project))
            store.claim_refinement()
            def run(args, **kwargs):
                for stem in ("guitar", "piano", "other"):
                    wav(Path(args[-1]) / f"{stem}.wav")
                return SimpleNamespace(returncode=0)
            with patch("song2me.worker.subprocess.run", side_effect=run):
                run_refinement_job(store, project)
            self.assertEqual(store.find_refinement(project)["status"], "ready")
            self.assertEqual({p.name for p in (folder / "refined").iterdir()}, {"guitar.wav", "piano.wav", "other.wav"})
            self.assertTrue((folder / "other.wav").exists())

    def test_refinement_failure_keeps_original_stems_and_marks_job_failed(self):
        from song2me.store import Store
        from song2me.worker import run_refinement_job
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            folder = root / project
            folder.mkdir()
            with wave.open(str(folder / "other.wav"), "wb") as target:
                target.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
                target.writeframes(bytes(40))
            original = (folder / "other.wav").read_bytes()
            self.assertTrue(store.enqueue_refinement(project))
            self.assertEqual(store.claim_refinement(), project)
            with patch("song2me.worker.subprocess.run", return_value=SimpleNamespace(returncode=1)):
                run_refinement_job(store, project)
            self.assertEqual((folder / "other.wav").read_bytes(), original)
            self.assertEqual(store.find(project)["status"], "ready")
            self.assertEqual(store.find_refinement(project)["status"], "failed")

    def test_transcription_invalid_json_shape_marks_job_failed(self):
        from song2me.store import Store
        from song2me.worker import run_lyrics_job
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            project = store.reserve("test.wav")
            store.update(project, "ready")
            store.enqueue_lyrics(project)
            store.claim_lyrics()
            with patch("song2me.worker.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout="[]", stderr="")):
                run_lyrics_job(store, project)
            self.assertEqual(store.find_lyrics_job(project)["status"], "failed")

    def test_transcription_worker_saves_proposal_without_overwriting_lyrics(self):
        from song2me.store import Store
        from song2me.worker import run_lyrics_job
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("test.wav")
            store.update(project, "ready")
            store.save_lyrics(project, '{"words":[]}')
            store.enqueue_lyrics(project)
            self.assertEqual(store.claim_lyrics(), project)
            with patch("song2me.worker.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout='{"words": []}', stderr="")):
                run_lyrics_job(store, project)
            self.assertEqual(store.find_lyrics_job(project)["status"], "ready")
            self.assertEqual(store.find(project)["lyrics"], '{"words":[]}')

    def test_comparison_cleanup_preserves_original(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("original", "a_vocals.wav", "b_guitar.wav", "c_piano.wav", "progress", "progress.tmp"):
                (folder / name).touch()
            cleanup(folder)
            self.assertEqual({path.name for path in folder.iterdir()}, {"original"})

    def test_comparison_has_time_for_three_passes(self):
        self.assertEqual(job_timeout(16, "demucs"), 45 * 60)

    def test_timeouts_match_separation_mode(self):
        self.assertEqual(job_timeout(2), 4 * 60 * 60)
        self.assertEqual(job_timeout(4, "demucs"), 60 * 60)
        self.assertEqual(job_timeout(6), 15 * 60)
        self.assertEqual(job_timeout(2, "demucs"), 15 * 60)
        self.assertEqual(job_timeout(2, "melband"), 4 * 60 * 60)

    def test_restart_rejects_truncated_refinement_with_matching_headers(self):
        from song2me.store import Store
        from song2me.worker import recover_refinement_jobs
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            key = store.reserve("test.wav")
            store.update(key, "ready")
            folder = store.root / key
            (folder / "refined").mkdir(parents=True)
            for name in ("other", "refined/guitar", "refined/piano", "refined/other"):
                with wave.open(str(folder / f"{name}.wav"), "wb") as audio:
                    audio.setparams((2, 2, 44100, 0, "NONE", ""))
                    audio.writeframes(bytes(400))
            with (folder / "refined/guitar.wav").open("r+b") as output:
                output.truncate(100)
            store.enqueue_refinement(key)
            store.claim_refinement()
            recover_refinement_jobs(store)
            self.assertEqual(store.find_refinement(key)["status"], "failed")
            self.assertEqual(store.find(key)["status"], "ready")

    def test_successful_process_with_missing_outputs_cannot_publish(self):
        from song2me.store import Store
        from song2me.worker import run
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            key = store.reserve("test.wav")
            folder = store.root / key
            folder.mkdir()
            (folder / "original").write_bytes(b"original")
            store.update(key, "uploaded")
            store.enqueue(key, 4, "demucs")
            with (store.root / "worker.lock").open("w+b") as lock, \
                    patch("song2me.worker.subprocess.run", return_value=SimpleNamespace(returncode=0)), \
                    patch("song2me.worker.time.sleep", side_effect=StopIteration), self.assertRaises(StopIteration):
                run(store, lock)
            self.assertEqual(store.find(key)["status"], "failed")
            self.assertEqual((folder / "original").read_bytes(), b"original")
