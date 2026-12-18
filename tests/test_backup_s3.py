import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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

    def test_expired_or_invalid_marker_cannot_select_another_snapshot(self):
        os.utime(self.marker, (1, 1))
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

    def test_only_successful_restore_updates_verification_date(self):
        def remote(command, *args):
            if command == "snapshots":
                return json.dumps([{"original": self.original, "id": self.remote_id}])
            if command == "restore":
                self.assertEqual(args[0], self.remote_id)
                self.assertIn("--verify", args)
                (Path(args[2]) / "original").write_bytes(b"synthetic")

        marker = self.root / "last-restore"
        with patch("deploy.backup_s3.shutil.disk_usage") as usage, patch("deploy.backup_s3.verify") as verify:
            usage.return_value.free = 10 * 1024**3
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
