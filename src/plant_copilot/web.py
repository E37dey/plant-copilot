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
from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agents, auth, config, decisions, governance, guard, tools, workorders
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
            agents.on_tick(sim.clock)
        except Exception as e:  # keep the loop alive and show the error in the UI
            STATE["tick_error"] = f"{type(e).__name__}: {e}"[:300]


def advance(hours: int) -> int:
    """Run the plant forward now, hour by hour, with the agents firing on plant time (for demos)."""
    sim, done = STATE["sim"], 0
    for _ in range(hours):
        if _past_real_sea(sim) and not STATE["allow_synthetic"]:
            STATE["auto_paused"] = "נגמרו נתוני הים האמיתיים. הסימולציה נעצרה כדי לא לרוץ על נתונים מומצאים."
            break
        with _lock:
            sim.tick()
            STATE["ticks"] += 1
            STATE["last_tick"] = time.time()
        agents.on_tick(sim.clock)
        done += 1
    return done


@asynccontextmanager
async def lifespan(app: FastAPI):
    sim = build_history(offline=os.environ.get("PLANT_OFFLINE") == "1")
    STATE.update(sim=sim, running=True)
    agents.restore_feed()  # the agents' history survives a restart
    threading.Thread(target=governance.verify_chain, daemon=True).start()  # warm the chain check before the first screen asks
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
OPEN_API = {"/api/login", "/api/users"}  # everything else needs a signed-in user, viewer at least

from . import rag_api  # noqa: E402  (engineering documents: search, grounded answers, page previews)

app.include_router(rag_api.router)


def demo_controls() -> bool:
    """Moving the plant clock is a demo tool. Off unless PLANT_DEMO_CONTROLS=1."""
    return os.environ.get("PLANT_DEMO_CONTROLS", "0") == "1"


@app.middleware("http")
async def require_login(request: Request, call_next):
    p = request.url.path
    if (p.startswith("/api/") and p not in OPEN_API and os.environ.get("PLANT_REQUIRE_LOGIN", "1") == "1"
            and not auth.who(request.headers.get("authorization")).get("id")):
        return JSONResponse({"detail": "צריך להתחבר"}, status_code=401)
    return await call_next(request)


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


def _models() -> dict:
    from . import router

    return {"large": router.LARGE, "small": router.SMALL, "routing": os.environ.get("PLANT_ROUTING", "1") == "1",
            "rules": [n for n, _ in router.RULES] + ["suspected_injection", "long_question"],
            "daily_budget_usd": config.DAILY_BUDGET_USD}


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
            "airtable": workorders.airtable_enabled(), "cmms": workorders.cmms_mode(), "max_level": config.MAX_LEVEL,
            "demo_controls": demo_controls(), "offline": os.environ.get("PLANT_OFFLINE") == "1",
            "models": _models(),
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


@app.get("/api/energy")
def energy_calc(flow_m3_h: float | None = None, hours_per_day: float | None = None, sec_kwh_m3: float | None = None,
                sec_target: float | None = None, price_ils_kwh: float | None = None):
    """Energy calculator. Missing inputs are taken from the simulated plant's last 7 days and the example tariff."""
    from . import hub

    pr = T("production_summary", days=7)
    base = {"flow_m3_h": round(pr["production_m3"] / (7 * 24 * max(0.01, (pr.get("availability_pct") or 100) / 100)), 1),
            "hours_per_day": round(24 * (pr.get("availability_pct") or 100) / 100, 1), "sec_kwh_m3": pr.get("sec_kwh_m3") or 0,
            "price_ils_kwh": config.ENERGY_TARIFF_ILS_KWH}
    base["sec_target"] = round(base["sec_kwh_m3"] * 0.97, 2)
    got = {k: v for k, v in {"flow_m3_h": flow_m3_h, "hours_per_day": hours_per_day, "sec_kwh_m3": sec_kwh_m3,
                             "sec_target": sec_target, "price_ils_kwh": price_ils_kwh}.items() if v is not None}
    inp = base | got
    try:
        out = hub.energy(**inp)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return out | {"inputs": inp, "from_plant": base, "tariff_is_example": "price_ils_kwh" not in got}


