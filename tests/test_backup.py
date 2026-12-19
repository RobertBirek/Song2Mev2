import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from deploy import backup
from deploy.backup import file_hashes, snapshot, verify, verify_restore
from deploy.backup_s3 import copy_snapshot, read_verified
from song2me.store import Store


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

    def test_completed_audition_needs_both_synced_tracks_and_metadata(self):
        self.db.execute("UPDATE projects SET model='audition', status='uploaded', stem_count=4")
        self.db.commit()
        for variant in "ab":
            shutil.copyfile(self.folder / "vocals.wav", self.folder / f"audition-{variant}.wav")
        (self.folder / "audition.json").write_text('{"start":0,"frames":100,"similarity":null}')
        self.copy()
        self.assertEqual(verify(self.out), (1, 2))
        copied = self.out / self.folder.name
        (copied / "audition.json").write_text('{"start":0,"frames":99,"similarity":null}')
        with self.assertRaises(ValueError):
            verify(self.out)
        shutil.copyfile(self.folder / "audition.json", copied / "audition.json")
        (copied / "audition-b.wav").unlink()
        with self.assertRaises(ValueError):
            verify(self.out)

    def test_failed_audition_does_not_require_previews(self):
        self.db.execute("UPDATE projects SET model='audition', status='failed'")
        self.db.commit()
        self.copy()
        self.assertEqual(verify(self.out), (1, 0))

    def sandbox(self, restic):
        self.state = self.root.parent / "state"
        self.state.mkdir(mode=0o700)
        self.marker = self.state / "verified.json"
        self.repo = self.root.parent / "repo"
        self.repo.mkdir()
        self.addCleanup(os.umask, os.umask(0o077))
        self.enterContext(patch.multiple(backup, ROOT=self.root, REPO=self.repo,
                                         VERIFIED=self.marker, restic=restic))

    def test_separate_filesystems_reserve_space_independently(self):
        self.sandbox(lambda command, *args: "[]" if command == "snapshots" else self.fail(command))
        size = 512 * 1024**2
        with (self.folder / "sparse").open("wb") as stream:
            stream.truncate(size)
        reserve = 8 * 1024**3
        stat = Path.stat

        def separate(path, *args, **kwargs):
            result = stat(path, *args, **kwargs)
            if path == self.repo:
                return os.stat_result((result.st_mode, result.st_ino, result.st_dev + 1, *result[3:]))
            return result

        def free(path):
            return SimpleNamespace(free=repo_free if path == self.repo else stage_free)

        with patch.object(Path, "stat", separate), patch("shutil.disk_usage", free), \
                patch.object(backup, "snapshot", side_effect=AssertionError("no space to stage")) as stage:
            stage_free, repo_free = reserve + size - 1, reserve + 2 * size
            with self.assertRaisesRegex(OSError, "rezerwy"):
                backup.main()
            stage_free, repo_free = reserve + 2 * size, reserve + size - 1
            with self.assertRaisesRegex(OSError, "rezerwy"):
                backup.main()
            # One copy and scratch fit on each disk, two copies on one disk do not.
            stage_free = repo_free = reserve + size + 260 * 1024**2
            stage.side_effect = StopIteration
            with self.assertRaises(StopIteration):
                backup.main()
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=reserve + 2 * size - 1)):
            with self.assertRaisesRegex(OSError, "rezerwy"):
                backup.main()

    def test_pending_is_reclaimed_before_sizing_next_backup(self):
        stale = "1" * 64
        active = "2" * 64
        usage = SimpleNamespace(free=8 * 1024**3 + 1)

        def restic(command, *args):
            if command == "snapshots":
                return json.dumps([{"tags": ["song2me-pending"], "id": stale},
                                   {"tags": ["song2me-pending", "song2me"], "id": active}])
            if command == "forget":
                self.assertIn(stale, args)
                self.assertNotIn(active, args)
                usage.free = 10 * 1024**3
            else:
                self.assertEqual(command, "check")

        self.sandbox(restic)
        with patch("shutil.disk_usage", return_value=usage), \
                patch.object(backup, "snapshot", side_effect=StopIteration), self.assertRaises(StopIteration):
            backup.main()

    def test_block_and_restic_overhead_are_reserved_before_staging(self):
        self.sandbox(lambda command, *args: "[]" if command == "snapshots" else self.fail(command))
        for i in range(50):
            (self.folder / str(i)).mkdir()
            (self.folder / str(i) / "tiny").write_bytes(b"x")
        logical = sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())
        free = 8 * 1024**3 + 256 * 1024**2 + 2 * logical
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=free)), \
                patch.object(backup, "snapshot", side_effect=AssertionError("no space to stage")), \
                self.assertRaisesRegex(OSError, "rezerwy"):
            backup.main()

    def test_restore_cannot_publish_after_consuming_reserve(self):
        usage = SimpleNamespace(free=10 * 1024**3)

        def restic(command, *args, cwd=None):
            if command == "snapshots":
                return "[]"
            if command == "backup":
                shutil.copytree(cwd, self.out, dirs_exist_ok=True)
                return json.dumps({"snapshot_id": "a" * 64})
            if command == "restore":
                shutil.copytree(self.out, args[2])
                usage.free = 8 * 1024**3 - 1
                return
            self.fail(command)

        self.sandbox(restic)
        with patch("shutil.disk_usage", return_value=usage), self.assertRaisesRegex(OSError, "rezerwy"):
            backup.main()
        self.assertFalse(self.marker.exists())

    def test_interrupted_stage_removed_before_checking_space(self):
        self.sandbox(lambda *args, **kwargs: self.fail("unexpected backup"))
        work = self.state / "work"
        work.mkdir()
        (work / "projects").symlink_to(self.root)
        (work / "abandoned").write_bytes(b"partial")
        self.marker.write_text("keep")
        other = self.state / "tmp-other"
        other.mkdir()
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(OSError, "rezerwy"):
                backup.main()
        self.assertFalse(work.exists())
        self.assertEqual(self.marker.read_text(), "keep")
        self.assertTrue(other.is_dir())
        self.assertEqual((self.folder / "original").read_bytes(), b"music")

    def test_active_stage_is_not_cleaned_by_a_second_run(self):
        self.sandbox(lambda *args, **kwargs: self.fail("unexpected backup"))
        active = self.state / "work"
        active.mkdir()
        (active / "live").touch()
        lock = os.open(self.state, os.O_DIRECTORY)
        self.addCleanup(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=10 * 1024**3)):
            with self.assertRaises(BlockingIOError):
                backup.main()
        self.assertTrue((active / "live").exists())

    def test_top_level_work_symlink_cannot_redirect_cleanup(self):
        self.sandbox(lambda *args, **kwargs: self.fail("unexpected backup"))
        (self.state / "work").symlink_to(self.root)
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=10 * 1024**3)):
            with self.assertRaises(ValueError):
                backup.main()
        self.assertTrue((self.folder / "original").exists())

    @unittest.skipUnless(shutil.which("restic"), "requires Restic")
    def test_only_new_verified_snapshots_rotate_and_failed_attempts_cannot_reach_s3(self):
        temp = self.root.parent
        password = temp / "password"
        password.write_text("test-only")
        remote_repo = temp / "remote"
        s3_state = temp / "s3-state"
        s3_state.mkdir(mode=0o700)

        def run(repo, *args, cwd=None):
            return subprocess.check_output(
                ["restic", "--no-cache", "-p", password, "-r", repo, *args],
                cwd=cwd, text=True, env={"PATH": os.environ["PATH"], "HOME": str(temp),
                                         "TMPDIR": str(temp), "GOMAXPROCS": "2"})

        def remote(*args):
            return run(remote_repo, *args)

        # Day 2 ends with bad legacy snapshots. Day 3 has two failures and five successes.
        times = (f"2026-01-0{day} 12:00:0{i}" for day, count in ((1, 1), (2, 3), (3, 7))
                 for i in range(count))
        fault = None
        limits = []

        def local(command, *args, cwd=None):
            if command == "backup":
                args = ("--time", next(times), *args)
            if command == "forget" and "--prune" in args:
                # Only 2 MiB remain beyond the reserve and scratch margin.
                limit = args[args.index("--max-repack-size") + 1]
                multiplier = {"K": 1024, "M": 1024**2, "G": 1024**3}.get(limit[-1], 1)
                limits.append(int(limit.rstrip("KMG")) * multiplier)
            result = run(self.repo, command, *args, cwd=cwd)
            if command == "check" and fault == "check":
                raise subprocess.CalledProcessError(1, "check")
            if command == "restore" and fault == "restore":
                target = Path(args[args.index("--target") + 1])
                (target / self.folder.name / "original").write_bytes(b"changed")
            return result

        self.sandbox(local)
        free = 8 * 1024**3 + 258 * 1024**2
        self.enterContext(patch("shutil.disk_usage", return_value=SimpleNamespace(free=free)))
        local("init")
        self.copy()
        legacy = set()
        for _ in range(2):
            output = local("backup", "--json", "--tag", "song2me", ".", cwd=self.out)
            good = json.loads(output.splitlines()[-1])["snapshot_id"]
            legacy.add(good)
        backup.record_verified(good, file_hashes(self.out), 100, self.marker)
        old_marker = self.marker.read_bytes()
        # Older deployments tagged even unverified backups as song2me.
        (self.out / self.folder.name / "original").unlink()
        for _ in range(2):
            output = local("backup", "--json", "--tag", "song2me", ".", cwd=self.out)
            legacy.add(json.loads(output.splitlines()[-1])["snapshot_id"])
        fault = "check"
        with self.assertRaises(subprocess.CalledProcessError):
            backup.main()
        self.assertEqual(self.marker.read_bytes(), old_marker)
        fault = "restore"
        with self.assertRaisesRegex(ValueError, "różnią"):
            backup.main()
        self.assertEqual(self.marker.read_bytes(), old_marker)
        failed = json.loads(local("snapshots", "--json"))
        fault = None
        backup.main()
        published = json.loads(local("snapshots", "--json", "--tag", "song2me"))
        self.assertIn(good, {s["id"] for s in published})
        self.assertEqual(sum("song2me" in s["tags"] for s in failed), 4)
        self.assertLessEqual(len(failed), 5)
        record = read_verified(self.marker)
        current = next(s for s in published if s["id"] == record["id"])
        self.assertNotEqual(current["id"], current["original"])
        self.assertEqual(current["original"], record["original"])
        source = ("--from-repo", self.repo, "--from-password-file", password)
        remote("init", *source, "--copy-chunker-params")
        copy_snapshot(remote, source, record, s3_state, restore=True)
        copies = json.loads(remote("snapshots", "--json"))
        self.assertEqual([s["original"] for s in copies], [current["original"]])
        self.assertEqual((s3_state / "last-restore").read_text(), copies[0]["id"])
        new = [record["id"]]
        for _ in range(4):
            backup.main()
            new.append(read_verified(self.marker)["id"])
        remaining = json.loads(local("snapshots", "--json"))
        self.assertEqual({s["id"] for s in remaining if s["tags"] == ["song2me"]}, legacy)
        tags = {"song2me", "song2me-verified"}
        self.assertEqual(set(current["tags"]), tags)
        self.assertEqual(set(copies[0]["tags"]), tags)
        verified = {s["id"] for s in remaining if set(s["tags"]) == tags}
        self.assertTrue(set(new[-3:]) <= verified)
        # Restic can retain the oldest as a daily/weekly fallback, but not the second.
        self.assertNotIn(new[1], {s["id"] for s in remaining})
        self.assertLessEqual(max(limits), 2 * 1024**2)
