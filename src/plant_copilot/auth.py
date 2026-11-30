"""Demo sign-in: users with a role and a PIN, signed session tokens.

The role and the name of whoever approves come from the server, never from the
client. What is done here, and what production would change:

  PINs        PBKDF2-SHA256, 200k rounds, per-user salt (data/users.json)
              -> production: the company SSO (Entra ID / Keycloak over OIDC); this
                 module's only contract with the rest of the code is who(token)
  tokens      HMAC-SHA256 signed, 12 h expiry, survive a server restart;
              logout revokes the token id. The key is data/session_secret (git-ignored)
              or PLANT_SESSION_SECRET -> production: short JWTs checked against the IdP keys
  brute force 5 wrong PINs for a user locks it for 5 minutes, and the login is audited
              -> production: the IdP's lockout and MFA
  transport   plain HTTP on 127.0.0.1 -> production: TLS at the reverse proxy
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from . import config

SESSION_HOURS = 12
MAX_FAILS, LOCK_SECONDS = 5, 300
_lock = threading.Lock()
_revoked: set[str] = set()
_fails: dict[str, list[float]] = {}


def _secret() -> bytes:
    env = os.environ.get("PLANT_SESSION_SECRET")
    if env:
        return env.encode()
    p = Path(config.DATA_DIR) / "session_secret"
    with _lock:
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(secrets.token_hex(32), encoding="utf-8")
        return p.read_text(encoding="utf-8").strip().encode()


def hash_pin(pin: str, salt: str | None = None, rounds: int = 200_000) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(salt), rounds)
    return f"pbkdf2_sha256${rounds}${salt}${dk.hex()}"


def _check_pin(pin: str, stored: str) -> bool:
    try:
        _, rounds, salt, want = stored.split("$")
    except ValueError:
        return False
    got = hash_pin(pin, salt, int(rounds)).split("$")[3]
    return hmac.compare_digest(got, want)


def _users() -> dict:
    return json.loads((config.ROOT / "data" / "users.json").read_text(encoding="utf-8"))["users"]


def list_users() -> list[dict]:
    return [{"id": k, "name": v["name"], "role": v["role"]} for k, v in _users().items()]


def locked(user_id: str) -> int:
    """Seconds left on a lockout, 0 when the user may try."""
    now = time.time()
    recent = [t for t in _fails.get(user_id, []) if now - t < LOCK_SECONDS]
    _fails[user_id] = recent
    return int(LOCK_SECONDS - (now - recent[0])) if len(recent) >= MAX_FAILS else 0


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(payload: dict) -> str:
    body = _b64(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    sig = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def login(user_id: str, pin: str) -> dict | None:
    """A signed token, None for a wrong user or PIN. Raises PermissionError while locked out."""
    wait = locked(user_id)
    if wait:
        raise PermissionError(f"יותר מדי ניסיונות. נסה שוב בעוד {wait // 60 + 1} דקות.")
    u = _users().get(user_id)
    if not u or not _check_pin(pin, u.get("pin_hash", "")):
        _fails.setdefault(user_id, []).append(time.time())
        return None
    _fails.pop(user_id, None)
    tok = _sign({"id": user_id, "name": u["name"], "role": u["role"], "jti": secrets.token_hex(8),
                 "exp": int(time.time() + SESSION_HOURS * 3600)})
    return {"token": tok, "id": user_id, "name": u["name"], "role": u["role"]}


ANON = {"id": None, "name": "אורח", "role": "viewer"}


def who(token: str | None) -> dict:
    """The signed-in user for a bearer token, or an anonymous viewer."""
    if token and token.lower().startswith("bearer "):
        token = token[7:]
    if not token or "." not in token:
        return dict(ANON)
    body, sig = token.rsplit(".", 1)
    want = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, want):
        return dict(ANON)
    try:
        p = json.loads(_unb64(body))
    except Exception:
        return dict(ANON)
    if p.get("exp", 0) < time.time() or p.get("jti") in _revoked:
        return dict(ANON)
    user = _users().get(p["id"])
    if not user or user["role"] != p["role"]:  # role changed or user removed since the token was issued
        return dict(ANON)
    return {"id": p["id"], "name": p["name"], "role": p["role"]}


def logout(token: str | None) -> None:
    if token and token.lower().startswith("bearer "):
        token = token[7:]
    try:
        _revoked.add(json.loads(_unb64(token.rsplit(".", 1)[0]))["jti"])
    except Exception:
        pass