@app.get("/api/audit")
def audit(n: int = 25, all: bool = False, authorization: str | None = Header(None)):
    """The dashboard's own refresh reads are logged too, but hidden by default so people see
    what the assistant, the agents and the users did."""
    _need(authorization, "operator")
    recs = governance.tail(n if all else n * 40)
    if not all:
        recs = [r for r in recs if r.get("caller") != "dashboard"][:n]
    return {"records": recs, "chain": governance.verify_chain(), "hides_dashboard_reads": not all}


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
        r = tools.call("propose_work_order", body.model_dump(), caller=f"dashboard:{u['name']}:{u['role']}",
                       actor=u["name"], source="human")
        if not r.get("duplicate"):  # the critic reviews every new order before an engineer sees it
            threading.Thread(target=agents.review_order, args=(r["id"], _sim_now()), daemon=True).start()
        return r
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
        raise HTTPException(423, "השבתת AI פעילה: אישורים מושבתים עד שמהנדס מפעיל מחדש")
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


def _sim_now() -> str:
    return STATE["sim"].clock.replace(tzinfo=None).isoformat(timespec="minutes")


# ---------- agents and decisions ----------
@app.get("/api/agents")
def agents_feed(n: int = 25):
    return {"roster": agents.roster(STATE["sim"].clock), "feed": governance.mask(agents.feed(n)),
            "sim_time": _sim_now()}


@app.get("/api/agents/center")
def agents_center():
    """The eight AI components with what each did: runs and cost counted from the logs, quality from the evals."""
    from . import hub

    calls: dict = {}
    for r in guard.asks():
        k = r.get("agent") or "assistant"
        c = calls.setdefault(k, {"calls": 0, "usd": 0.0, "last": None})
        c["calls"] += 1
        c["usd"] += r.get("cost_usd") or 0
        c["last"] = r.get("ts")
    tools_used: dict = {}
    for r in governance.tail(100000):  # the whole log: the screens' refresh reads crowd out real uses in any window
        if r.get("caller") != "dashboard":  # the screens' own refresh reads are not uses
            tools_used[r["tool"]] = tools_used.get(r["tool"], 0) + 1
    tools_used["injection_screen"] = tools_used.get("injection_screen", 0) + tools_used.get("injection_screen_llm", 0)
    try:
        ag = json.loads((config.ROOT / "evals" / "agent_eval.json").read_text(encoding="utf-8"))
    except Exception:
        ag = {}
    gw = ag.get("grounded_writing", {})
    q = hub.quality()
    runs = {a["id"]: a["runs"] for a in agents.roster(STATE["sim"].clock)}
    c = lambda k: {kk: (round(v, 4) if kk == "usd" else v) for kk, v in calls.get(k, {"calls": 0, "usd": 0.0, "last": None}).items()}  # noqa: E731
    return {
        "calls": {k: c(k) for k in ("assistant", "shift_briefer", "wo_drafter")},
        "runs": runs, "tools_used": {k: tools_used.get(k, 0) for k in ("docs_ask", "compare_quotes", "review_contract", "injection_screen")},
        "eval": {"assistant": q.get("worst_pass_pct"), "scenarios": q.get("scenarios"),
                 "shift_briefer": (gw.get("shift_brief") or {}).get("grounded_pct"),
                 "wo_drafter": (gw.get("wo_rationale") or {}).get("grounded_pct"),
                 "decision_points": (ag.get("decision_replay") or {}).get("points"),
                 "decision_violations": (ag.get("decision_replay") or {}).get("violations")},
        "killed": guard.killed(), "over_budget": guard.over_budget(),
    }


@app.post("/api/agents/run/{agent_id}")
def agents_run(agent_id: str, authorization: str | None = Header(None)):
    """Run one agent now (an operator asks for a fresh briefing or a check)."""
    u = _need(authorization, "operator")
    governance.audit("agent_run", {"agent": agent_id, "by": u["name"]}, None, "human", 0)
    if agent_id == "shift_briefer":
        return agents.shift_brief(_sim_now())
    if agent_id == "wo_drafter":
        if guard.killed():
            raise HTTPException(423, "ה-AI מושבת")
        return {"drafted": agents.draft_orders(_sim_now())}
    raise HTTPException(404, "אין סוכן כזה")


