"""Dashboard server: live simulator in the background, read-only API, assistant.

Run:  python -m plant_copilot web   (then open http://127.0.0.1:8600)

Who is calling comes from a server-side session (POST /api/login), never from
a header the browser chooses. Demo users and PINs are in data/users.json; in
production the same `auth.who()` call would read the company SSO token.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, config, governance, guard, tools, workorders
from .sea import last_real_hour
from .simulator import build_history

STATE = {"sim": None, "running": False, "ticks": 0, "paused": False, "last_tick": None,
         "tick_error": None, "auto_paused": None, "allow_synthetic": False}
_lock = threading.Lock()


def _past_real_sea(sim) -> bool:
    end = last_real_hour(sim.sea)
    return bool(end) and sim.clock.replace(tzinfo=None) >= end


def _ticker():
    """One simulated hour per tick. Stops at the end of the real sea data, so the demo never
    silently runs on a made-up curve, and never dies on one bad tick."""
    while STATE["running"]:
        time.sleep(config.TICK_SECONDS)
        if STATE["paused"]:
            continue
        try:
            sim = STATE["sim"]
            if _past_real_sea(sim) and not STATE["allow_synthetic"]:
                STATE["paused"] = True
                STATE["auto_paused"] = "נגמרו נתוני הים האמיתיים (תחזית Open-Meteo). הסימולציה נעצרה כדי לא לרוץ על נתונים מומצאים."
                continue
            with _lock:
                sim.tick()
                STATE["ticks"] += 1
                STATE["last_tick"] = time.time()
                STATE["tick_error"] = None
        except Exception as e:  # keep the loop alive and show the error in the UI
            STATE["tick_error"] = f"{type(e).__name__}: {e}"[:300]


@asynccontextmanager
async def lifespan(app: FastAPI):
    sim = build_history(offline=os.environ.get("PLANT_OFFLINE") == "1")
    STATE.update(sim=sim, running=True)
    if os.environ.get("PLANT_OPCUA", "1") == "1":
        try:
            from .opcua_link import OpcServer

            opc = OpcServer().start()
            STATE["opc"] = opc
            if not opc.error:
                sim.listeners.append(opc.update)
                last = sim.con.execute("SELECT * FROM readings WHERE ts=(SELECT MAX(ts) FROM readings)").fetchall()
                opc.update([tuple(r) for r in last])
                # what a historian already holds: the last 14 days, served through OPC UA HistoryRead
                past = sim.con.execute("SELECT * FROM readings WHERE ts>=? ORDER BY ts",
                                       ((sim.clock - __import__("datetime").timedelta(days=14)).replace(tzinfo=None)
                                        .isoformat(timespec="minutes"),)).fetchall()
                STATE["opc_history_values"] = opc.backfill([tuple(r) for r in past])
        except Exception as e:  # OPC UA is optional
            STATE["opc_error"] = str(e)
    if os.environ.get("PLANT_TICKER", "1") == "1":
        threading.Thread(target=_ticker, daemon=True).start()

    def _warm():  # load the SDK now, so the first question in a demo is not 30+ seconds slower
        try:
            from .agent import get_client

            get_client()
        except Exception:
            pass

    threading.Thread(target=_warm, daemon=True).start()
    yield
    STATE["running"] = False


app = FastAPI(title="Plant Copilot", lifespan=lifespan)


def T(name: str, **args):
    try:
        return tools.call(name, {k: v for k, v in args.items() if v is not None}, caller="dashboard")
    except ValueError as e:
        raise HTTPException(400, str(e))


def _user(authorization: str | None) -> dict:
    return auth.who(authorization)


def _need(authorization: str | None, role: str) -> dict:
    u = _user(authorization)
    if not guard.role_ok(u["role"], role):
        names = {"operator": "מפעיל או מהנדס", "engineer": "מהנדס תפעול"}
        raise HTTPException(403, f"הפעולה דורשת התחברות כ{names.get(role, role)}")
    return u


def _claude_credentials() -> bool:
    """API key, auth token, or an `ant auth login` profile (the SDK reads all three)."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    from pathlib import Path

    dirs = [os.environ.get("ANTHROPIC_CONFIG_DIR"), os.path.join(os.environ.get("APPDATA", ""), "Anthropic"),
            os.path.expanduser("~/.config/anthropic")]
    return any(d and (Path(d) / "credentials").is_dir() and any((Path(d) / "credentials").glob("*.json")) for d in dirs)


