"""plant-copilot command line.

  python -m plant_copilot init      build 90 days of history (real sea data)
  python -m plant_copilot mcp       run the read-only MCP server (stdio)
  python -m plant_copilot web       dashboard + live simulator on :8600
  python -m plant_copilot ask "..." one question to the assistant
  python -m plant_copilot blind     faults the rules were not built for, generic detector, hidden labels
  python -m plant_copilot backtest  measure the CIP forecast against cleans that really happened
  python -m plant_copilot eval      run the 25-scenario eval (--repeat 3), write Go/No-Go
  python -m plant_copilot agent-eval  replay the decision engine over history, measure grounded agent writing
  python -m plant_copilot retention --days N [--dry-run]
                                    move model-call log records older than N days to backups/
                                    (the signed audit log is never pruned)

  web binds 127.0.0.1 unless PLANT_HOST is set (the container sets 0.0.0.0 behind Caddy)
"""

from __future__ import annotations

import json
import sys


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):  # Hebrew output on a Windows console
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "help"
    if cmd == "init":
        from .simulator import build_history

        sim = build_history(offline="--offline" in argv)
        n = sim.con.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        print(f"historian ready: {n} rows, sea data: {sim.sea.source}, clock {sim.clock:%Y-%m-%d %H:%M}")
    elif cmd == "mcp":
        from .mcp_server import main as run

        run()
    elif cmd == "web":
        import uvicorn

        import os

        port = int(argv[1]) if len(argv) > 1 else 8600
        host = os.environ.get("PLANT_HOST", "127.0.0.1")
        from . import auth

        why = auth.exposed_with_demo_codes(host)
        if why:
            sys.exit(why)
        uvicorn.run("plant_copilot.web:app", host=host, port=port, log_level="warning")
    elif cmd == "retention":
        from .retention import main as retention

        sys.exit(retention(argv[1:]))
    elif cmd == "ask":
        from .agent import ask

        r = ask(" ".join(argv[1:]))
        print(r["answer"])
        print(json.dumps({k: r[k] for k in ("trace", "usage", "cost_usd", "seconds")}, ensure_ascii=False, indent=1))
    elif cmd == "blind":
        from .blind_test import main as blind

        blind()
    elif cmd == "backtest":
        from .backtest import main as bt

        bt()
    elif cmd == "agent-eval":
        from .eval_agents import main as agent_eval

        agent_eval()
    elif cmd == "eval":
        from .evals import run

        rep = int(argv[argv.index("--repeat") + 1]) if "--repeat" in argv else 1
        ids = [a for a in argv[1:] if a.startswith("S")]
        run(ids or None, repeat=rep)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
