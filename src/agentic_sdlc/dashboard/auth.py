"""Dashboard sign-in: local accounts, password hashes and browser sessions.

Accounts live outside every repo, in ~/.config/agentic-sdlc/dashboard-users.json (SDLC_DASHBOARD_USERS overrides
the path, e.g. for tests). Only salted PBKDF2-SHA256 hashes are stored. The first visit creates the first
account; after that, accounts sign in. A session is a random token in an HttpOnly, SameSite=Strict cookie.
A plain session lasts 12 hours, is kept in memory only (a restart signs it out) and its cookie ends with the
browser. "Remember me" makes it last 30 days, also across dashboard restarts: those sessions are saved next to
the accounts file (dashboard-sessions.json), as SHA-256 hashes of the token, never the token itself. Five wrong passwords lock sign-in for a minute.
Agents never use this API (they work through the `sdlc` CLI and files), so sign-in does not affect them.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

COOKIE = "sdlc_session"
SESSION_SECONDS = 12 * 3600
REMEMBER_SECONDS = 30 * 24 * 3600
ITERATIONS = 310_000
MAX_FAILS, LOCK_SECONDS = 5, 60
NAME_RE = re.compile(r"^[A-Za-z0-9][\w.@-]{1,39}$")


class AuthError(Exception):
    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


def users_file() -> Path:
    env = os.environ.get("SDLC_DASHBOARD_USERS")
    return Path(env) if env else Path.home() / ".config" / "agentic-sdlc" / "dashboard-users.json"


def sessions_file() -> Path:
    return users_file().with_name("dashboard-sessions.json")


def _key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _hash(password: str, salt: bytes, iterations: int = ITERATIONS) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()


class Auth:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sessions: dict[str, dict[str, Any]] = {}  # sha256(token) -> {user, expires, remember}
        self.fails: list[float] = []
        self._load_remembered()

    # ---- remembered sessions (survive restarts) ----
    def _load_remembered(self) -> None:
        try:
            saved = json.loads(sessions_file().read_text(encoding="utf-8")).get("sessions", {})
        except (OSError, ValueError):
            return
        now = time.time()
        for k, v in saved.items():
            if isinstance(v, dict) and v.get("expires", 0) > now and v.get("user"):
                self.sessions[k] = {"user": v["user"], "expires": v["expires"], "remember": True}

    def _save_remembered(self) -> None:
        now = time.time()
        keep = {k: {"user": v["user"], "expires": v["expires"]} for k, v in self.sessions.items()
                if v.get("remember") and v["expires"] > now}
        p = sessions_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"sessions": keep}, indent=2), encoding="utf-8")
        os.replace(tmp, p)

    # ---- accounts ----
    def _load(self) -> dict[str, Any]:
        p = users_file()
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"users": {}}

    def _save(self, data: dict[str, Any]) -> None:
        p = users_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, p)

    def setup_needed(self) -> bool:
        return not self._load()["users"]

    def create(self, username: str, password: str, first_only: bool = True) -> None:
        username = username.strip()
        if not NAME_RE.match(username):
            raise AuthError("User name: 2-40 letters, digits, '.', '_', '-' or '@'", 422)
        if len(password) < 8:
            raise AuthError("Password: at least 8 characters", 422)
        with self.lock:
            data = self._load()
            if first_only and data["users"]:
                raise AuthError("An account already exists: sign in instead", 409)
            if username.lower() in {u.lower() for u in data["users"]}:
                raise AuthError("That user name is taken", 409)
            salt = secrets.token_bytes(16)
            data["users"][username] = {"salt": salt.hex(), "hash": _hash(password, salt), "iterations": ITERATIONS,
                                       "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
            self._save(data)

    # ---- sign-in ----
    def _locked(self) -> int:
        now = time.time()
        self.fails = [t for t in self.fails if now - t < LOCK_SECONDS]
        return int(LOCK_SECONDS - (now - self.fails[0])) + 1 if len(self.fails) >= MAX_FAILS else 0

    def login(self, username: str, password: str, remember: bool = False) -> str:
        with self.lock:
            if wait := self._locked():
                raise AuthError(f"Too many wrong passwords: try again in {wait} s", 429)
            user = next(((n, u) for n, u in self._load()["users"].items() if n.lower() == username.strip().lower()), None)
            # hash even for an unknown user, so timing does not reveal which names exist
            salt = bytes.fromhex(user[1]["salt"]) if user else b"\0" * 16
            got = _hash(password, salt, user[1].get("iterations", ITERATIONS) if user else ITERATIONS)
            if not user or not hmac.compare_digest(got, user[1]["hash"]):
                self.fails.append(time.time())
                raise AuthError("Wrong user name or password")
            self.fails.clear()
            token = secrets.token_urlsafe(32)
            life = REMEMBER_SECONDS if remember else SESSION_SECONDS
            self.sessions[_key(token)] = {"user": user[0], "expires": time.time() + life, "remember": remember}
            if remember:
                self._save_remembered()
            return token

    def user(self, token: str | None) -> str | None:
        if not token:
            return None
        with self.lock:
            s = self.sessions.get(_key(token))
            if not s or s["expires"] < time.time():
                if self.sessions.pop(_key(token), None) and s and s.get("remember"):
                    self._save_remembered()
                return None
            return s["user"]

    def logout(self, token: str | None) -> None:
        with self.lock:
            s = self.sessions.pop(_key(token or ""), None)
            if s and s.get("remember"):
                self._save_remembered()
