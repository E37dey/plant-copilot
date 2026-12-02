"""Finance screen: budget against actual, variance analysis, forecast and a monthly report draft (see finance.py).

Mounted by web.py by name. The app's middleware already refuses /api/* without a signed-in user. Reading
and the CSV are open to every signed-in role; sending the report draft to management is a request in the
approvals center, for an operator or an engineer, and the person who sent it cannot approve it. Nothing
leaves the system. Every write and every export is in the audit log. No language model.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from . import approvals, auth, finance, governance, guard

router = APIRouter(prefix="/api/finance", tags=["finance"])


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _operator(request: Request, what: str) -> dict:
    u = _user(request)
    if not guard.role_ok(u.get("role"), "operator"):
        raise HTTPException(403, f"{what}: מפעיל או מהנדס")
    return u


def _view() -> dict:
    v = finance.view()
    if not v.get("available"):
        raise HTTPException(503, v.get("missing", "הנתונים לא זמינים"))
    return v


def _num(item_id: str) -> int:
    try:
        return int(item_id.split("-", 1)[1])
    except (IndexError, ValueError):
        return 0


def _last_request(report: dict) -> dict | None:
    """The latest request for this report month (open or decided), so the screen can say so. The ref carries the
    plant hour of the numbers (finance:2026-11@2026-11-25T16:00): `same` says whether it holds the numbers on screen."""
    q = approvals.queue()
    mine = [it for it in q["pending"] + q["history"] if it.get("kind") == "finance_report"
            and (it.get("ref") or "").split("@")[0] == f"finance:{report['period']}"]
    if not mine:
        return None
    same = [it for it in mine if it.get("ref") == report["ref"]]
    it = max(same or mine, key=lambda x: _num(x["id"]))
    ref = it.get("ref") or ""
    return {"id": it["id"], "status": it["status"], "status_he": it["status_he"], "reviewer": it.get("reviewer"),
            "as_of": ref.split("@")[1] if "@" in ref else None, "same": ref == report["ref"]}


@router.get("")
async def get_finance(request: Request):
    u = _user(request)
    v = await run_in_threadpool(finance.view)
    if not v.get("available"):
        return {"available": False, "missing": v.get("missing")}
    return governance.mask(v | {"can_send": guard.role_ok(u.get("role"), "operator"), "request": _last_request(v["report"])})


@router.get("/variance.csv")
def variance_csv(request: Request, period: str = "all"):
    u = _user(request)
    v = _view()
    try:
        body = finance.variance_csv(v, period[:20])
    except LookupError as e:
        raise HTTPException(404, str(e))
    governance.audit("finance_csv", {"period": period[:20], "by": u.get("name")}, {"bytes": len(body)}, "human", 0)
    name = f"variance_{v['year']}_{period[:20]}.csv".replace(":", "-")
    return Response(body, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/report")
def send_report(request: Request):
    """The draft becomes a request of kind finance_report. One open request per report month and set of numbers: the
    ref holds the plant hour, so the same numbers are never sent twice, and a new send is possible once they change."""
    u = _operator(request, "שליחת הדוח לאישור הנהלה")
    t0 = time.perf_counter()
    v = _view()
    rp = v["report"]
    p = next(x for x in v["periods"] if x["key"] == rp["period"])
    t, e = p["total"], p["energy"]
    sg = finance._sg
    evidence = [
        f"המספרים נכונים לשעון המתקן {rp['as_of'].replace('T', ' ')}",
        f"סה\"כ {finance._ils(t['actual'])} מול תקציב {finance._ils(t['budget'])}, סטייה {sg(t['variance'])}",
        f"אנרגיה: כמות {sg(e['volume'])}, נצילות {sg(e['efficiency'])}, מחיר {sg(e['price'])}. סכום שלושתם: {sg(e['variance'])}",
        f"אנרגיה מחושבת: {e['kwh']:,} kWh ({e['v_actual']:,} m³ × {e['sec_actual']:.3f} kWh/m³), כל שעה בתעו\"ז הרשמי שלה "
        f"({v['tariff']['level_he']}, רכיב אנרגיה בלבד), בממוצע {e['rate_actual']:.4f} ₪/kWh",
        f"תקציב האנרגיה: תעריף הלוח פחות {abs(e['budget_adj_pct']):g}% (הנחה לדוגמה), בממוצע {e['rate_budget']:.4f} ₪/kWh",
        "כימיקלים, אחזקה, כוח אדם ואחר: ספר חשבונות לדוגמה (סינתטי)",
    ]
    if v.get("forecast"):
        fc = v["forecast"]
        f = fc["total"]
        evidence.append(f"תחזית לתקופה {fc['from_label']} עד 31.12: {finance._ils(f['point'])}, טווח {finance._ils(f['low'])} עד "
                        f"{finance._ils(f['high'])} (הערכה)")
    if p.get("pump"):
        pu = p["pump"]
        evidence.append(f"ממצא אחזקה: משאבה בקו {pu['train']}, בעלייה עד כ-{pu['pct_now']:.1f}% מעל המודל מאז {pu['since']}. "
                        f"בתקופה כ-{pu['kwh']:,} kWh עודפים, כ-{finance._ils(pu['ils'])} בתעריף לפי שעה (הערכה)")
    risk = "בינוני" if (t["variance_pct"] or 0) > 5 else "נמוך"
    action = "העברת טיוטת הדוח להנהלה לעיון, כמסמך פנימי. שום דבר לא נשלח מחוץ למערכת."
    affected = ["הנהלה", f"דוח {rp['period_he']}"]
    out = approvals.create("finance_report", "כספים: תקציב מול ביצוע", u["name"], rp["title"], rp["text"], evidence,
                           risk, affected, action, ref=rp["ref"])
    governance.audit("finance_report_request", {"period": rp["period"], "by": u["name"], "item": out["id"],
                                                "duplicate": bool(out.get("duplicate"))}, None, "human", (time.perf_counter() - t0) * 1000)
    return out | {"title": rp["title"], "request": rp["text"], "evidence": evidence, "risk": risk, "action": action, "affected": affected,
                  "created": not out.get("duplicate")}
