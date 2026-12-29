import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from song2me.api import create_app
from song2me.auth import COOKIE, REMEMBERED, TEMPORARY


class SessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = create_app(self.root, "hasło", probe="test-probe")

    def client(self, app=None):
        return TestClient(app or self.app, base_url="https://testserver", headers={"X-Song2Me-Request": "1"})

    def login(self, client, remember=False):
        result = client.post("/api/auth/login", json={"password": "hasło", "remember": remember})
        self.assertEqual(result.status_code, 204)
        cookie = result.headers["set-cookie"]
        for flag in ["HttpOnly", "Secure", "SameSite=strict", "Path=/"]:
            self.assertIn(flag, cookie)
        self.assertNotIn("Domain=", cookie)
        self.assertEqual("Max-Age=" in cookie, remember)
        if remember:
            self.assertIn(f"Max-Age={REMEMBERED}", cookie)
        return client.cookies[COOKIE]

    def test_guest_and_probe(self):
        c = self.client()
        for path in ["/api/projects", "/api/projects/id/original", "/api/projects/id/piano-score",
                     "/api/auth/session", "/api/auth/sessions", "/api/health"]:
            result = c.get(path, auth=("song2me", "hasło"))
            self.assertEqual(result.status_code, 401)
            self.assertNotIn("www-authenticate", result.headers)
        probe = {"X-Song2Me-Probe": "test-probe"}
        self.assertEqual(c.get("/api/health", headers=probe).status_code, 200)
        self.assertEqual(c.get("/api/projects", headers=probe).status_code, 401)
        self.assertEqual(c.post("/api/auth/login", json={"password": "hasło"},
                                headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.login(c)
        c.headers.clear()
        self.assertEqual(c.delete("/api/auth/sessions").status_code, 403)

    def test_devices_and_logout(self):
        first, second = self.client(), self.client()
        token = self.login(first)
        self.login(second, True)
        response = first.get("/api/auth/sessions")
        self.assertNotIn(token, response.text)
        self.assertNotIn(second.cookies[COOKIE], response.text)
        self.assertNotIn("digest", response.text)
        items = response.json()
        self.assertEqual(len(items), 2)
        for row in items:
            self.assertEqual(row["expires"] - row["last_seen"], TEMPORARY if row["current"] else REMEMBERED)
        other = next(r["id"] for r in items if not r["current"])
        self.assertEqual(first.delete("/api/auth/sessions/" + other).status_code, 204)
        self.assertEqual(second.get("/api/projects").status_code, 401)
        self.login(second)
        self.assertEqual(first.delete("/api/auth/sessions").status_code, 204)
        self.assertNotIn(COOKIE, first.cookies)
        self.assertEqual(second.get("/api/projects").status_code, 401)
        token = self.login(first)
        self.assertEqual(first.post("/api/auth/logout").status_code, 204)
        self.assertNotIn(COOKIE, first.cookies)
        first.cookies.set(COOKIE, token)
        self.assertEqual(first.get("/api/projects").status_code, 401)

    def test_restart_expiry_and_password_change(self):
        c = self.client()
        token = self.login(c, True)
        self.assertNotIn(token.encode(), (self.root / "sessions.sqlite3").read_bytes())
        c = self.client(create_app(self.root, "hasło"))
        c.cookies.set(COOKIE, token)
        self.assertEqual(c.get("/api/auth/session").status_code, 200)
        with sqlite3.connect(self.root / "sessions.sqlite3") as db:
            db.execute("UPDATE sessions SET expires=0")
        self.assertEqual(c.get("/api/auth/session").status_code, 401)
        token = self.login(self.client(), True)
        c = self.client(create_app(self.root, "nowe"))
        c.cookies.set(COOKIE, token)
        self.assertEqual(c.get("/api/projects").status_code, 401)

    def test_throttle_and_redaction(self):
        c = self.client()
        self.assertNotIn("wrong", c.post("/api/auth/login", json={"password": ["wrong"]}).text)
        for _ in range(10):
            self.assertEqual(c.post("/api/auth/login", json={"password": "wrong"}).status_code, 401)
        limited = c.post("/api/auth/login", json={"password": "wrong"})
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited.headers["retry-after"]), 0)
