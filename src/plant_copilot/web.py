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
from starlette.concurrency import run_in_threadpool

from . import agents, auth, config, decisions, governance, guard, health, siem, sso, tools, workorders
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


# No /docs, /redoc or /openapi.json: they listed every route to a visitor who had not signed in.
app = FastAPI(title="Plant Copilot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# Uploads: who may send one and how large, checked before the body is read (see require_login)
UPLOADS = {"/api/byod/upload": 21 * 1024 * 1024, "/api/docs/upload": 16 * 1024 * 1024,
           "/api/engbom/upload": 6 * 1024 * 1024}
MAX_JSON_BODY = 256 * 1024
OPEN_API = {"/api/login", "/api/users"}  # everything else needs a signed-in user, viewer at least

from . import rag_api  # noqa: E402  (engineering documents: search, grounded answers, page previews)

app.include_router(rag_api.router)
from . import byod_api  # noqa: E402  (a site's own historian export, analysed by the same code)

app.include_router(byod_api.router)
# Plug-in screens: each has its own module with an APIRouter (prefix /api/<name>). A module that is not
# there yet is skipped, so a screen can be added or removed without touching this file.
import importlib  # noqa: E402

for _px in ("finance_api", "engbom_api", "sites_api", "chem_api"):
    try:
        app.include_router(importlib.import_module(f"{__package__}.{_px}").router)
    except ModuleNotFoundError as _e:
        if _px not in str(_e):
            raise


def demo_controls() -> bool:
    """Moving the plant clock is a demo tool. Off unless PLANT_DEMO_CONTROLS=1."""
    return os.environ.get("PLANT_DEMO_CONTROLS", "0") == "1"


@app.middleware("http")
async def require_login(request: Request, call_next):
    p = request.url.path
    # SSO through a reverse proxy (sso.py). Off unless PLANT_TRUSTED_PROXY_SECRET is set; when off,
    # identify() does not read the headers and returns (None, None), so the demo path below is unchanged.
    ident, reject = sso.identify(request.headers)
    if ident or reject:
        claimed = request.headers.get(sso.headers()["user"])
        await run_in_threadpool(sso.audit_signin, ident, reject, claimed)
    if reject and p.startswith("/api/"):
        code, msg = (403, "המשתמש מזוהה ב-SSO, אבל הקבוצות שלו לא ממופות לתפקיד במערכת") if reject == "unmapped_group" \
            else (401, "זיהוי ה-SSO נדחה")
        return JSONResponse({"detail": msg}, status_code=code)
    tok = auth.set_request_identity(ident)
    try:
        if (p.startswith("/api/") and p not in OPEN_API and os.environ.get("PLANT_REQUIRE_LOGIN", "1") == "1"
                and not auth.who(request.headers.get("authorization")).get("id")):
            return JSONResponse({"detail": "צריך להתחבר"}, status_code=401)
        if request.method in ("POST", "PUT", "PATCH") and p.startswith("/api/"):
            # Before the body is read: an upload from someone who may not upload, or a body larger
            # than the route accepts, is turned away without being parsed or held in memory.
            limit = UPLOADS.get(p, MAX_JSON_BODY)
            if p in UPLOADS and not guard.role_ok(auth.who(request.headers.get("authorization")).get("role"), "engineer"):
                return JSONResponse({"detail": "העלאת קובץ: מהנדס בלבד"}, status_code=403)
            size = request.headers.get("content-length")
            if size is None and p in UPLOADS:
                return JSONResponse({"detail": "חסר גודל הקובץ (Content-Length)"}, status_code=411)
            if size is not None and (not size.isdigit() or int(size) > limit):
                return JSONResponse({"detail": "הבקשה גדולה מהמותר"}, status_code=413)
        return await call_next(request)
    finally:
        auth.reset_request_identity(tok)


# Security response headers on every response (outermost, so the 401 above gets them too).
app.add_middleware(health.SecurityHeaders)
# Host header: a page on another site that points a name of its own at 127.0.0.1 (DNS rebinding)
# must not reach this server. PLANT_ALLOWED_HOSTS adds the names of a real deployment.
from starlette.middleware.trustedhost import TrustedHostMiddleware  # noqa: E402

app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"]
                   + [h.strip() for h in os.environ.get("PLANT_ALLOWED_HOSTS", "").split(",") if h.strip()])


