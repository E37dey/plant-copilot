"""Liveness and readiness for an orchestrator or a load balancer, plus security response headers.

/healthz  the process answers. Nothing else is checked, so a slow disk never restarts it.
/readyz   the three things a request needs: the historian opens read-only and has rows,
          the audit chain verifies, the data directory is writable.

Both are outside /api/ and need no sign-in, so the bodies carry only true/false per check:
no paths, no counts, no error text.
"""

from __future__ import annotations

import tempfile

from . import config, governance

SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
]
HSTS = (b"strict-transport-security", b"max-age=31536000")


_READY: dict = {"at": 0.0, "value": None}


def readiness() -> dict:
    """Cached for a few seconds: the endpoint needs no sign-in, and each uncached call walks the new
    part of the audit log and opens the historian, so it must not be a way to make the server work."""
    import time

    if _READY["value"] is not None and time.monotonic() - _READY["at"] < 5:
        return _READY["value"]
    _READY.update(at=time.monotonic(), value=_readiness())
    return _READY["value"]


def _readiness() -> dict:
    checks = {}
    try:
        from .historian import open_ro

        con = open_ro()
        try:
            checks["historian"] = con.execute("SELECT 1 FROM readings LIMIT 1").fetchone() is not None
        finally:
            con.close()
    except Exception:
        checks["historian"] = False
    try:
        checks["audit_chain"] = bool(governance.verify_chain().get("ok"))
    except Exception:
        checks["audit_chain"] = False
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=config.DATA_DIR, prefix=".ready-", delete=True) as f:
            f.write(b"ok")
        checks["data_dir"] = True
    except Exception:
        checks["data_dir"] = False
    return {"status": "ready" if all(checks.values()) else "not_ready", "checks": checks}


def _https(scope) -> bool:
    if scope.get("scheme") == "https":
        return True
    for k, v in scope.get("headers") or []:
        if k == b"x-forwarded-proto":
            return v.split(b",")[0].strip().lower() == b"https"
    return False


class SecurityHeaders:
    """Pure ASGI middleware: adds the headers to every HTTP response, the 401 from the sign-in
    gate and static files included. HSTS only when the request came over HTTPS (directly, or
    X-Forwarded-Proto: https from the TLS proxy); browsers ignore HSTS on plain HTTP anyway.
    No enforcing Content-Security-Policy: the UI loads Google Fonts and three.js from a CDN and
    uses inline handlers, so a strict policy would break it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        extra = SECURITY_HEADERS + ([HSTS] if _https(scope) else [])

        async def send_with_headers(msg):
            if msg["type"] == "http.response.start":
                have = {k.lower() for k, _ in msg.get("headers", [])}
                msg["headers"] = list(msg.get("headers", [])) + [(k, v) for k, v in extra if k not in have]
            await send(msg)

        await self.app(scope, receive, send_with_headers)