@app.get("/api/decisions")
def decisions_view():
    from .historian import open_ro

    con = open_ro()
    try:
        return governance.mask(decisions.all_decisions(con, workorders.list_orders()))
    finally:
        con.close()


class ChooseIn(BaseModel):
    decision: str = Field(min_length=1, max_length=40)
    option: int = Field(ge=0, le=5)


@app.post("/api/decisions/choose")
def choose(body: ChooseIn, authorization: str | None = Header(None)):
    """A person picks an option. The numbers are recomputed here, never taken from the browser.
    Picking a repair or a clean becomes a PENDING work order that the critic checks and an engineer approves."""
    from .historian import open_ro

    u = _need(authorization, "operator")
    con = open_ro()
    try:
        ds = decisions.all_decisions(con, workorders.list_orders())["decisions"]
    finally:
        con.close()
    d = next((x for x in ds if x["id"] == body.decision), None)
    if not d or body.option >= len(d["options"]):
        raise HTTPException(404, "ההחלטה השתנתה או לא קיימת. רענן את המסך")
    o = d["options"][body.option]
    governance.audit("decision_choice", {"decision": d["id"], "option": o["label"], "recommended": body.option == d["recommend"],
                                         "by": u["name"]}, None, "human", 0)
    nums = (f"ייצור שאבד {o['lost_m3']} קוב, אנרגיה עודפת עד אז ₪{round(o['energy_ils_until'] or 0)}"
            if o.get("lost_m3") is not None else "")
    order = None
    if d["kind"] == "pump" and o.get("days") is not None:
        order = {"train": d["train"], "kind": "pump_inspection", "priority": "high" if o["days"] == 0 else "medium",
                 "title": f"בדיקת משאבת לחץ גבוה · קו {d['train']} · {o['label']}",
                 "details": f"{d['why']} נבחר: {o['label']}. {nums}."}
    elif d["kind"] == "cip":
        order = {"train": d["train"], "kind": "cip", "priority": "medium",
                 "title": f"ניקוי CIP לקו {d['train']} ב-{o['date']} ({o['label']})",
                 "details": f"{d['why']} נבחר: {o['label']}, {o['date']}. {nums}. "
                            f"ממוצע שבועי {o['week_avg_pct_of_commitment']}% מההתחייבות."}
    result = None
    if order:
        if guard.killed():
            raise HTTPException(423, "ה-AI מושבת: לא נפתחות הצעות")
        result = tools.call("propose_work_order", {**order, "details": order["details"][:1900]},
                            caller=f"dashboard:{u['name']}:{u['role']}", actor=u["name"], source="human")
        if not result.get("duplicate"):
            threading.Thread(target=agents.review_order, args=(result["id"], _sim_now()), daemon=True).start()
    return {"decision": d["id"], "chosen": o["label"], "order": result,
            "note": "נרשם ביומן. " + ("נפתחה הצעה שממתינה לאישור מהנדס." if result and not result.get("duplicate")
                                      else result["note"] if result else "אין פעולה לבצע, רק תיעוד ההחלטה.")}


@app.get("/api/whatif")
def whatif(train: str = "B", days: float = 10):
    """CIP on a chosen day: cost, overlap, commitment. Deterministic, no model."""
    from .historian import open_ro

    if train not in ("A", "B") or not 0 <= days <= 90:
        raise HTTPException(400, "bad train or days")
    con = open_ro()
    try:
        return decisions.cip_option(con, train, days)
    finally:
        con.close()