@app.get("/api/info")
def info():
    sim = STATE["sim"]
    first, last = sim.sea.coverage()
    with _lock:
        sea_now = sim.con.execute("SELECT sea_source FROM readings ORDER BY ts DESC LIMIT 1").fetchone()[0]
    return {"plant": config.PLANT_NAME, "sea_source": sim.sea.source, "sea_coverage": [first, last],
            "clock": sim.clock.isoformat(timespec="minutes"),
            "sea_now": sea_now, "tick_seconds": config.TICK_SECONDS,
            "ticks": STATE["ticks"], "paused": STATE["paused"], "model": config.MODEL,
            "last_tick_age_s": round(time.time() - STATE["last_tick"], 1) if STATE["last_tick"] else None,
            "tick_error": STATE["tick_error"], "auto_paused": STATE["auto_paused"],
            "assistant_ready": _claude_credentials(),
            "airtable": workorders.airtable_enabled(), "max_level": config.MAX_LEVEL,
            "location": {"lat": config.LATITUDE, "lon": config.LONGITUDE}}


# ---------- sign-in ----------
class LoginIn(BaseModel):
    user: str = Field(min_length=1, max_length=40)
    pin: str = Field(min_length=1, max_length=20)


@app.get("/api/users")
def users():
    return auth.list_users()


@app.post("/api/login")
def login(body: LoginIn):
    try:
        r = auth.login(body.user, body.pin)
    except PermissionError as e:
        governance.audit("login", {"user": body.user, "ok": False, "locked": True}, None, "auth", 0)
        raise HTTPException(429, str(e))
    governance.audit("login", {"user": body.user, "ok": bool(r)}, None, "auth", 0)
    if not r:
        raise HTTPException(401, "משתמש או קוד שגויים")
    return r


@app.post("/api/logout")
def logout(authorization: str | None = Header(None)):
    auth.logout(authorization)
    return {"ok": True}


@app.get("/api/me")
def me(authorization: str | None = Header(None)):
    u = _user(authorization)
    return {"id": u["id"], "name": u["name"], "role": u["role"]}


@app.post("/api/pause")
def pause(paused: bool = True, synthetic: bool = False, authorization: str | None = Header(None)):
    u = _need(authorization, "engineer")
    STATE["paused"] = paused
    STATE["allow_synthetic"] = synthetic
    if not paused:
        STATE["auto_paused"] = None
    governance.audit("pause", {"paused": paused, "synthetic": synthetic, "by": u["name"]}, None, "human", 0)
    return {"paused": paused}


# ---------- read-only plant data ----------
@app.get("/api/status")
def status():
    return T("plant_status")


@app.get("/api/trend")
def trend(metric: str = "npf_pct", train: str = "A", days: int = 30, bucket: str = "day"):
    return T("kpi_trend", metric=metric, train=train, days=days, bucket=bucket)


@app.get("/api/forecast/{train}")
def forecast(train: str):
    return T("fouling_forecast", train=train)


@app.get("/api/anomalies")
def anomalies(days: int = 30):
    return T("anomalies", days=days)


@app.get("/api/events")
def events(days: int = 30):
    return T("plant_events", days=days)


@app.get("/api/business")
def business():
    """The plant in the language of a concession holder: commitment, permit, and what anomalies cost."""
    an = T("anomalies", days=30)
    costs = [{"train": f["train"], "title": f["title"], **f["cost_estimate"]} for f in an.get("findings", [])
             if f.get("cost_estimate")]
    return {"concession": T("concession_status"), "permit": T("permit_check"), "costs": costs}


@app.get("/api/production")
def production(days: int = 7):
    return T("production_summary", days=days)


@app.get("/api/audit")
def audit(n: int = 25, authorization: str | None = Header(None)):
    _need(authorization, "operator")
    return {"records": governance.tail(n), "chain": governance.verify_chain()}


# ---------- assistant ----------
class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)


@app.post("/api/ask")
def ask(body: AskIn, authorization: str | None = Header(None)):
    from . import agent

    u = _user(authorization)
    try:
        return agent.ask(body.question, role=u["role"], user=u["name"])
    except Exception as e:
        name = type(e).__name__
        if "Connection" in name or "Timeout" in name:
            raise HTTPException(503, "אין חיבור לאינטרנט, ולכן העוזר לא זמין כרגע. שאר הדשבורד עובד מהנתונים המקומיים.")
        if "Authentication" in name or "api_key" in str(e).lower() or "credentials" in str(e).lower():
            raise HTTPException(503, "העוזר לא מחובר: צריך ANTHROPIC_API_KEY בקובץ keys-setup.txt, או התחברות עם ant auth login.")
        raise HTTPException(502, f"{name}: {str(e)[:200]}")


