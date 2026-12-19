import configparser
import fcntl
import json
import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from deploy import backup_s3
from deploy.backup import file_hashes, record_verified
from deploy.backup_s3 import copy_snapshot, credentials, read_verified


class BackupS3Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.marker = self.root / "verified.json"
        self.original = "a" * 64
        self.remote_id = "b" * 64
        record_verified(self.original, {Path("original"): bytes(32)}, 100, self.marker)
        self.record = read_verified(self.marker)
        usage = self.enterContext(patch("shutil.disk_usage"))
        usage.return_value.free = 10 * 1024**3
        self.usage = usage.return_value

    def test_expired_or_invalid_marker_cannot_select_another_snapshot(self):
        os.utime(self.marker, (1, 1))
        with self.assertRaises(ValueError):
            read_verified(self.marker)
        self.marker.write_text(json.dumps({**self.record, "original": "latest"}))
        with self.assertRaises(ValueError):
            read_verified(self.marker)
        self.marker.write_text(json.dumps({**self.record, "id": "latest"}))
        with self.assertRaises(ValueError):
            read_verified(self.marker)

    def test_uses_only_contabo_profile_and_ignores_environment_overrides(self):
        profile = self.root / "credentials"
        profile.write_text("[other]\naws_access_key_id=other\n")
        with self.assertRaises(ValueError):
            credentials(profile)
        profile.write_text("[contabo]\naws_access_key_id=test\naws_secret_access_key=test%key\n")
        with patch.dict(os.environ, {"RESTIC_REPOSITORY": "unrelated", "HTTPS_PROXY": "unrelated"}):
            env = credentials(profile)
        self.assertNotIn("RESTIC_REPOSITORY", env)
        self.assertNotIn("HTTPS_PROXY", env)
        self.assertEqual(env["AWS_SECRET_ACCESS_KEY"], "test%key")

    def test_requires_matching_original_id(self):
        remote = Mock(side_effect=["", json.dumps([{"original": "c" * 64, "id": self.remote_id}])])
        with self.assertRaisesRegex(ValueError, "jednoznacznie"):
            copy_snapshot(remote, (), self.record, self.root)
        remote.assert_any_call("copy", self.original)
        self.assertFalse((self.root / "last-restore").exists())

    def test_published_id_cannot_replace_the_original_id_in_s3(self):
        record = {**self.record, "original": "c" * 64}
        remote = Mock(side_effect=["", json.dumps([{"original": record["id"], "id": self.remote_id}]), ""])
        last = self.root / "last-restore"
        last.write_text("previous")
        with self.assertRaisesRegex(ValueError, "jednoznacznie"):
            copy_snapshot(remote, (), record, self.root)
        self.assertEqual(last.read_text(), "previous")

    def test_abandoned_restore_removed_even_when_next_run_skips_restore(self):
        work = self.root / "work"
        work.mkdir()
        (work / "partial").write_bytes(b"unfinished")
        (work / "link").symlink_to(self.marker)
        last = self.root / "last-restore"
        last.write_text("previous")
        remote = Mock(side_effect=["", json.dumps([{"original": self.original, "id": self.remote_id}]), ""])
        copy_snapshot(remote, (), self.record, self.root)
        self.assertFalse(work.exists())
        self.assertEqual(last.read_text(), "previous")
        self.assertEqual(read_verified(self.marker), self.record)

    def test_s3_reclaims_abandoned_space_before_checking_a_shared_disk(self):
        work = self.root / "work"
        work.mkdir()
        partial = work / "abandoned"
        partial.touch()
        profile, password, local = (self.root / name for name in ("profile", "password", "local"))
        for path in (profile, password, local):
            path.write_text(path.name)
            path.chmod(0o600)
        profile.write_text("[contabo]\naws_access_key_id=test\naws_secret_access_key=test\n")
        (self.root / "last-restore").write_text("previous")
        self.addCleanup(os.umask, os.umask(0o077))
        snapshots = json.dumps([{"original": self.original, "id": self.remote_id}])
        with patch.multiple(backup_s3, STATE=self.root, REPO=self.root, REMOTE=self.root / "remote",
                            VERIFIED=self.marker, PROFILE=profile, PASSWORD=password, LOCAL_PASSWORD=local), \
                patch("sys.argv", ["backup_s3"]), \
                patch("subprocess.check_output", side_effect=["", snapshots, ""]), \
                patch("shutil.disk_usage", side_effect=lambda path: Mock(free=0) if partial.exists() else self.usage):
            backup_s3.main()
        self.assertFalse(work.exists())

    def test_s3_scratch_must_keep_reserve_even_without_restore(self):
        (self.root / "last-restore").write_text("previous")
        self.usage.free = 8 * 1024**3 - 1
        with self.assertRaisesRegex(OSError, "rezerwy"):
            copy_snapshot(lambda *args: self.fail("no space for Restic"), (), self.record, self.root)

    def test_preflight_cleanup_skips_missing_or_locked_s3_state(self):
        state = self.root / "optional"
        self.addCleanup(os.umask, os.umask(0o077))
        with patch.multiple(backup_s3, STATE=state, PROFILE=self.root / "absent",
                            PASSWORD=self.root / "unused", LOCAL_PASSWORD=self.root / "unused"), \
                patch("sys.argv", ["backup_s3", "--cleanup"]), \
                patch("subprocess.check_output", side_effect=AssertionError("unexpected command")):
            backup_s3.main()
            self.assertFalse(state.exists())
            state.mkdir(mode=0o700)
            work = state / "work"
            work.mkdir()
            (work / "live").touch()
            unknown = state / "tmp-old"
            unknown.mkdir()
            lock = os.open(state, os.O_DIRECTORY)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                backup_s3.main()
                self.assertTrue((work / "live").exists())
            finally:
                os.close(lock)
            backup_s3.main()
            self.assertFalse(work.exists())
            self.assertTrue(unknown.exists())

    def test_local_unit_tolerates_only_the_s3_cleanup_failure(self):
        unit = configparser.ConfigParser(interpolation=None, strict=False)
        unit.read(Path(backup_s3.__file__).with_name("song2me-backup.service"))
        pre = shlex.split(unit["Service"]["ExecStartPre"])
        self.addCleanup(os.umask, os.umask(0o077))
        (self.root / "work").symlink_to(self.root)
        with patch.multiple(backup_s3, STATE=self.root, PROFILE=self.root / "unused",
                            PASSWORD=self.root / "unused", LOCAL_PASSWORD=self.root / "unused"), \
                patch("sys.argv", pre[pre.index("-m") + 1:]), self.assertRaisesRegex(ValueError, "katalog roboczy"):
            backup_s3.main()
        self.assertEqual(read_verified(self.marker), self.record)
        self.assertTrue(pre[0].startswith("-"), "systemd would abort the local backup")
        self.assertFalse(unit["Service"]["ExecStart"].startswith("-"))

    def test_s3_restore_cannot_confirm_after_consuming_reserve(self):
        source = self.root / "source"
        source.mkdir()
        (source / "original").write_bytes(b"test")
        record_verified(self.original, file_hashes(source), 4, self.marker)

        def remote(command, *args):
            if command == "snapshots":
                return json.dumps([{"original": self.original, "id": self.remote_id}])
            if command == "restore":
                (Path(args[2]) / "original").write_bytes(b"test")
                self.usage.free = 8 * 1024**3 - 1

        with patch("deploy.backup_s3.verify", return_value=(1, 2)), self.assertRaisesRegex(OSError, "rezerwy"):
            copy_snapshot(remote, (), read_verified(self.marker), self.root)
        self.assertFalse((self.root / "last-restore").exists())

    def test_s3_restore_must_leave_eight_gib_free(self):
        remote = Mock(side_effect=["", json.dumps([{"original": self.original, "id": self.remote_id}]), ""])
        self.usage.free = 8 * 1024**3 + 256 * 1024**2 + self.record["bytes"] - 1
        with self.assertRaisesRegex(OSError, "rezerwy"):
            copy_snapshot(remote, (), self.record, self.root)
        self.assertFalse((self.root / "last-restore").exists())

    def test_only_successful_restore_updates_verification_date(self):
        def remote(command, *args):
            if command == "snapshots":
                return json.dumps([{"original": self.original, "id": self.remote_id}])
            if command == "restore":
                self.assertEqual(args[0], self.remote_id)
                self.assertIn("--verify", args)
                (Path(args[2]) / "original").write_bytes(b"synthetic")

        marker = self.root / "last-restore"
        with patch("deploy.backup_s3.verify") as verify:
            with self.assertRaisesRegex(ValueError, "różnią"):
                copy_snapshot(remote, (), self.record, self.root)
            self.assertFalse(marker.exists())
            folder = self.root / "stage"
            folder.mkdir()
            (folder / "original").write_bytes(b"synthetic")
            record_verified(self.original, file_hashes(folder), 9, self.marker)
            verify.return_value = (1, 2)
            for _ in range(2):
                copy_snapshot(remote, (), read_verified(self.marker), self.root)
            verify.assert_called_once()
            self.assertEqual(marker.read_text(), self.remote_id)
            os.utime(marker, (1, 1))
            copy_snapshot(remote, (), read_verified(self.marker), self.root)
            self.assertEqual(verify.call_count, 2)