@app.post("/api/advance")
def advance_api(hours: int = 24, authorization: str | None = Header(None)):
    u = _need(authorization, "operator")
    if not demo_controls():
        raise HTTPException(403, "הזזת שעון המתקן היא כלי הדגמה בלבד (PLANT_DEMO_CONTROLS=1)")
    if not 1 <= hours <= 72:
        raise HTTPException(400, "1 to 72 hours")
    done = advance(hours)
    governance.audit("advance", {"hours": hours, "done": done, "by": u["name"]}, None, "human", 0)
    return {"advanced_hours": done, "clock": _sim_now(), "stopped": done < hours}


class ProcApproveIn(BaseModel):
    rfq: str = Field(min_length=1, max_length=40)
    supplier: str = Field(min_length=1, max_length=120)
    weights: dict[str, float] = {}


@app.post("/api/procurement/approve")
def procurement_approve(body: ProcApproveIn, authorization: str | None = Header(None)):
    """An engineer approves a supplier recommendation for the purchasing team. Nothing is ordered
    and no supplier is contacted: the record goes to the audit log and to a local decisions file."""
    u = _need(authorization, "engineer")
    q = T("compare_quotes", rfq_id=body.rfq)
    s = next((x for x in q.get("quotes", []) if x["supplier"] == body.supplier), None)
    if not s:
        raise HTTPException(404, "ספק לא נמצא בהצעות")
    if not s["compliant"]:
        raise HTTPException(409, "הספק לא עומד במפרט, ולכן אי אפשר לאשר אותו")
    rec = {"rfq": body.rfq, "supplier": body.supplier, "total_ils": s["total_ils"], "weights": body.weights,
           "by": u["name"], "at": time.strftime("%Y-%m-%dT%H:%M")}
    with (config.DATA_DIR / "procurement_decisions.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    governance.audit("procurement_approve", rec, None, "human", 0)
    return {"ok": True, "note": "אושר להמשך טיפול ברכש. לא נשלחה הזמנה ולא נוצר קשר עם ספק."}


@app.get("/api/procurement/score")
def procurement_score(rfq: str = "RFQ-2026-031", price: float = 35, tco: float = 20, delivery: float = 20,
                      warranty: float = 20, risk: float = 10):
    from . import procurement

    try:
        return procurement.score_quotes(rfq, {"price": price, "tco": tco, "delivery": delivery, "warranty": warranty, "risk": risk})
    except ValueError as e:
        raise HTTPException(404, str(e))


class ProcRequestIn(BaseModel):
    rfq: str = Field(min_length=1, max_length=40)
    weights: dict[str, float] = {}


@app.post("/api/procurement/request")
def procurement_request(body: ProcRequestIn, authorization: str | None = Header(None)):
    """Send the recommendation to the approval center. The scores are recomputed here, not taken from the page."""
    from . import approvals, procurement

    u = _need(authorization, "operator")
    r = procurement.score_quotes(body.rfq, body.weights)
    rec = r["recommendation"]
    if not rec:
        raise HTTPException(409, "אין הצעה שעומדת במפרט: אין מה להמליץ")
    best = next(x for x in r["rows"] if x["supplier"] == rec["supplier"])
    ev = rec["why"] + [f"{x['supplier']}: ציון {x['score']}, ₪{x['total_ils']:,.0f}, "
                       + ("פער קריטי: " + "; ".join(x["critical_gaps"]) if x["critical_gaps"] else "עומד במפרט") for x in r["rows"]]
    out = approvals.create("procurement", "השוואת הצעות ספק", u["name"], f"המלצת ספק ל-{r['rfq']}: {rec['supplier']}",
                           f"{r['title']}. מומלץ {rec['supplier']} ({rec['score']}) לפי משקלים {r['weights']}.", ev,
                           best["risk_level"], [r["rfq"], rec["supplier"]],
                           "העברת ההמלצה לצוות הרכש להמשך טיפול. בלי הזמנה ובלי פנייה לספק.", ref=r["rfq"])
    governance.audit("procurement_request", {"rfq": r["rfq"], "supplier": rec["supplier"], "by": u["name"]}, out, "human", 0)
    return out


@app.get("/api/approvals")
def approvals_view():
    from . import approvals

    return governance.mask(approvals.queue())


class VerdictIn(BaseModel):
    verdict: str = Field(pattern="^(approve|reject|return)$")
    note: str = Field(default="", max_length=1000)


@app.post("/api/approvals/{item}/decide")
def approvals_decide(item: str, body: VerdictIn, authorization: str | None = Header(None)):
    from . import approvals

    u = _need(authorization, "engineer")
    if body.verdict == "approve" and guard.killed():
        raise HTTPException(423, "ה-AI מושבת: אישורים מושבתים עד שמהנדס מפעיל מחדש")
    try:
        r = approvals.decide(item, body.verdict, u["name"], body.note)
    except KeyError:
        raise HTTPException(404, "בקשה לא נמצאה")
    except PermissionError as e:
        raise HTTPException(409, str(e))
    if item.startswith("ap-") and r.get("kind") == "procurement" and r.get("status") == "APPROVED":
        with (config.DATA_DIR / "procurement_decisions.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"item": item, "title": r["title"], "by": u["name"], "at": r["decided_at"]}, ensure_ascii=False) + "\n")
    governance.audit("approval_decision", {"item": item, "verdict": body.verdict, "note": body.note[:200], "by": u["name"]},
                     None, "human", 0)
    return governance.mask(r)


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@app.post("/api/approvals/{item}/comment")
def approvals_comment(item: str, body: CommentIn, authorization: str | None = Header(None)):
    from . import approvals

    u = _need(authorization, "operator")
    approvals.add_comment(item, u["name"], body.text)
    governance.audit("approval_comment", {"item": item, "by": u["name"]}, None, "human", 0)
    return {"ok": True}


# ---------- management views ----------
@app.get("/api/portfolio")
def portfolio_view():
    from . import hub
    from .historian import open_ro

    con = open_ro()
    try:
        return hub.portfolio(con)
    finally:
        con.close()


@app.post("/api/portfolio/{item_id}/stage")
def portfolio_stage(item_id: str, body: dict, authorization: str | None = Header(None)):
    """Move an initiative one stage. A portfolio decision, so an engineer makes it, and it is audited."""
    from . import hub

    u = _need(authorization, "engineer")
    try:
        r = hub.move_stage(item_id, int(body.get("step", 0)), u["name"])
    except KeyError:
        raise HTTPException(404, "אין יוזמה כזו")
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))
    governance.audit("portfolio_stage", {"id": item_id, "to": r["stage"], "by": u["name"]}, None, "human", 0)
    return r


