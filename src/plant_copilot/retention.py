"""Retention for the model-call log (data/ask_log.jsonl).

  python -m plant_copilot retention --days N [--dry-run] [--backup-dir DIR]

Records older than N days move to an archive file in backups/ (or --backup-dir, or
PLANT_BACKUP_DIR); nothing is hard-deleted here. Deleting the archive, after the period the
organization decides, is a separate and deliberate step.

The signed audit log (audit.jsonl) is never pruned: it is a hash chain, and removing old
records would break verification. Its retention belongs to the SIEM / write-once store.

Lines without a readable timestamp are kept, never guessed. The rewrite holds the same
cross-process lock as guard.log_ask, so a call logged while pruning is not lost.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import config, governance, guard


def backup_dir(override: str | Path | None = None) -> Path:
    return Path(override or os.environ.get("PLANT_BACKUP_DIR") or (config.ROOT / "backups"))


def _ts(line: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(json.loads(line)["ts"])[:19])
    except Exception:
        return None


def prune_ask_log(days: int, dry_run: bool = False, backups: str | Path | None = None,
                  now: datetime | None = None) -> dict:
    if days < 1:
        raise ValueError("--days must be 1 or more")
    p = guard.ASK_LOG()
    cutoff = (now or datetime.now()) - timedelta(days=days)
    out = {"file": p.name, "days": days, "cutoff": cutoff.isoformat(timespec="seconds"), "dry_run": dry_run,
           "total": 0, "archived": 0, "kept": 0, "unreadable_kept": 0, "archive": None,
           "audit_log": "not pruned (signed hash chain)"}
    if not p.exists():
        return out
    with governance._FileLock(p):
        lines = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        old, keep = [], []
        for x in lines:
            t = _ts(x)
            if t is None:
                out["unreadable_kept"] += 1
                keep.append(x)
            elif t < cutoff:
                old.append(x)
            else:
                keep.append(x)
        out.update(total=len(lines), archived=len(old), kept=len(keep))
        if dry_run or not old:
            return out
        d = backup_dir(backups)
        d.mkdir(parents=True, exist_ok=True)
        arc = d / f"ask_log_before_{cutoff:%Y%m%d}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
        arc.write_text("\n".join(old) + "\n", encoding="utf-8")  # the archive is written before anything is removed
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text("".join(x + "\n" for x in keep), encoding="utf-8")
        for i in range(40):  # Windows refuses the swap while a reader has the file open for a moment
            try:
                os.replace(tmp, p)
                break
            except PermissionError:
                if i == 39:
                    raise RuntimeError(f"could not replace {p.name} (file in use). The archive {arc.name} was written; "
                                       f"the log is unchanged, so run again later.")
                time.sleep(0.05)
        out["archive"] = str(arc)
    governance.audit("retention", {"file": p.name, "days": days, "archived": len(old), "kept": len(keep),
                                   "archive": arc.name}, None, "cli", 0)
    return out


def main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m plant_copilot retention",
                                 description="Move model-call log records older than N days to backups/.")
    ap.add_argument("--days", type=int, required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--backup-dir", default=None)
    a = ap.parse_args(argv)
    try:
        r = prune_ask_log(a.days, a.dry_run, a.backup_dir)
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}")
        return 2
    verb = "would archive" if r["dry_run"] else "archived"
    print(f"model-call log ({r['file']}): {r['total']} records, {verb} {r['archived']} older than {r['cutoff']}, "
          f"kept {r['kept']}" + (f" (incl. {r['unreadable_kept']} without a readable timestamp)" if r["unreadable_kept"] else ""))
    if r["archive"]:
        print(f"archive: {r['archive']}  (nothing was deleted; remove the archive only by a deliberate decision)")
    elif r["dry_run"]:
        print("dry run: no file was changed")
    print("signed audit log (audit.jsonl): never pruned here. It is a hash chain; its retention belongs to the SIEM / write-once store.")
    print(json.dumps(r, ensure_ascii=False))
    return 0