# ---------- work orders: propose, then a different engineer decides ----------
@app.get("/api/workorders")
def list_wo():
    return {"airtable": workorders.airtable_enabled(), "orders": governance.mask(workorders.list_orders())}


class WOIn(BaseModel):
    train: str
    kind: str
    title: str
    details: str
    priority: str = "medium"


@app.post("/api/workorders")
def new_wo(body: WOIn, authorization: str | None = Header(None)):
    u = _need(authorization, "operator")
    try:
        return tools.call("propose_work_order", body.model_dump(), caller=f"dashboard:{u['name']}:{u['role']}",
                          actor=u["name"], source="human")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except PermissionError as e:
        raise HTTPException(423, str(e))


class DecideIn(BaseModel):
    approve: bool


@app.post("/api/workorders/{order_id}/decide")
def decide(order_id: int, body: DecideIn, authorization: str | None = Header(None)):
    u = _need(authorization, "engineer")
    if body.approve and guard.killed():
        raise HTTPException(423, "עצירת חירום פעילה: אישורים מושבתים עד שמהנדס מפעיל מחדש")
    try:
        r = workorders.decide(order_id, body.approve, u["name"])
    except KeyError:
        raise HTTPException(404, "הזמנה לא נמצאה")
    except PermissionError as e:
        raise HTTPException(409, str(e))
    governance.audit("decide_work_order", {"id": order_id, "approve": body.approve, "by": u["name"], "role": u["role"]},
                     r, "human", 0)
    return governance.mask(r)


# ---------- kill switch: any operator stops, only an engineer restarts ----------
class KillIn(BaseModel):
    on: bool


@app.post("/api/kill")
def kill(body: KillIn, authorization: str | None = Header(None)):
    u = _need(authorization, "operator" if body.on else "engineer")
    return guard.kill(body.on, u["name"])


@app.get("/api/opcua")
def opcua():
    opc = STATE.get("opc")
    if not opc or opc.error:
        return {"error": (opc.error if opc else STATE.get("opc_error")) or "OPC UA disabled"}
    return T("opcua_snapshot")


@app.get("/api/opcua/history")
def opcua_history(train: str = "B", tag: str = "FeedPressure_bar", hours: int = 48):
    """OPC UA HistoryRead versus the SQLite copy for the same tag: the two paths must agree."""
    from .historian_sources import COLUMN_OF, crosscheck

    opc = STATE.get("opc")
    if not opc or opc.error:
        return {"error": "OPC UA disabled"}
    if train not in ("A", "B") or tag not in COLUMN_OF or not 1 <= hours <= 336:
        raise HTTPException(400, "bad train, tag or hours")
    try:
        return crosscheck(train, tag, hours) | {"history_values_loaded": STATE.get("opc_history_values")}
    except ConnectionError as e:
        return {"error": str(e)}


@app.get("/api/ops")
def ops():
    return guard.ops_metrics() | {"kill": guard.status(), "audit_chain": governance.verify_chain()}


@app.get("/api/procurement")
def procurement_docs():
    return {"docs": T("list_documents"), "quotes": T("compare_quotes", rfq_id="RFQ-2026-031"),
            "contract": T("review_contract", contract_id="CTR-OM-2026-07")}


@app.get("/api/implementation")
def implementation():
    data = json.loads(config.IMPLEMENTATION_PATH.read_text(encoding="utf-8"))
    res = config.ROOT / "evals" / "results.json"
    data["eval_results"] = json.loads(res.read_text(encoding="utf-8")) if res.exists() else None
    bt = config.ROOT / "evals" / "backtest.json"
    bl = config.ROOT / "evals" / "blind_test.json"
    data["blind_test"] = ({k: v for k, v in json.loads(bl.read_text(encoding="utf-8")).items() if k != "cases"}
                          if bl.exists() else None)
    data["backtest"] = ({k: v for k, v in json.loads(bt.read_text(encoding="utf-8")).items() if k != "points"}
                        if bt.exists() else None)
    return data


@app.get("/")
def index():
    return FileResponse(config.WEB_DIR / "index.html")


app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")