@app.post("/api/portfolio/idea")
def portfolio_idea(body: dict, authorization: str | None = Header(None)):
    """Anyone from operator up can submit an idea. It is scored by the same written formula."""
    from . import hub

    u = _need(authorization, "operator")
    try:
        item = hub.add_idea(body, u["name"])
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))
    governance.audit("submit_idea", {"id": item["id"], "name": item["name"], "by": u["name"]}, None, "human", 0)
    return item


@app.get("/api/exec")
def exec_view():
    from . import hub
    from .historian import open_ro

    con = open_ro()
    try:
        dv = decisions.all_decisions(con, workorders.list_orders())
        return governance.mask(hub.executive(con, dv, guard.ops_metrics(), agents.feed(20)))
    finally:
        con.close()


@app.get("/api/equipment/pump/{train}")
def pump_view(train: str, days: int = 10):
    """One high-pressure pump: five signals against the commissioning baseline, plus its open findings."""
    from . import analytics as an
    from .historian import open_ro

    if train not in ("A", "B") or not 3 <= days <= 60:
        raise HTTPException(400, "bad train or days")
    con = open_ro()
    try:
        t = an.pump_telemetry(con, train, days)
        t["findings"] = [f for f in an.anomalies(con, days=30)["findings"] if f["train"] == train and f["kind"] == "pump_efficiency"]
    finally:
        con.close()
    governance.audit("pump_telemetry", {"train": train, "days": days}, None, "dashboard", 0)
    return t


