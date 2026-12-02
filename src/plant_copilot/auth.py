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
  SSO         optional, off by default: identity from an authenticating reverse proxy,
              see sso.py. The web middleware puts the proxy identity in a context variable
              for the length of one request; who() returns it before looking at the token.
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
from contextvars import ContextVar
from pathlib import Path

from . import config, sso

# The person the reverse proxy vouched for, for the current request only (set by web.py's middleware).
_sso_identity: ContextVar[dict | None] = ContextVar("plant_sso_identity", default=None)


def set_request_identity(ident: dict | None):
    return _sso_identity.set(ident)


def reset_request_identity(tok) -> None:
    _sso_identity.reset(tok)

SESSION_HOURS = 12
MAX_FAILS, LOCK_SECONDS = 5, 300
_lock = threading.Lock()
_revoked: dict[str, float] = {}  # token id -> its expiry; loaded from disk on first use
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


def demo_users_in_use() -> bool:
    """True while data/users.json is the demo file: its sign-in codes are published in the README."""
    try:
        note = json.loads((config.ROOT / "data" / "users.json").read_text(encoding="utf-8")).get("_note", "")
    except (OSError, ValueError):
        return False
    return "demo" in note.lower()


def exposed_with_demo_codes(host: str) -> str | None:
    """Why this server must not start on `host`, or None. Listening beyond this machine while the
    local sign-in still accepts the published demo codes hands engineer access to anyone who can
    reach it (security review 2.12.2026, H1)."""
    import os

    if host in ("127.0.0.1", "localhost", "::1"):
        return None
    if not demo_users_in_use() or sso.sso_only() or os.environ.get("PLANT_ALLOW_DEMO_USERS") == "1":
        return None
    return (f"refusing to listen on {host}: data/users.json holds the demo users, whose sign-in codes are public. "
            "Use SSO only (PLANT_TRUSTED_PROXY_SECRET + PLANT_SSO_ONLY=1), or replace the users file, "
            "or set PLANT_ALLOW_DEMO_USERS=1 for a closed demo network.")


def list_users() -> list[dict]:
    return [{"id": k, "name": v["name"], "role": v["role"]} for k, v in _users().items()]


# A second limit, per client address: without it one client could lock every account (the lockout is
# per user) or grind through codes on many users at once. Failures over this limit are refused before
# the code is even checked, and they neither count against the user nor fill the audit log.
CLIENT_MAX_FAILS = 12
_client_fails: dict[str, list[float]] = {}


def client_blocked(addr: str | None) -> int:
    """Seconds this client address must wait, 0 when it may try."""
    now = time.time()
    recent = [t for t in _client_fails.get(addr or "?", []) if now - t < LOCK_SECONDS]
    if recent:
        _client_fails[addr or "?"] = recent
    else:
        _client_fails.pop(addr or "?", None)
    return int(LOCK_SECONDS - (now - recent[0])) if len(recent) >= CLIENT_MAX_FAILS else 0


def client_failed(addr: str | None) -> None:
    if len(_client_fails) > 5000:  # bounded: a flood of addresses cannot grow this without limit
        _client_fails.clear()
    _client_fails.setdefault(addr or "?", []).append(time.time())


def locked(user_id: str) -> int:
    """Seconds left on a lockout, 0 when the user may try."""
    now = time.time()
    recent = [t for t in _fails.get(user_id, []) if now - t < LOCK_SECONDS]
    if recent:
        _fails[user_id] = recent
    else:
        _fails.pop(user_id, None)  # never keep an empty entry: made-up names would grow the table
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
    """A signed token, None for a wrong user or PIN. Raises PermissionError while locked out.
    Raises LookupError when the local code login is turned off (SSO only)."""
    if sso.sso_only():
        raise LookupError("הכניסה בקוד אישי כבויה. הכניסה היא דרך ה-SSO של הארגון.")
    wait = locked(user_id)
    if wait:
        raise PermissionError(f"יותר מדי ניסיונות. נסה שוב בעוד {wait // 60 + 1} דקות.")
    u = _users().get(user_id)
    if not u or not _check_pin(pin, u.get("pin_hash", "")):
        # made-up names share one counter, so they cannot grow the table without limit
        _fails.setdefault(user_id if u else "?unknown", []).append(time.time())
        return None
    _fails.pop(user_id, None)
    tok = _sign({"id": user_id, "name": u["name"], "role": u["role"], "jti": secrets.token_hex(8),
                 "exp": int(time.time() + SESSION_HOURS * 3600)})
    return {"token": tok, "id": user_id, "name": u["name"], "role": u["role"]}


ANON = {"id": None, "name": "אורח", "role": "viewer"}


def who(token: str | None) -> dict:
    """The signed-in user for a bearer token, or an anonymous viewer.
    With SSO on, a person the proxy vouched for in this request comes first; with SSO only,
    local tokens are not accepted at all."""
    ident = _sso_identity.get()
    if ident:
        return {"id": ident["id"], "name": ident["name"], "role": ident["role"]}
    if sso.sso_only():
        return dict(ANON)
    if token and token.lower().startswith("bearer "):
        token = token[7:]
    if not token or "." not in token:
        return dict(ANON)
    body, sig = token.rsplit(".", 1)
    want = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig.encode("utf-8", "surrogateescape"), want.encode()):  # bytes: a non-ASCII token must not raise
        return dict(ANON)
    try:
        p = json.loads(_unb64(body))
    except Exception:
        return dict(ANON)
    if p.get("exp", 0) < time.time() or p.get("jti") in _revoked_now():
        return dict(ANON)
    user = _users().get(p["id"])
    if not user or user["role"] != p["role"]:  # role changed or user removed since the token was issued
        return dict(ANON)
    return {"id": p["id"], "name": p["name"], "role": p["role"]}


def logout(token: str | None) -> None:
    if token and token.lower().startswith("bearer "):
        token = token[7:]
    try:
        p = json.loads(_unb64(token.rsplit(".", 1)[0]))
        _revoked_now()[p["jti"]] = float(p.get("exp", time.time() + TTL_FALLBACK))
        _revoked_save()
    except Exception:
        pass


# Signed-out tokens are kept on disk until they would have expired anyway. They used to live only in
# memory, so a token that was signed out came back to life after a restart (security review, L6).
TTL_FALLBACK = 12 * 3600
_revoked_loaded_from: str | None = None


def _revoked_path():
    return config.DATA_DIR / "revoked_tokens.json"


def _revoked_now() -> dict:
    global _revoked, _revoked_loaded_from
    path = str(_revoked_path())
    if _revoked_loaded_from != path:  # first use, or the data directory changed (tests)
        try:
            raw = json.loads(_revoked_path().read_text(encoding="utf-8"))
            _revoked = {k: float(v) for k, v in raw.items() if float(v) > time.time()}
        except (OSError, ValueError):
            _revoked = {}
        _revoked_loaded_from = path
    return _revoked


def _revoked_save() -> None:
    now = time.time()
    live = {k: v for k, v in _revoked.items() if v > now}
    try:
        _revoked_path().write_text(json.dumps(live), encoding="utf-8")
    except OSError:
        pass
