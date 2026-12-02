"""Single sign-on through an authenticating reverse proxy (oauth2-proxy, Caddy forward_auth).

Off unless PLANT_TRUSTED_PROXY_SECRET is set. When it is off, the identity headers are
ignored completely and sign-in stays the local personal code (auth.py).

When it is on, the proxy authenticates the person against the company identity provider
and forwards who it is in request headers. The app believes those headers only together
with a shared secret header that the proxy adds and a browser cannot know; the secret is
compared in constant time. Groups map to the app's roles through PLANT_SSO_GROUP_ROLES;
a person whose groups map to no role gets no access.

Environment:
  PLANT_TRUSTED_PROXY_SECRET   shared secret, at least 16 characters (turns the feature on)
  PLANT_SSO_GROUP_ROLES        "group=role;group=role", roles: viewer, operator, engineer.
                               Pairs are split on ";" when the value has one, else on ",".
  PLANT_SSO_ONLY=1             turn off the local code login while SSO is on
  PLANT_SSO_SECRET_HEADER      default X-Plant-Proxy-Secret
  PLANT_SSO_USER_HEADER        default X-Forwarded-User
  PLANT_SSO_NAME_HEADER        default X-Forwarded-Preferred-Username (falls back to the user)
  PLANT_SSO_GROUPS_HEADER      default X-Forwarded-Groups (comma separated, as oauth2-proxy sends)
  PLANT_SSO_GROUPS_SEP         default ","

Production note: the proxy must strip these headers from the browser's request and set
them itself, and the app port must be reachable only from the proxy. The secret is a
second line, not the only one.
"""

from __future__ import annotations

import hmac
import os
import threading
import time

ROLES = ("viewer", "operator", "engineer")
MIN_SECRET = 16
AUDIT_EVERY_S = 12 * 3600  # one "login" record per person per 12 h, like the local session length
REJECT_EVERY_S = 60        # rejected attempts: at most one record a minute per user and reason

_lock = threading.Lock()
_seen: dict[tuple, float] = {}


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def enabled() -> bool:
    return bool(_env("PLANT_TRUSTED_PROXY_SECRET"))


def sso_only() -> bool:
    """Local code login is off only when SSO is on AND PLANT_SSO_ONLY=1."""
    return enabled() and _env("PLANT_SSO_ONLY", "0") == "1"


def headers() -> dict:
    return {"secret": _env("PLANT_SSO_SECRET_HEADER", "X-Plant-Proxy-Secret"),
            "user": _env("PLANT_SSO_USER_HEADER", "X-Forwarded-User"),
            "name": _env("PLANT_SSO_NAME_HEADER", "X-Forwarded-Preferred-Username"),
            "groups": _env("PLANT_SSO_GROUPS_HEADER", "X-Forwarded-Groups")}


def group_roles(raw: str | None = None) -> dict[str, str]:
    """Parse "group=role;group=role". The role is after the LAST "=", so a group may contain "="
    (an LDAP DN). Pairs with an unknown role are dropped, never guessed."""
    raw = _env("PLANT_SSO_GROUP_ROLES") if raw is None else raw
    sep = ";" if ";" in raw else ","
    out = {}
    for pair in raw.split(sep):
        if "=" not in pair:
            continue
        g, r = pair.rsplit("=", 1)
        g, r = g.strip(), r.strip().lower()
        if g and r in ROLES:
            out[g] = r
    return out


def role_for(groups: list[str], mapping: dict[str, str] | None = None) -> str | None:
    """The highest role any of the groups maps to; None when no group is mapped."""
    mapping = group_roles() if mapping is None else mapping
    got = [mapping[g] for g in groups if g in mapping]
    return max(got, key=ROLES.index) if got else None


def config_status() -> dict:
    """What the sign-in is configured to do, for the data security screen. No secret values."""
    if not enabled():
        return {"enabled": False, "ok": True, "local_login": True}
    secret_ok = len(_env("PLANT_TRUSTED_PROXY_SECRET")) >= MIN_SECRET
    mapped = len(group_roles())
    return {"enabled": True, "ok": secret_ok and mapped > 0, "secret_ok": secret_ok, "mapped_groups": mapped,
            "local_login": not sso_only()}


def identify(h) -> tuple[dict | None, str | None]:
    """Identity from proxy headers.

    Returns (identity, None) for an accepted person, (None, reason) for a rejected attempt,
    and (None, None) when SSO is off or the request carries no identity header at all (the
    caller then falls back to the local session token, unless PLANT_SSO_ONLY=1)."""
    if not enabled():
        return None, None  # feature off: the headers are not even read
    hn = headers()
    user = (h.get(hn["user"]) or "").strip()
    if not user:
        return None, None
    secret = _env("PLANT_TRUSTED_PROXY_SECRET")
    if len(secret) < MIN_SECRET:
        return None, "weak_secret_config"
    sent = h.get(hn["secret"])
    if not sent:
        return None, "missing_proxy_secret"
    if not hmac.compare_digest(sent.encode("utf-8"), secret.encode("utf-8")):
        return None, "bad_proxy_secret"
    if len(user) > 128:
        return None, "bad_user"
    sep = _env("PLANT_SSO_GROUPS_SEP", ",") or ","
    groups = [g.strip() for g in (h.get(hn["groups"]) or "").split(sep) if g.strip()]
    role = role_for(groups)
    if not role:
        return None, "unmapped_group"
    name = (h.get(hn["name"]) or "").strip()[:80] or user[:80]
    return {"id": "sso:" + user, "name": name, "role": role, "via": "sso"}, None


def audit_signin(ident: dict | None, reason: str | None, claimed_user: str | None) -> None:
    """Write a "login" audit record the way a local sign-in does: once per person per 12 h
    (or when the role changes), and rejected attempts at most once a minute per user and reason,
    so a flood of forged requests cannot flood the log."""
    from . import governance

    now = time.time()
    if ident:
        key, every = ("ok", ident["id"], ident["role"]), AUDIT_EVERY_S
    else:
        key, every = ("fail", (claimed_user or "")[:128], reason), REJECT_EVERY_S
    with _lock:
        if now - _seen.get(key, 0) < every:
            return
        _seen[key] = now
        if len(_seen) > 10000:  # bounded memory under a flood of distinct names
            _seen.clear()
            _seen[key] = now
    if ident:
        governance.audit("login", {"user": ident["id"], "ok": True, "via": "sso", "role": ident["role"]}, None, "auth", 0)
    else:
        governance.audit("login", {"user": (claimed_user or "")[:128], "ok": False, "via": "sso", "reason": reason},
                         None, "auth", 0)


def reset_seen() -> None:
    """For tests."""
    with _lock:
        _seen.clear()