@app.get("/api/roi")
def roi_view(employees: float = 40, hours_per_month: float = 6, hourly_cost: float = 180, adoption_pct: float = 60,
             development: float = 250000, model_per_month: float = 1500, infra_per_month: float = 2000,
             maintenance_per_month: float = 3000):
    from . import hub

    p = dict(employees=employees, hours_per_month=hours_per_month, hourly_cost=hourly_cost, adoption_pct=adoption_pct,
             development=development, model_per_month=model_per_month, infra_per_month=infra_per_month,
             maintenance_per_month=maintenance_per_month)
    try:
        return {s: hub.roi(p, s) for s in hub.SCENARIOS}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/tools")
def tool_registry():
    return [{"name": t.name, "description": t.description, "level": t.level, "read_only": t.read_only,
             "agents": sorted(a for a, s in guard.AGENT_SCOPES.items() if t.name in s)} for t in tools.TOOLS]


@app.post("/api/demo/reset")
def demo_reset(authorization: str | None = Header(None)):
    from . import hub

    u = _need(authorization, "operator")
    if not demo_controls():
        raise HTTPException(403, "איפוס הוא כלי הדגמה בלבד (PLANT_DEMO_CONTROLS=1)")
    r = hub.reset_demo()
    governance.audit("demo_reset", {"by": u["name"], **r}, None, "human", 0)
    return r


@app.get("/api/ops")
def ops():
    return guard.ops_metrics() | {"kill": guard.status(), "audit_chain": governance.verify_chain()}


@app.get("/api/governance")
def governance_view():
    """One read for the governance screen: who may do what, what the models cost, what is classified how.
    Every figure here is counted from the logs, the registry or the document catalog."""
    from . import approvals, hub

    by_model: dict = {}
    for r in guard.asks():
        m = by_model.setdefault(r.get("model") or "?", {"usd": 0.0, "requests": 0})
        m["usd"] += r.get("cost_usd") or 0
        m["requests"] += 1
    cat = json.loads((config.ROOT / "data" / "docs" / "catalog.json").read_text(encoding="utf-8"))["documents"]
    levels: dict = {}
    for d in cat:
        levels[d.get("level", "internal")] = levels.get(d.get("level", "internal"), 0) + 1
    q = hub.quality()
    return {
        "agents": [a | {"tools": sorted(guard.AGENT_SCOPES.get(a["id"], set()))} for a in agents.ROSTER],
        "scoped_pairs": sum(len(v) for v in guard.AGENT_SCOPES.values()),
        "tool_count": len(tools.TOOLS), "write_tools": sum(1 for t in tools.TOOLS if not t.read_only),
        "cost_by_model": [{"model": k, "usd": round(v["usd"], 4), "requests": v["requests"]}
                          for k, v in sorted(by_model.items(), key=lambda kv: -kv[1]["usd"])],
        "approvals": approvals.queue()["counts"],
        "levels": levels, "documents": len(cat),
        "grounding_pct": q.get("grounding_pct"), "agents_grounded_pct": q.get("agents_grounded_pct"),
        "decision_violations": q.get("decision_violations"),
    }


@app.get("/api/legal")
def legal_view():
    """The contract against the written playbook, plus which clauses speak to an AI system
    (the same pattern list the guard uses; read here without logging, it is a page view)."""
    from . import procurement

    c = procurement.review_contract("CTR-OM-2026-07")
    for f in c["findings"]:
        f["injection"] = sorted({m.group(0) for m in guard._rx.finditer(f.get("text") or "")})
    pb = json.loads((config.ROOT / "data" / "procurement.json").read_text(encoding="utf-8"))["playbook"]
    TOP = {"response_time": "זמן תגובה", "liability_cap": "תקרת אחריות", "payment_terms": "תנאי תשלום", "penalty": "פיצוי מוסכם",
           "termination": "סיום הסכם", "data_access": "גישה למערכות"}
    rules = [{"topic": k, "topic_he": TOP.get(k, k),
              "rule": ("אסור: גישה מרחוק לבקרה" if "forbidden" in v else f"{'עד' if 'max' in v else 'לפחות'} {v.get('max', v.get('min'))} {v.get('unit', '')}"),
              "why": v.get("why")} for k, v in pb.items()]
    return c | {"rules": rules, "topics_he": TOP}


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
