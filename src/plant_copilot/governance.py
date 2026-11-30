"""Data classification, masking, and an append-only audit log.

Classification levels: public < internal < confidential. Each tool declares
the level of what it returns. Fields above the configured maximum are masked
before anything leaves the process: operator names become stable pseudonyms.

Every tool call, from MCP or from the web assistant, is written to a JSONL
audit log: who asked, which tool, which arguments, how much came back. Each
record carries the hash of the previous one, so an edited or deleted line is
detectable (verify_chain). This is tamper-evident, not tamper-proof: whoever
controls the machine can rewrite the whole file; production would ship records
to a write-once store.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

from . import config

LEVELS = ("public", "internal", "confidential")
FIELD_LEVEL = {"operator": "confidential", "approved_by": "confidential",
               "decided_by": "confidential", "proposed_by": "confidential"}
_lock = threading.Lock()


def allowed(level: str, max_level: str | None = None) -> bool:
    return LEVELS.index(level) <= LEVELS.index(max_level or config.MAX_LEVEL)


def pseudonym(value: str) -> str:
    return "עובד-" + hashlib.sha256(("plant|" + str(value)).encode("utf-8")).hexdigest()[:5].upper()


def mask(obj: Any, max_level: str | None = None) -> Any:
    if isinstance(obj, list):
        return [mask(x, max_level) for x in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            lvl = FIELD_LEVEL.get(k)
            if lvl and not allowed(lvl, max_level) and v:
                out[k] = pseudonym(v)
            else:
                out[k] = mask(v, max_level)
        return out
    return obj


def audit(tool: str, args: dict, result: Any, caller: str, ms: float, path: Path | None = None) -> dict:
    size = len(json.dumps(result, ensure_ascii=False, default=str)) if result is not None else 0
    p = Path(path or config.AUDIT_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "caller": caller, "tool": tool,
               "args": args, "result_chars": size, "ms": round(ms, 1), "prev": _last_hash(p)}
        rec["hash"] = _hash(rec)
        rec["sig"] = _sig(rec["hash"])
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    return rec


def _key() -> bytes:
    """Signing key for audit records: PLANT_AUDIT_KEY or data/audit_key (git-ignored).
    Without the key, rewriting the whole chain with fresh hashes still fails verification."""
    import os
    import secrets

    env = os.environ.get("PLANT_AUDIT_KEY")
    if env:
        return env.encode()
    k = Path(config.DATA_DIR) / "audit_key"
    if not k.exists():
        k.parent.mkdir(parents=True, exist_ok=True)
        k.write_text(secrets.token_hex(32), encoding="utf-8")
    return k.read_text(encoding="utf-8").strip().encode()


def _sig(h: str) -> str:
    import hmac

    return hmac.new(_key(), h.encode(), hashlib.sha256).hexdigest()


def _hash(rec: dict) -> str:
    body = {k: v for k, v in rec.items() if k not in ("hash", "sig")}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _last_hash(p: Path) -> str:
    if not p.exists() or p.stat().st_size == 0:
        return "genesis"
    with p.open("rb") as f:  # read only the tail: the log grows
        f.seek(max(0, p.stat().st_size - 8192))
        last = f.read().decode("utf-8", "ignore").strip().splitlines()[-1]
    try:
        return json.loads(last).get("hash") or "legacy"
    except Exception:
        return "broken"


def verify_chain(path: Path | None = None) -> dict:
    """Walk the log; report the first record whose hash or link does not match.

    Records written before the chain existed (no hash) are counted as legacy, not as tampering."""
    p = Path(path or config.AUDIT_PATH)
    if not p.exists():
        return {"ok": True, "records": 0, "legacy": 0}
    prev, n, legacy = None, 0, 0
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        rec = json.loads(line)
        n += 1
        if "hash" not in rec:
            legacy += 1
            prev = "legacy"
            continue
        if rec["hash"] != _hash(rec) or (prev is not None and rec["prev"] not in (prev, "legacy") and prev != "legacy"):
            return {"ok": False, "records": n, "legacy": legacy, "broken_at_line": i}
        if "sig" in rec and rec["sig"] != _sig(rec["hash"]):
            return {"ok": False, "records": n, "legacy": legacy, "broken_at_line": i, "reason": "signature"}
        prev = rec["hash"]
    return {"ok": True, "records": n, "legacy": legacy}


def tail(n: int = 20, path: Path | None = None) -> list[dict]:
    p = Path(path or config.AUDIT_PATH)
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()[-n:]
    return [json.loads(x) for x in reversed(lines)]
