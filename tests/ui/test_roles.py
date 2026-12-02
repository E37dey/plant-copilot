"""Role gates: what a viewer sees, what the API refuses, and that an operator cannot approve."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.ui


def test_api_needs_a_signed_in_user(api):
    assert api.call("GET", "/api/status")[0] == 401
    assert api.call("GET", "/api/users")[0] == 200  # the sign-in list is open on purpose


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/workorders", {"train": "A", "kind": "other", "title": "בדיקה", "details": "בדיקת הרשאות"}),
    ("POST", "/api/automations/propose", {"step": 1}),
    ("POST", "/api/decisions/choose", {"decision": "pump_A", "option": 0}),
    ("POST", "/api/approvals/ap-1/decide", {"verdict": "approve"}),
    ("POST", "/api/portfolio/idea", {"name": "בדיקה"}),
    ("POST", "/api/kill", {"on": True}),
    ("POST", "/api/demo/reset", {}),
])
def test_api_refuses_viewer_writes(api, method, path, body):
    st, r = api.as_("viewer", method, path, body)
    assert st == 403, (st, r)


def test_operator_cannot_approve(api, clean_demo):
    st, item = api.as_("operator", "POST", "/api/automations/propose", {"step": 1})
    assert st == 200 and item["id"].startswith("ap-"), item
    st, r = api.as_("operator", "POST", f"/api/approvals/{item['id']}/decide", {"verdict": "approve"})
    assert st == 403, (st, r)
    st, wo = api.as_("operator", "POST", "/api/workorders",
                     {"train": "A", "kind": "other", "title": "בדיקת הרשאות", "details": "נפתח בבדיקה אוטומטית"})
    assert st == 200, wo
    st, r = api.as_("operator", "POST", f"/api/workorders/{wo['id']}/decide", {"approve": True})
    assert st == 403, (st, r)
    pending = {x["id"] for x in api.as_("engineer", "GET", "/api/approvals")[1]["pending"]}
    assert {item["id"], f"wo-{wo['id']}"} <= pending, "a refused approval must leave the item pending"


def _texts(pg, sel):
    return pg.evaluate("s => [...document.querySelectorAll(s)].filter(e => e.getClientRects().length).length", sel)


def test_viewer_sees_read_only_ui(open_as, engineer_tab, api, clean_demo):
    # the engineer sees the write controls, so the viewer checks below are not vacuous
    eng = engineer_tab
    eng.go("agents")
    assert _texts(eng.page, "section.view[data-view=agents] [data-run-agent]") > 0
    eng.go("settings")
    assert eng.page.is_visible("#setReset")

    v = open_as("viewer")
    pg = v.page
    assert pg.evaluate("document.body.dataset.role") == "viewer"
    v.go("agents")
    assert _texts(pg, "[data-run-agent]") == 0, "a viewer must not get 'run now' on agents"
    assert _texts(pg, "#agRoster [data-run]") == 0
    v.go("settings")
    assert not pg.is_visible("#setReset"), "a viewer must not get the demo reset"
    v.go("proc")
    assert pg.locator("#procReq").count() == 0, "a viewer must not request a procurement approval"
    # decision center, last step: no decide button, an explanation instead
    v.go("decisions")
    pg.wait_for_selector("#dcList li[data-dc]", timeout=15000)
    pg.click("#dcList li[data-dc]")
    pg.click("#dcSteps li[data-dcs='5']")
    body = pg.inner_text("#dcBody")
    assert pg.locator("#dcDo").count() == 0 and pg.locator("[data-dca]").count() == 0
    assert "מפעיל או מהנדס" in body or "מהנדס בלבד" in body, body
    assert not v.errors, v.errors
    assert not v.failed_api, v.failed_api