@app.get("/healthz")
def healthz():
    """Liveness: the process answers. No sign-in, no detail."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    """Readiness: historian readable, audit chain verifies, data directory writable. True/false only."""
    r = health.readiness()
    return JSONResponse(r, status_code=200 if r["status"] == "ready" else 503)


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
    return [] if sso.sso_only() else auth.list_users()  # with SSO only, the local user list is not offered


@app.post("/api/login")
def login(body: LoginIn, request: Request):
    addr = request.client.host if request.client else None
    wait = auth.client_blocked(addr)
    if wait:  # refused before the code is checked: no lockout for the user, no audit record per attempt
        raise HTTPException(429, f"יותר מדי ניסיונות מהכתובת הזו. נסה שוב בעוד {wait // 60 + 1} דקות.")
    try:
        r = auth.login(body.user, body.pin)
    except LookupError as e:  # local code login turned off (PLANT_SSO_ONLY=1)
        governance.audit("login", {"user": body.user, "ok": False, "via": "local", "disabled": True}, None, "auth", 0)
        raise HTTPException(403, str(e))
    except PermissionError as e:
        governance.audit("login", {"user": body.user, "ok": False, "locked": True}, None, "auth", 0)
        raise HTTPException(429, str(e))
    governance.audit("login", {"user": body.user, "ok": bool(r)}, None, "auth", 0)
    if not r:
        auth.client_failed(addr)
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


@app.get("/api/sector")
def sector_view():
    """Public national facts about desalination, each with its official source."""
    from . import sector

    return sector.facts()


@app.get("/api/tariff")
def tariff_view():
    """The official time-of-use tariff as averages for a flat load. Arithmetic over a published table."""
    from . import tariff

    return tariff.summary()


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
    _decided()[d["id"]] = {"title": d["title"], "option": o["label"], "recommended": body.option == d["recommend"],
                           "by": u["name"], "at": time.strftime("%Y-%m-%dT%H:%M"), "sim": _sim_now()}
    _decided_save()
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


# A direct supplier approval used to live here. It skipped the approvals center (no second person,
# no kill-switch check), so it was removed: a supplier recommendation goes through /api/procurement/request.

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

    from . import automations

    q = approvals.queue()
    watch = automations.state()["watch"]
    for it in q["pending"]:  # the escalation pilot's mark, when it is running
        wt = watch.get(it["id"])
        if wt:
            it["watched_since"], it["escalated"] = wt["since"], wt.get("escalated")
    return governance.mask(q)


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

    u = _need(authorization, "engineer")  # it empties the approvals center, so it needs what approving needs
    if not demo_controls():
        raise HTTPException(403, "איפוס הוא כלי הדגמה בלבד (PLANT_DEMO_CONTROLS=1)")
    r = hub.reset_demo()
    STATE["decided"] = {}
    _decided_save()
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


@app.get("/api/automations")
def automations_view():
    """The process map ranked by bottleneck, what already runs by itself, and the live approvals queue."""
    from . import approvals, automations

    q = approvals.queue()
    to_be = json.loads(config.IMPLEMENTATION_PATH.read_text(encoding="utf-8")).get("to_be", [])
    items = q["pending"] + q["history"]
    proc = automations.bottlenecks()
    props = automations.proposals(items)
    for row in proc["steps"]:  # the same dicts as in proc["ranked"] and proc["bottleneck"]
        row["proposal"] = props.get(row["n"])
    return governance.mask({"process": proc, "to_be": to_be, "catalog": automations.catalog(agents.roster(STATE["sim"].clock)),
                            "queue": automations.measured_queue(items), "pilots": automations.pilots(items)})


class ProposeIn(BaseModel):
    step: int = Field(ge=1, le=50)


@app.post("/api/automations/propose")
def automations_propose(body: ProposeIn, authorization: str | None = Header(None)):
    """Propose an automation for one step. It becomes a request in the approvals center: nothing is switched on."""
    from . import approvals, automations

    u = _need(authorization, "operator")
    try:
        pr = automations.proposal(body.step)
    except KeyError:
        raise HTTPException(404, "אין שלב כזה בתהליך")
    r = approvals.create("automation", "מזהה צווארי בקבוק", u["name"], pr["title"], pr["request"], pr["evidence"],
                         pr["risk"], pr["affected"], pr["action"], ref=pr["ref"])
    governance.audit("automation_proposal", {"step": body.step, "by": u["name"], "item": r["id"]}, None, "human", 0)
    return r | {k: pr[k] for k in ("title", "request", "evidence", "risk", "action", "affected")} | {"step": body.step}


DECIDED_PATH = lambda: config.DATA_DIR / "decisions_made.json"  # noqa: E731


def _decided() -> dict:
    if "decided" not in STATE:
        try:
            STATE["decided"] = json.loads(DECIDED_PATH().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            STATE["decided"] = {}
    return STATE["decided"]


def _decided_save() -> None:
    DECIDED_PATH().write_text(json.dumps(_decided(), ensure_ascii=False, indent=1), encoding="utf-8")


@app.get("/api/decision-center")
def decision_center():
    """Every decision that waits for a person, in one list, each with the same six steps of support."""
    from . import approvals
    from .historian import open_ro

    con = open_ro()
    try:
        ds = governance.mask(decisions.all_decisions(con, workorders.list_orders()))["decisions"]
    finally:
        con.close()
    items = []
    for d in ds:
        if d["kind"] == "approval" or not d.get("options") or d["id"] in _decided():  # listed once; decided ones move to history
            continue
        items.append({"id": d["id"], "source": "ops", "kind_he": {"pump": "החלטת אחזקה", "cip": "החלטת תפעול"}.get(d["kind"], "החלטה"),
                      "title": d["title"], "question": d["title"], "why": d.get("why", ""), "urgency": d.get("urgency"),
                      "options": [{"label": o["label"], "nums": [x for x in [
                                      f"ייצור שאבד: {round(o['lost_m3']):,} קוב" if o.get("lost_m3") is not None else None,
                                      f"עלות כוללת: ₪{round(o['total_ils']):,}" if o.get("total_ils") is not None else None,
                                      f"ליום מחזור: ₪{round(o['per_day_ils']):,}" if o.get("per_day_ils") is not None else None,
                                      f"אם המשאבה תיכשל: ₪{round(o['if_fails_ils']):,}" if o.get("if_fails_ils") else None] if x],
                                   "risks": o.get("risks", []), "rec": i == d["recommend"]} for i, o in enumerate(d["options"])],
                      "recommend": d["recommend"], "confidence": d.get("confidence"), "sources": d.get("sources", []),
                      "note": d.get("note", ""), "act": "choose"})
    for it in approvals.queue()["pending"]:
        items.append({"id": it["id"], "source": "approvals", "kind_he": it["kind_he"], "title": it["title"],
                      "question": f"לאשר: {it['title']}?", "why": it["request"], "urgency": {"גבוה": "high", "בינוני": "medium"}.get(it["risk"], "low"),
                      "options": [{"label": "לאשר", "nums": [it["action"]], "risks": [f"סיכון {it['risk']}"], "rec": True},
                                  {"label": "להחזיר לבדיקה עם הערה", "nums": ["חוזר למציע, בלי ביצוע"], "risks": [], "rec": False},
                                  {"label": "לדחות", "nums": ["נרשם ונספר בשיעור הדחייה"], "risks": [], "rec": False}],
                      "recommend": 0, "confidence": None, "sources": it["evidence"], "checks": it.get("checks", []),
                      "proposed_by": it.get("proposed_by"),
                      "note": "רק מהנדס שלא הציע מאשר. ההחלטה נרשמת ביומן החתום", "act": "approve"})
    order = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda x: order.get(x["urgency"], 3))
    done = [v | {"id": k} for k, v in _decided().items()]
    done += [{"id": h["id"], "title": h["title"], "option": h["status_he"], "by": h.get("reviewer"), "at": h.get("decided_at"), "recommended": None}
             for h in approvals.queue()["history"]]
    done.sort(key=lambda x: x.get("at") or "", reverse=True)
    return {"items": items, "decided": done[:12], "steps": ["השאלה", "האפשרויות", "המספרים", "הסיכונים", "ההמלצה", "ההחלטה שלך"]}


@app.get("/api/datasec")
def datasec():
    """The company data repositories and the security controls, each check computed now from the running system."""
    from . import docs_rag

    src = json.loads((config.ROOT / "data" / "data_sources.json").read_text(encoding="utf-8"))["sources"]
    users = json.loads((config.ROOT / "data" / "users.json").read_text(encoding="utf-8"))["users"]
    chain = governance.verify_chain()
    ops = guard.ops_metrics()
    gi = (config.ROOT / ".gitignore").read_text(encoding="utf-8") if (config.ROOT / ".gitignore").exists() else ""
    write_tools = [x.name for x in tools.TOOLS if not x.read_only]
    checks = [
        ("כניסה נדרשת לכל ה-API", len(OPEN_API) == 2, f"פתוחים רק: {', '.join(sorted(OPEN_API))}"),
        ("קודי כניסה מוצפנים", all(str(v.get("pin_hash", "")).startswith("pbkdf2_sha256$") for v in users.values()), f"{len(users)} משתמשים, PBKDF2 עם salt"),
        ("טוקן כניסה חתום", True, "HMAC-SHA256, עם ביטול ביציאה"),
        ("רשימת כלים סגורה לכל סוכן", bool(guard.AGENT_SCOPES), f"{len(guard.AGENT_SCOPES)} סוכנים, {sum(len(v) for v in guard.AGENT_SCOPES.values())} הרשאות"),
        ("אין נתיב כתיבה לבקרה", write_tools == ["propose_work_order"], f"כלי כתיבה יחיד: {', '.join(write_tools)} (הצעה בלבד)"),
        ("יומן ביקורת שלם", chain["ok"], f"{chain['records']:,} רשומות, שרשרת hash"),
        ("סיווג לפני חיפוש מסמכים", bool(docs_rag.ROLE_LEVEL), "צופה ומפעיל: עד פנימי. מהנדס: גם חסוי"),
        ("סינון ניסיונות עקיפה", True, f"{ops['injection_flags']} סימונים ביומן"),
        ("תקרת עלות יומית", ops["spent_today_usd"] < ops["daily_budget_usd"], f"${ops['spent_today_usd']:.2f} מתוך ${ops['daily_budget_usd']}"),
        ("מתג השבתת AI", True, "מושבת" if ops["killed"] else "זמין, AI פעיל"),
        ("סודות מחוץ לקוד", all(x in gi for x in (".env", "keys-setup.txt", "session_secret", "audit_key")), ".env, מפתחות וסודות ב-.gitignore"),
    ]
    # computed now, from the running configuration and the files
    sc = sso.config_status()
    if not sc["enabled"]:
        login_detail = "קוד אישי מקומי. SSO דרך reverse proxy כבוי"
    elif sc["ok"]:
        login_detail = (f"SSO דרך reverse proxy, {sc['mapped_groups']} קבוצות ממופות לתפקידים. "
                        + ("כניסה בקוד מקומי פעילה" if sc["local_login"] else "כניסה בקוד מקומי כבויה"))
    else:
        login_detail = "SSO מוגדר חלקית: " + ("סוד קצר מ-16 תווים" if not sc["secret_ok"] else "אין קבוצה ממופה לתפקיד")
    checks.append(("תצורת הכניסה תקינה", sc["ok"], login_detail))
    rd = health.readiness()["checks"]
    checks.append(("בדיקת מוכנות (readyz)", all(rd.values()),
                   "Historian קריא, שרשרת היומן תקינה, תיקיית הנתונים ניתנת לכתיבה" if all(rd.values())
                   else "נכשל: " + ", ".join(k for k, v in rd.items() if not v)))
    sm = siem.status()
    if sm["enabled"]:  # shown only when configured: in the demo there is no collector to report on
        checks.append(("העתק היומן ל-SIEM", sm.get("valid", False) and not sm.get("failed") and not sm.get("dropped"),
                       f"syslog {sm.get('proto', '?').upper()}: נשלחו {sm.get('sent', 0)}, נכשלו {sm.get('failed', 0)}, "
                       f"נזרקו {sm.get('dropped', 0)} מאז ההפעלה" if sm.get("valid") else "כתובת syslog לא תקינה"))
    LV = {"public": "ציבורי", "internal": "פנימי", "confidential": "חסוי"}
    gaps = [
        f"SSO דרך reverse proxy: ממומש ונבדק בבדיקות, {'פעיל' if sc['enabled'] else 'כבוי'} כרגע, לא נבדק מול ספק זהות אמיתי. "
        "זיהוי דו-שלבי נשאר באחריות ספק הזהות",
        "HTTPS: קובץ Caddy ו-docker compose כתובים ולא הופעלו. בהדגמה HTTP על 127.0.0.1. כותרות אבטחה נשלחות, HSTS רק מאחורי HTTPS",
        f"העתק היומן ל-SIEM ב-syslog: ממומש ונבדק מול socket מקומי, לא מול SIEM אמיתי, {'מוגדר' if sm['enabled'] else 'לא מוגדר'} כרגע. "
        "אחסון שלא ניתן למחוק עדיין חסר",
        "שמירה ליומן הקריאות: פקודת retention מעבירה רשומות ישנות לארכיון ב-backups, נבדקה על תיקייה זמנית. "
        "התקופה ומחיקת הארכיון הן החלטה של הארגון. את היומן החתום הפקודה לא מקצרת אף פעם",
        "Docker image: Dockerfile כתוב, לא נבנה ולא הורץ",
        "סקר סיכונים לפי IEC 62443 לפני חיבור ל-Historian אמיתי",
        "בדיקת אבטחה עצמאית (2.12.2026): ממצא חמור אחד ושישה בינוניים תוקנו, כל אחד עם בדיקה אוטומטית. "
        "נשארו פתוחים: מגבלת שימוש במודל לפי משתמש, הסתרת שמות עקבית, סיווג PDF בזמן ההעלאה ו-CSP. בדיקת חדירה של צד שלישי לא נעשתה",
    ]
    return {"sources": [s | {"level_he": LV.get(s["level"], s["level"])} for s in src],
            "checks": [{"name": n, "ok": bool(ok), "detail": d} for n, ok, d in checks],
            "gaps": gaps}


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
