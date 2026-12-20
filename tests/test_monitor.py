import io
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from deploy import monitor
from song2me.store import Store


class MonitorTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(root / "projects")
        self.local = root / "backup" / "verified.json"
        self.remote = root / "s3" / "last-restore"
        self.history = root / "queue.json"
        self.paths = (self.store.root, root / "repo", self.local.parent, self.remote.parent)
        for path in self.paths:
            path.mkdir(exist_ok=True)
        self.enterContext(patch.multiple(monitor, ROOT=self.store.root, REPO=root / "repo",
                                         VERIFIED=self.local, LAST_RESTORE=self.remote, HISTORY=self.history))
        self.record = {"id": "a" * 64, "sha256": "b" * 64, "original": "c" * 64, "bytes": 4096}
        self.local.write_text(json.dumps(self.record))
        self.remote.write_text("d" * 64)
        self.now = 1800000000
        self.age(self.local, 3600)
        self.age(self.remote, 86400)
        self.enterContext(patch("time.time", return_value=self.now))
        self.clock = self.enterContext(patch("time.monotonic", return_value=2000))
        self.free = {path: 8 * 1024**3 for path in self.paths}
        self.enterContext(patch("shutil.disk_usage", side_effect=lambda path: SimpleNamespace(free=self.free[path])))

        self.containers = ["api|running|healthy", "worker|running|healthy"]
        service = "LoadState=loaded\nActiveState=inactive\nResult=success\nNRestarts=0\n"
        self.units = {
            "song2me-backup.timer": "LoadState=loaded\nActiveState=active\nResult=success\n",
            "song2me-backup.service": service + "StartLimitBurst=4\nOnSuccess=song2me-s3.service\n",
            "song2me-s3.service": service + "StartLimitBurst=3\n",
        }
        self.enterContext(patch("sys.argv", ["monitor"]))
        self.enterContext(patch("subprocess.run", side_effect=self.command))

    def age(self, path, seconds):
        os.utime(path, (self.now - seconds,) * 2)

    def command(self, args, *, timeout, env, check, **kwargs):
        self.assertTrue(check)
        self.assertTrue(0 < timeout <= 10)
        self.assertNotIn("DOCKER_HOST", env)
        self.assertNotIn("DOCKER_CONTEXT", env)
        if args[0] == "/usr/bin/docker":
            self.assertEqual(args[1], "compose")
            self.assertIn("ps", args)
            self.assertIn("--all", args)
            self.assertIn("song2me", args)
            self.assertEqual(args[args.index("--env-file") + 1], "/dev/null")
            result = "\n".join(self.containers)
        else:
            self.assertEqual(list(args[:2]), ["/usr/bin/systemctl", "show"])
            result = self.units[args[-1]]
            if isinstance(result, str):
                requested = args[2].removeprefix("--property=").split(",")
                result = "\n".join(line for line in result.splitlines() if line.partition("=")[0] in requested)
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(args, 0, stdout=result, stderr="private")

    def observe(self, code=0, reason="OK", *, minutes=0):
        self.clock.return_value += minutes * 60
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            actual = monitor.main()
        log = output.getvalue()
        self.assertNotIn("private", log)
        self.assertNotIn(self.record["id"], log)
        self.assertNotIn("d" * 64, log)
        self.assertEqual(actual, code, log)
        self.assertIn(reason, log)
        return log

    def test_idle_healthy_system_with_eight_gib_reserve(self):
        with patch.dict(os.environ, DOCKER_HOST="private", DOCKER_CONTEXT="private"):
            self.observe()

    def test_stopped_unhealthy_missing_and_duplicate_containers(self):
        api, worker = self.containers
        for rows, reason in [
            (["api|exited|", worker], "api"),
            (["api|running|unhealthy", worker], "api"),
            ([api, "worker|paused|healthy"], "worker"),
            ([api, "worker|running|unhealthy"], "worker"),
            ([api], "worker"),
            ([api, worker, worker], "worker"),
            (["private"], "Compose"),
        ]:
            with self.subTest(rows=rows):
                self.containers = rows
                self.observe(1, reason)

    def test_timeout_and_other_failures_do_not_hide_independent_alarms(self):
        self.units["song2me-backup.timer"] = subprocess.TimeoutExpired("private", 5)
        self.units["song2me-s3.service"] = subprocess.CalledProcessError(1, "private", stderr="private")
        self.containers = ["api|dead|", "worker|running|healthy"]
        log = self.observe(1, "api")
        self.assertIn("song2me-backup.timer", log)
        self.assertIn("song2me-s3.service", log)

    def test_external_parameters_are_rejected_without_printing_them(self):
        with patch("sys.argv", ["monitor", "private"]):
            self.observe(2, "parametr")
        self.assertFalse(self.history.exists())

    def test_low_space_on_any_data_or_backup_filesystem(self):
        for path in self.paths:
            with self.subTest(path=path):
                self.free[path] -= 1
                self.observe(1, "8 GiB")
                self.free[path] += 1

    def test_missing_unit_inactive_timer_broken_link_and_failed_services(self):
        for unit, status in [
            ("song2me-backup.timer", "LoadState=loaded\nActiveState=inactive\nResult=success"),
            ("song2me-backup.service", "LoadState=loaded\nActiveState=inactive\nResult=success"),
            ("song2me-s3.service", "LoadState=not-found\nActiveState=inactive\nResult=success"),
            ("song2me-backup.service", "LoadState=loaded\nActiveState=failed\nResult=exit-code\n"
                                       "OnSuccess=song2me-s3.service"),
            ("song2me-s3.service", "LoadState=loaded\nActiveState=failed\nResult=exit-code"),
            ("song2me-s3.service", "LoadState=loaded\nActiveState=inactive\nResult=exit-code"),
        ]:
            with self.subTest(unit=unit, status=status), patch.dict(self.units, {unit: status}):
                self.observe(1, unit)

    def test_normal_execution_and_retry_allow_time_for_both_backups(self):
        self.age(self.local, 29 * 3600)
        self.age(self.remote, 8 * 86400 + 10 * 3600)
        self.units["song2me-backup.service"] = self.units["song2me-backup.service"].replace("inactive", "activating")
        self.units["song2me-s3.service"] = self.units["song2me-s3.service"].replace(
            "inactive", "activating").replace("success", "exit-code")
        self.observe()

    def test_repeated_timeouts_exceed_retry_budget_even_with_fresh_markers(self):
        for unit, attempts in (("song2me-s3.service", 3), ("song2me-backup.service", 4)):
            for state in ("activating", "deactivating"):
                with self.subTest(unit=unit, state=state), patch.dict(self.units):
                    status = self.units[unit].replace("inactive", state).replace("success", "timeout")
                    for restarts in range(attempts):
                        self.units[unit] = status.replace("NRestarts=0", f"NRestarts={restarts}")
                        self.observe()
                    self.units[unit] = status.replace("NRestarts=0", f"NRestarts={attempts}")
                    self.assertIn("ponowień", self.observe(1, unit))
                    restarting = status.replace("Result=timeout", "Result=success")
                    self.units[unit] = restarting.replace("NRestarts=0", f"NRestarts={attempts + 1}")
                    self.assertIn("ponowień", self.observe(1, unit))

    def test_unavailable_or_invalid_retry_counters_cannot_confirm_a_healthy_retry(self):
        unit = "song2me-s3.service"
        status = self.units[unit].replace("inactive", "activating")
        for field in ("NRestarts=0", "StartLimitBurst=3"):
            for value in ("", "private", "-1"):
                with self.subTest(field=field, value=value):
                    self.units[unit] = status.replace(field, field.partition("=")[0] + "=" + value)
                    self.observe(1, unit)

    def test_missing_expired_and_future_markers(self):
        for path, limit in [(self.local, 30 * 3600), (self.remote, 8 * 86400 + 12 * 3600)]:
            with self.subTest(marker=path):
                original = path.read_bytes()
                for age in (limit + 1, -60):
                    self.age(path, age)
                    self.observe(1, path.name)
                path.unlink()
                self.observe(1, path.name)
                path.write_bytes(original)
                self.age(path, 0)
                self.observe()

    def test_invalid_confirmation_is_never_logged_or_accepted(self):
        for record in ([], {**self.record, "id": "private"}, {**self.record, "sha256": "x" * 64},
                       {**self.record, "original": None}, {**self.record, "bytes": 0}, {**self.record, "bytes": True}):
            with self.subTest(record=record):
                self.local.write_text(json.dumps(record))
                self.age(self.local, 0)
                self.observe(1, "verified.json")
        self.local.write_text("private")
        self.age(self.local, 0)
        self.observe(1, "verified.json")
        self.local.write_text(json.dumps({key: value for key, value in self.record.items() if key != "original"}))
        self.age(self.local, 0)
        self.observe()
        self.remote.write_text("private")
        self.age(self.remote, 0)
        self.observe(1, "last-restore")
        self.remote.unlink()
        other = self.remote.with_name("another")
        other.write_text("d" * 64)
        self.age(other, 0)
        self.remote.symlink_to(other)
        self.observe(1, "last-restore")

    def test_idle_queue_alarm_uses_observations_instead_of_project_creation(self):
        project = self.store.reserve("private.wav")
        with self.store.connection() as db:
            db.execute("UPDATE projects SET status='failed', created='2001-01-01 00:00:00', error='private'")
        self.assertIn("failed=1", self.observe())
        self.assertTrue(self.store.enqueue(project, 4))
        self.assertIn("queued=1", self.observe(minutes=5))
        self.observe(minutes=5)
        self.observe(minutes=5)
        self.observe(1, "kolejka", minutes=5)
        self.assertEqual(self.store.claim(), project)
        self.assertIn("running=1", self.observe(minutes=5))
        for value in (project, "private"):
            self.assertNotIn(value, self.history.read_text())

    def test_gaps_and_replacing_a_waiting_job_reset_the_observed_wait(self):
        first = self.store.reserve("private.wav")
        self.store.update(first, "queued")
        self.observe()
        self.observe(minutes=45)
        self.observe(minutes=5)
        self.observe(minutes=5)
        self.store.update(first, "ready")
        self.assertTrue(self.store.enqueue_harmony(first))
        self.observe(minutes=5)
        self.observe(minutes=5)
        self.observe(minutes=5)
        self.observe(1, "kolejka", minutes=5)

    def test_queued_work_behind_long_karaoke_is_normal_until_worker_deadline_and_grace(self):
        active = self.store.reserve("private.wav")
        self.store.update(active, "uploaded")
        self.assertTrue(self.store.enqueue(active, 2))
        self.assertEqual(self.store.claim(), active)
        waiting = self.store.reserve("private.wav")
        self.store.update(waiting, "ready")
        self.assertTrue(self.store.enqueue_refinement(waiting))
        self.assertTrue(self.store.enqueue_lyrics(waiting))
        log = self.observe()
        self.assertIn("running=1", log)
        self.assertIn("queued=2", log)
        for _ in range(50):
            self.observe(minutes=5)
        self.observe(1, "running", minutes=5)
        self.store.update(active, "ready")
        self.observe(minutes=5)

    def test_two_running_jobs_in_different_tables_are_an_alarm(self):
        project = self.store.reserve("private.wav")
        self.store.update(project, "ready")
        with self.store.connection() as db:
            db.execute("INSERT INTO lyrics_jobs(project,status) VALUES (?, 'running')", (project,))
            db.execute("INSERT INTO harmony_jobs(project,status) VALUES (?, 'running')", (project,))
        self.observe(1, "running=2")

    def test_new_failure_is_reported_once_even_when_total_does_not_change(self):
        project = self.store.reserve("private.wav")
        self.observe()
        self.store.update(project, "failed", "private")
        log = self.observe(1, "nowe błędy", minutes=5)
        self.assertNotIn(project, log)
        self.assertIn("failed=1", self.observe(minutes=5))
        self.store.update(project, "ready")
        for table in ("lyrics_jobs", "refinement_jobs", "harmony_jobs"):
            with self.subTest(table=table):
                with self.store.connection() as db:
                    db.execute(f"INSERT INTO {table}(project,status,error) VALUES (?, 'failed','private')", (project,))
                self.observe(1, "nowe błędy", minutes=5)
                self.assertIn("failed=1", self.observe(minutes=5))
                with self.store.connection() as db:
                    db.execute(f"UPDATE {table} SET status='ready'")

    def test_committed_wal_is_visible_and_idle_database_is_untouched(self):
        database = self.store.root / "projects.sqlite3"
        original = database.read_bytes()
        self.observe()
        self.assertEqual(database.read_bytes(), original)
        self.assertEqual(list(self.store.root.iterdir()), [database])
        with self.store.connection() as db:
            db.execute("INSERT INTO projects(id,name,status) VALUES ('private-id','private','queued')")
            db.commit()
            self.assertTrue(database.with_suffix(".sqlite3-wal").exists())
            self.assertIn("queued=1", self.observe(minutes=5))
            self.assertEqual(db.execute("SELECT status FROM projects").fetchall()[0][0], "queued")

    def test_wal_appearing_during_idle_read_invalidates_the_first_sample(self):
        connect = sqlite3.connect
        writers = []

        def concurrent_write(*args, **kwargs):
            if not writers:
                db = connect(self.store.root / "projects.sqlite3")
                self.addCleanup(db.close)
                writers.append(db)
                db.execute("INSERT INTO projects(id,name,status) VALUES ('private-id','private','queued')")
                db.commit()
            return connect(*args, **kwargs)

        with patch("sqlite3.connect", side_effect=concurrent_write):
            self.assertIn("queued=1", self.observe())

    def test_shm_appearing_100_ms_after_wal_allows_reading_the_commit(self):
        (self.store.root / "projects.sqlite3-wal").touch()
        shm = self.store.root / "projects.sqlite3-shm"
        elapsed = 0
        with self.store.connection() as writer:
            def advance(seconds):
                nonlocal elapsed
                elapsed += seconds
                self.clock.return_value += seconds
                if elapsed >= 0.1 and not shm.exists():
                    writer.execute("INSERT INTO projects(id,name,status) VALUES ('private-id','private','queued')")
                    writer.commit()

            with patch("time.sleep", side_effect=advance):
                self.assertIn("queued=1", self.observe())

    def test_persistent_missing_shm_raises_an_alarm_without_creating_it(self):
        wal = self.store.root / "projects.sqlite3-wal"
        wal.touch()
        elapsed = 0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds
            self.clock.return_value += seconds
            self.assertLessEqual(elapsed, 0.2)

        with patch("time.sleep", side_effect=advance):
            self.observe(1, "SQLite")
        self.assertTrue(wal.exists())
        self.assertFalse((self.store.root / "projects.sqlite3-shm").exists())

    def test_missing_or_corrupt_database_is_not_created_or_repaired(self):
        database = self.store.root / "projects.sqlite3"
        database.unlink()
        self.observe(1, "SQLite")
        self.assertFalse(database.exists())
        database.write_bytes(b"private")
        self.observe(1, "SQLite")
        self.assertEqual(database.read_bytes(), b"private")

    def test_corrupt_monitor_history_reports_an_error_and_establishes_a_new_baseline(self):
        self.history.write_text('{"at":"private"}')
        self.observe(1, "histori")
        self.observe(minutes=5)

    def test_stale_temporary_link_cannot_redirect_history_writes(self):
        self.history.with_suffix(".tmp").symlink_to(self.local)
        self.observe()
        self.assertEqual(json.loads(self.local.read_text()), self.record)
        self.assertFalse(self.history.is_symlink())

    def test_history_does_not_follow_links_even_to_a_valid_baseline(self):
        other = self.history.with_name("another")
        other.write_text('{"at":1700,"seen":{}}')
        self.history.symlink_to(other)
        self.observe(1, "histori")
