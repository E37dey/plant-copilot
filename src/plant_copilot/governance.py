"""Data classification, masking, and an append-only audit log.

Classification levels: public < internal < confidential. Each tool declares
the level of what it returns. Fields above the configured maximum are masked
before anything leaves the process: operator names become stable pseudonyms.

Every tool call, from MCP or from the web assistant, is written to a JSONL
audit log: who asked, which tool, which arguments, how much came back. Each
record carries the hash of the previous one, so an edited or deleted line is
detectable (verify_chain). This is tamper-evident, not tamper-proof: whoever
controls the machine can rewrite the whole file; production would ship records
to a write-once store. With PLANT_AUDIT_SYSLOG set, each record is also copied to a
SIEM over syslog (siem.py), without touching the local chain.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from . import config

LEVELS = ("public", "internal", "confidential")
FIELD_LEVEL = {"operator": "confidential", "approved_by": "confidential",
               "decided_by": "confidential", "proposed_by": "confidential"}
SYSTEM_ACTORS = {"סוכן הזמנות", "ai", "agent", "human"}  # software, not people: never pseudonymized
_lock = threading.Lock()


def allowed(level: str, max_level: str | None = None) -> bool:
    return LEVELS.index(level) <= LEVELS.index(max_level or config.MAX_LEVEL)


_pseudo_keys: dict[tuple, bytes] = {}


def _pseudo_key() -> bytes:
    """A key derived from the server's session secret. The list of users is public (the sign-in page shows
    it), so an unkeyed hash of a name could be reversed by hashing that list."""
    k = (str(config.DATA_DIR), os.environ.get("PLANT_SESSION_SECRET") or "")
    if k not in _pseudo_keys:
        from . import auth

        _pseudo_keys[k] = hmac.new(auth._secret(), b"pseudonym", hashlib.sha256).digest()
    return _pseudo_keys[k]


def pseudonym(value: str) -> str:
    """Stable on one server, not reversible without its secret. With a handful of users the context around
    a pseudonym (role, shift, what was done) can still point at a person: masking is not anonymity."""
    return "עובד-" + hmac.new(_pseudo_key(), str(value).encode("utf-8"), hashlib.sha256).hexdigest()[:5].upper()


def mask(obj: Any, max_level: str | None = None) -> Any:
    if isinstance(obj, list):
        return [mask(x, max_level) for x in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            lvl = FIELD_LEVEL.get(k)
            if lvl and not allowed(lvl, max_level) and v and not (isinstance(v, str) and v in SYSTEM_ACTORS):
                out[k] = pseudonym(v)
            else:
                out[k] = mask(v, max_level)
        return out
    return obj


class _FileLock:
    """Exclusive lock on <log>.lock, so two processes never interleave lines or fork the hash chain."""

    def __init__(self, p: Path):
        self.p = p.with_name(p.name + ".lock")

    def __enter__(self):
        import os

        self.f = self.p.open("a+b")
        if os.name == "nt":
            import msvcrt

            self.f.seek(0)
            while True:
                try:
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_LOCK, 1)  # retries for 10 s, then raises
                    break
                except OSError:
                    continue
        else:
            import fcntl

            fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        import os

        if os.name == "nt":
            import msvcrt

            self.f.seek(0)
            msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
        self.f.close()


def audit(tool: str, args: dict, result: Any, caller: str, ms: float, path: Path | None = None) -> dict:
    size = len(json.dumps(result, ensure_ascii=False, default=str)) if result is not None else 0
    p = Path(path or config.AUDIT_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    with _lock, _FileLock(p):  # threads in this process, and other processes
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "caller": caller, "tool": tool,
               "args": args, "result_chars": size, "ms": round(ms, 1), "prev": _last_hash(p)}
        rec["hash"] = _hash(rec)
        rec["sig"] = _sig(rec["hash"])
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        _write_head(p, rec["hash"])
    from . import siem

    siem.forward(rec)  # optional copy to a SIEM (PLANT_AUDIT_SYSLOG); after the write, outside the lock, never raises
    return rec


def _key() -> bytes:
    """Signing key for audit records: PLANT_AUDIT_KEY or data/audit_key (git-ignored).
    Without the key, rewriting the chain with fresh hashes fails verification: every record after
    the first signed one must carry a valid signature (see verify_chain)."""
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


def _head_path(p: Path) -> Path:
    return p.with_name(p.name + ".head")


def _write_head(p: Path, h: str) -> None:
    """A signed note of the newest record, next to the log. Cutting records off the end of the log
    leaves a head that is no longer in it, and the head cannot be re-signed without the key."""
    try:
        _head_path(p).write_text(json.dumps({"hash": h, "sig": _sig("head|" + h)}), encoding="utf-8")
    except OSError:
        pass


def _read_head(p: Path) -> str | None:
    """The anchored hash if the head file is present and correctly signed, "invalid" if it is present
    and not, None if there is none yet (a log written before the anchor existed)."""
    import hmac

    try:
        d = json.loads(_head_path(p).read_text(encoding="utf-8"))
    except OSError:
        return None
    except ValueError:
        return "invalid"
    h = str(d.get("hash", ""))
    return h if h and hmac.compare_digest(str(d.get("sig", "")), _sig("head|" + h)) else "invalid"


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


_VERIFIED: dict = {}  # path -> what was already checked: byte length, digest of those bytes, chain state


def verify_chain(path: Path | None = None) -> dict:
    """Walk the log; report the first record whose hash or link does not match.

    Records written before the chain existed (no hash) are counted as legacy, not as tampering, but
    only before the first chained record. Once records carry a signature every later one must, and
    a signed head file (written with each record) shows when the end of the log was cut off. What
    this still cannot catch: someone who holds the signing key, or who deletes the head file of a
    log together with its tail. That is what the copy to a SIEM is for (PLANT_AUDIT_SYSLOG), and
    why the key can be kept outside the data directory (PLANT_AUDIT_KEY).
    The log only grows, so a part that was already checked is not re-checked record by record:
    its bytes are hashed in one pass (sha256, milliseconds), and if they are unchanged only the
    new records are verified. Any edit to an old line changes that digest and forces a full walk."""
    import hashlib

    p = Path(path or config.AUDIT_PATH)
    if not p.exists():
        return {"ok": True, "records": 0, "legacy": 0}
    head = _read_head(p)  # before the log: a record written meanwhile is then in the log but not yet the head
    data = p.read_bytes()
    st = _VERIFIED.get(str(p))
    start, prev, n, legacy, line0, chained, signed = 0, None, 0, 0, 0, False, False
    if st and len(data) >= st["size"] and hashlib.sha256(data[:st["size"]]).hexdigest() == st["digest"]:
        start, prev, n, legacy, line0 = st["size"], st["prev"], st["n"], st["legacy"], st["lines"]
        chained, signed = st.get("chained", False), st.get("signed", False)
    body = data[start:]
    cut = body.rfind(b"\n") + 1  # check only whole lines; a line still being written waits for the next call
    lines = body[:cut].decode("utf-8").split("\n")[:-1] if cut else []
    i = line0
    for line in lines:
        i += 1
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            return {"ok": False, "records": n, "legacy": legacy, "broken_at_line": i, "reason": "unreadable line"}
        n += 1
        if "hash" not in rec:
            if chained:  # legacy lines exist only before the chain began; later one is an inserted record
                return {"ok": False, "records": n, "legacy": legacy, "broken_at_line": i, "reason": "record without a hash inside the chain"}
            legacy += 1
            prev = "legacy"
            continue
        chained = True
        if rec["hash"] != _hash(rec) or (prev is not None and rec["prev"] not in (prev, "legacy") and prev != "legacy"):
            return {"ok": False, "records": n, "legacy": legacy, "broken_at_line": i}
        if "sig" in rec:
            if rec["sig"] != _sig(rec["hash"]):
                return {"ok": False, "records": n, "legacy": legacy, "broken_at_line": i, "reason": "signature"}
            signed = True
        elif signed:  # once records are signed, every later one must be: stripping signatures is tampering
            return {"ok": False, "records": n, "legacy": legacy, "broken_at_line": i, "reason": "unsigned record after signed ones"}
        prev = rec["hash"]
    size = start + cut
    if head == "invalid":
        return {"ok": False, "records": n, "legacy": legacy, "reason": "head anchor is not signed with the audit key"}
    if head and head.encode() not in data:  # the newest record the log ever had is gone: the end was cut off
        return {"ok": False, "records": n, "legacy": legacy, "reason": "the log is shorter than its signed head"}
    _VERIFIED[str(p)] = {"size": size, "digest": hashlib.sha256(data[:size]).hexdigest(), "prev": prev,
                         "n": n, "legacy": legacy, "lines": i, "chained": chained, "signed": signed}
    return {"ok": True, "records": n, "legacy": legacy}


def tail(n: int = 20, path: Path | None = None) -> list[dict]:
    p = Path(path or config.AUDIT_PATH)
    if not p.exists():
        return []
    out = []
    for x in reversed(p.read_text(encoding="utf-8").splitlines()[-n:]):
        try:
            out.append(json.loads(x))
        except ValueError:  # a torn line (two processes wrote at once): verify_chain reports it
            out.append({"ts": "", "caller": "?", "tool": "שורה פגומה ביומן", "ms": 0})
    return out
