"""Private, single-owner browser sessions kept outside project snapshots."""
import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

COOKIE = "__Host-song2me"
TEMPORARY = 12 * 3600
REMEMBERED = 90 * 86400
PUBLIC = {"/manifest.webmanifest", "/sw.js", "/offline.html", "/song-192.png", "/song-512.png",
          "/Lato-Regular.ttf", "/verovio-LICENSE.txt", "/Lato-LICENSE.txt"}


def digest(token):
    return hashlib.sha256(token.encode()).digest()


class Sessions:
    def __init__(self, root: Path, password: str):
        self.path = root / "sessions.sqlite3"
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        self.password = password.encode()
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, digest BLOB UNIQUE NOT NULL, agent TEXT NOT NULL,
                expires INTEGER NOT NULL, last_seen INTEGER NOT NULL)""")
            db.execute("CREATE TABLE IF NOT EXISTS failures (at INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS credential (salt BLOB, verifier BLOB)")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT salt, verifier FROM credential").fetchone()
            salt = row["salt"] if row else secrets.token_bytes(16)
            verifier = hashlib.pbkdf2_hmac("sha256", self.password, salt, 600000)
            if not row or not secrets.compare_digest(verifier, row["verifier"]):
                db.execute("DELETE FROM sessions")
                db.execute("DELETE FROM credential")
                db.execute("INSERT INTO credential VALUES (?,?)", (salt, verifier))

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def check(self):
        with self.db() as db:
            db.execute("SELECT id FROM sessions LIMIT 1").fetchone()

    def lookup(self, token):
        if not token or len(token) != 43:
            return None
        now = int(time.time())
        with self.db() as db:
            row = db.execute("SELECT id, expires, last_seen FROM sessions WHERE digest=? AND expires>?",
                             (digest(token), now)).fetchone()
            if row and row["last_seen"] < now - 60:
                db.execute("UPDATE sessions SET last_seen=? WHERE id=?", (now, row["id"]))
            return row

    def login(self, password, remember, agent, previous):
        now = int(time.time())
        with self.db() as db:
            # Single account behind a shared proxy. Do not rely on client-supplied IP headers.
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM failures WHERE at<=?", (now - 60,))
            failures, first = db.execute("SELECT count(*), min(at) FROM failures").fetchone()
            if failures >= 10:
                raise HTTPException(429, "Zbyt wiele prób.", headers={"Retry-After": str(first + 60 - now)})
            if not secrets.compare_digest(password.encode(), self.password):
                db.execute("INSERT INTO failures VALUES (?)", (now,))
                return None
            db.execute("DELETE FROM failures")
            db.execute("DELETE FROM sessions WHERE expires<=? OR digest=?", (now, digest(previous)))
            token = secrets.token_urlsafe(32)
            ttl = REMEMBERED if remember else TEMPORARY
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                       (secrets.token_hex(16), digest(token), agent[:512], now + ttl, now))
            return token


def install_auth(app: FastAPI, root: Path, password: str, static: Path | None, probe: str | None):
    sessions = Sessions(root, password)

    @app.middleware("http")
    async def private_access(request: Request, call_next):
        path = request.scope["path"]
        read = request.method in ("GET", "HEAD")
        public = read and (path in PUBLIC or path.startswith("/assets/"))
        login = request.method == "POST" and path == "/api/auth/login"
        health = (read and path == "/api/health" and probe and secrets.compare_digest(
            request.headers.get("x-song2me-probe", "").encode(), probe.encode()))
        session = None
        if health:
            await run_in_threadpool(sessions.check)
        if not public and not health and not login:
            session = await run_in_threadpool(sessions.lookup, request.cookies.get(COOKIE))
        request.state.session = session
        if read and static and path in ("/", "/index.html"):
            # Only the public shell is shared. Never embed credentials or project data.
            shell = await run_in_threadpool((static / "index.html").read_text, encoding="utf-8")
            flag = "active" if session else "login"
            response = HTMLResponse(shell.replace("<head>", f'<head><meta name="song2me-session" content="{flag}">'))
        elif not (public or health or login or session):
            response = JSONResponse({"detail": "Zaloguj się do Song2Me."}, status_code=401)
        elif not read and (request.headers.get("x-song2me-request") != "1" or
                           request.headers.get("sec-fetch-site", "same-origin") != "same-origin"):
            response = JSONResponse({"detail": "Niedozwolone żądanie."}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.post("/api/auth/login", status_code=204)
    async def sign_in(request: Request, response: Response):
        # Bound unauthenticated bodies and never echo a password in validation errors.
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 8192:
                raise HTTPException(413, "Za długie żądanie.")
            body.extend(part)
        try:
            data = json.loads(body)
            password = data["password"]
            remember = data.get("remember", False)
            if not isinstance(password, str) or not isinstance(remember, bool):
                raise ValueError
            password.encode()
        except (ValueError, KeyError, TypeError, RecursionError):
            raise HTTPException(400, "Sprawdź dane logowania.") from None
        token = await run_in_threadpool(sessions.login, password, remember, request.headers.get("user-agent", ""),
                                        request.cookies.get(COOKIE, ""))
        if not token:
            raise HTTPException(401, "Nieprawidłowe hasło.")
        response.set_cookie(COOKIE, token, max_age=REMEMBERED if remember else None, path="/",
                            httponly=True, secure=True, samesite="strict")

    @app.get("/api/auth/session")
    def current(request: Request):
        return {"expires": request.state.session["expires"]}

    @app.get("/api/auth/sessions")
    def devices(request: Request):
        with sessions.db() as db:
            return [dict(row) | {"current": row["id"] == request.state.session["id"]}
                    for row in db.execute("""SELECT id,agent,expires,last_seen FROM sessions
                        WHERE expires>? ORDER BY last_seen DESC""", (int(time.time()),))]

    def forget(response):
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        with sessions.db() as db:
            db.execute("DELETE FROM sessions WHERE id=?", (request.state.session["id"],))
        forget(response)

    @app.delete("/api/auth/sessions/{identifier}", status_code=204)
    def revoke(identifier: str, request: Request, response: Response):
        with sessions.db() as db:
            db.execute("DELETE FROM sessions WHERE id=?", (identifier,))
        if identifier == request.state.session["id"]:
            forget(response)

    @app.delete("/api/auth/sessions", status_code=204)
    def revoke_all(response: Response):
        with sessions.db() as db:
            db.execute("DELETE FROM sessions")
        forget(response)
