import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from session_client import signed_in

from song2me.api import create_app
from song2me.store import Store


class ProjectListTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root)
        self.projects = []
        for i in range(5):
            project = self.store.reserve(f"song-{i}.wav")
            (self.root / project).mkdir()
            self.store.update(project, "ready")
            self.projects.append(project)
        self.client = self.enterContext(signed_in(create_app(self.root, "test"), "test"))

    def listing(self):
        response = self.client.get("/api/projects")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_one_sqlite_read_for_full_library_including_refinements(self):
        failed, running, queued, _, _ = self.projects
        for project in self.projects[:3]:
            self.assertTrue(self.store.enqueue_refinement(project))
        self.assertEqual(self.store.claim_refinement(), failed)
        self.store.finish_refinement(failed, "failed", "przerwano")
        self.assertEqual(self.store.claim_refinement(), running)
        statements = []
        opened = []
        session_queries = []
        connect = sqlite3.connect

        def trace(*args, **kwargs):
            db = connect(*args, **kwargs)
            if Path(args[0]).name == "sessions.sqlite3":
                db.set_trace_callback(session_queries.append)
                return db
            db.set_trace_callback(statements.append)
            opened.append(db)
            return db

        with patch("sqlite3.connect", trace):
            rows = self.listing()
        self.assertEqual([row["id"] for row in rows], self.projects[::-1])
        self.assertEqual([row["refinement"]["status"] for row in rows],
                         ["none", "none", "queued", "running", "failed"])
        self.assertEqual(rows[-1]["refinement"], {"status": "failed", "error": "przerwano", "progress": None})
        self.assertEqual(rows[0]["refinement"], {"status": "none", "error": None})
        self.assertIsNone(rows[-1]["error"])
        self.assertEqual(rows[2]["id"], queued)
        self.assertEqual(set(rows[0]), set(self.store.find(failed).keys()) |
                         {"refinement", "separation_progress", "audition", "has_cover", "progress"})
        self.assertEqual(sum(q.startswith("SELECT") for q in session_queries), 1)
        self.assertEqual(len(opened), 1)
        self.assertEqual(len([s for s in statements if s.strip().upper().startswith("SELECT")]), 1)

    def test_refresh_reads_live_progress_and_excludes_incomplete_uploads(self):
        first, second, third, *visible = self.projects
        self.store.update(first, "uploading")
        self.store.update(second, "deleting")
        self.assertTrue(self.store.enqueue_refinement(third))
        self.assertEqual(self.store.claim_refinement(), third)
        progress = self.root / third / "refinement-progress.json"
        for percent in (12, 72):
            progress.write_text(json.dumps({"started_at": time.time() - 3, "percent": percent}))
            rows = self.listing()
            self.assertEqual([row["id"] for row in rows], visible[::-1] + [third])
            self.assertEqual(rows[-1]["refinement"]["progress"]["percent"], percent)
        self.store.finish_refinement(third, "ready")
        self.assertEqual(self.listing()[-1]["refinement"], {"status": "ready", "error": None, "progress": None})
