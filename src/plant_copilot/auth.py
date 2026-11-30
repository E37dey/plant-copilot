"""Demo sign-in: users with a role and a PIN, server-side session tokens.

The role and the name of whoever approves come from the server session, never
from the client. Production would replace this with the company SSO (Entra ID /
OIDC); the rest of the code only asks `who(token)`.

Demo users live in data/users.json (PINs stored as SHA-256). They are test
credentials for this demo only.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time

from . import config

_sessions: dict[str, dict] = {}
_lock = threading.Lock()
SESSION_HOURS = 12


def _users() -> dict:
    return json.loads((config.ROOT / "data" / "users.json").read_text(encoding="utf-8"))["users"]


def list_users() -> list[dict]:
    return [{"id": k, "name": v["name"], "role": v["role"]} for k, v in _users().items()]


def login(user_id: str, pin: str) -> dict | None:
    u = _users().get(user_id)
    if not u or hashlib.sha256(("plant|" + pin).encode("utf-8")).hexdigest() != u["pin_sha256"]:
        return None
    tok = secrets.token_urlsafe(24)
    with _lock:
        _sessions[tok] = {"id": user_id, "name": u["name"], "role": u["role"], "exp": time.time() + SESSION_HOURS * 3600}
    return {"token": tok, "id": user_id, "name": u["name"], "role": u["role"]}


def who(token: str | None) -> dict:
    """The signed-in user for a bearer token, or an anonymous viewer."""
    if token and token.lower().startswith("bearer "):
        token = token[7:]
    s = _sessions.get(token or "")
    if s and s["exp"] > time.time():
        return s
    return {"id": None, "name": "אורח", "role": "viewer"}


def logout(token: str | None) -> None:
    if token and token.lower().startswith("bearer "):
        token = token[7:]
    _sessions.pop(token or "", None)
