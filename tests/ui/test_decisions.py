"""Decision center and separation of duties, driven through the UI.

Everything here is deterministic code on the server: choosing an option, proposing an automation,
approving. Nothing calls a model. Each test starts from a demo reset.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.ui

LIST_IDS = "[...document.querySelectorAll('#dcList li[data-dc]')].map(l => l.dataset.dc)"


def _open_item(pg, item_id):
    pg.wait_for_selector(f'#dcList li[data-dc="{item_id}"]', timeout=15000)
    pg.click(f'#dcList li[data-dc="{item_id}"]')
    pg.wait_for_function("t => document.getElementById('dcTitle').textContent.trim().length > 0", arg=None)


def test_decide_through_six_steps(engineer_tab, api, clean_demo):
    hp, pg = engineer_tab, engineer_tab.page
    st, dc = api.as_("engineer", "GET", "/api/decision-center")
    ops = [x for x in dc["items"] if x["act"] == "choose"]
    assert ops, f"the fresh history should hold at least one open plant decision: {dc['items']}"
    it = ops[0]
    hp.clear()
    hp.go("decisions")
    _open_item(pg, it["id"])
    assert pg.inner_text("#dcTitle").strip() == it["title"]
    steps = pg.locator("#dcSteps li").count()
    assert steps == 6
    assert pg.is_disabled("#dcPrev")
    for k in range(1, steps):
        pg.click("#dcNext")
        assert pg.inner_text("#dcPos").startswith(f"שלב {k + 1} ")
        assert pg.locator("#dcSteps li.now").get_attribute("data-dcs") == str(k)
        if k == 1:  # the options step marks the recommended one
            assert pg.locator("[data-dco].on").count() == 1
    assert pg.is_disabled("#dcNext")
    pg.click("#dcDo")
    pg.wait_for_function(f"id => !{LIST_IDS}.includes(id)", arg=it["id"], timeout=15000)
    pg.wait_for_function("t => document.getElementById('dcDone').innerText.includes(t)", arg=it["title"], timeout=15000)
    st, dc2 = api.as_("engineer", "GET", "/api/decision-center")
    assert it["id"] not in {x["id"] for x in dc2["items"]}
    assert any(d["id"] == it["id"] and d["by"] == api.name("engineer") for d in dc2["decided"])
    assert not hp.errors, hp.errors
    assert not hp.failed_api, hp.failed_api


def _propose_bottleneck(hp):
    """Click 'propose automation' on the bottleneck alert in the automations view; returns the new approval id."""
    pg = hp.page
    hp.go("auto")
    btn = pg.locator("#auAlert [data-propose]")
    assert btn.count() == 1, "the automations view should name a bottleneck with a fix"
    step = int(btn.get_attribute("data-propose"))
    btn.click()
    # the action shows what it set in motion: a dialog with the steps, and the card now carries the request's state
    pg.wait_for_selector("#mdl:not([hidden]) .oc-steps li.now", timeout=15000)
    assert pg.locator(".oc-steps li").count() == 4
    assert pg.locator(".oc-acts .oc-btn").get_attribute("href") == "#/approvals"
    pg.click("[data-oc-close]")
    pg.wait_for_selector("#auAlert .au-state.wait", timeout=15000)
    assert pg.locator("#auAlert [data-propose]").count() == 0, "a step with an open request must not offer to propose again"
    return step


def _pending_automation(api, proposer_name):
    """The open automation request in the decision center. (/api/approvals pseudonymises who proposed it;
    the decision center keeps the name, because the UI compares it with the signed-in user.)"""
    items = api.as_("engineer", "GET", "/api/decision-center")[1]["items"]
    found = [x for x in items if x["source"] == "approvals" and x["id"].startswith("ap-") and x.get("proposed_by") == proposer_name]
    assert len(found) == 1, items
    return found[0]


def _decided(api, item_id):
    return next((d for d in api.as_("engineer", "GET", "/api/decision-center")[1]["decided"] if d["id"] == item_id), None)


def _approve_in_ui(hp, item_id):
    pg = hp.page
    hp.go("decisions")
    _open_item(pg, item_id)
    pg.click("#dcSteps li[data-dcs='5']")
    pg.click('[data-dca="approve"]')
    pg.wait_for_function(f"id => !{LIST_IDS}.includes(id)", arg=item_id, timeout=15000)
    # approving shows what the approval started; for an automation that is a pilot
    pg.wait_for_selector("#mdl:not([hidden]) .oc-steps li", timeout=15000)
    assert "פיילוט" in pg.inner_text("#mdlT")
    pg.click("[data-oc-close]")


def test_operator_proposes_engineer_approves(open_as, api, clean_demo):
    op = open_as("operator")
    step = _propose_bottleneck(op)
    item = _pending_automation(api, api.name("operator"))
    # the operator who proposed it cannot decide it: no approve buttons, and the API says no
    op.go("decisions")
    _open_item(op.page, item["id"])
    op.page.click("#dcSteps li[data-dcs='5']")
    assert op.page.locator('[data-dca="approve"]').count() == 0
    assert "אתה הצעת" in op.page.inner_text("#dcBody")
    assert api.as_("operator", "POST", f"/api/approvals/{item['id']}/decide", {"verdict": "approve"})[0] == 403
    # an engineer approves it in the UI
    eng = open_as("engineer2")
    _approve_in_ui(eng, item["id"])
    done = _decided(api, item["id"])
    assert done and done["option"] == "אושרה" and done["by"] == api.name("engineer2"), done
    assert step >= 1
    for hp in (op, eng):
        assert not hp.errors, hp.errors
        assert not [f for f in hp.failed_api if "/decide" not in f], hp.failed_api


def test_proposer_cannot_approve_own_request(engineer_tab, open_as, api, clean_demo):
    """An engineer proposes; the same engineer is refused with 409 and the UI says why; another engineer approves."""
    hp = engineer_tab
    hp.clear()
    _propose_bottleneck(hp)
    item = _pending_automation(api, api.name("engineer"))
    st, r = api.as_("engineer", "POST", f"/api/approvals/{item['id']}/decide", {"verdict": "approve"})
    assert st == 409, (st, r)
    assert "הפרדת תפקידים" in r["detail"]
    hp.go("decisions")
    _open_item(hp.page, item["id"])
    hp.page.click("#dcSteps li[data-dcs='5']")
    body = hp.page.inner_text("#dcBody")
    assert "אתה הצעת את הבקשה הזו" in body and "מהנדס אחר" in body, body
    assert hp.page.locator('[data-dca="approve"]').count() == 0
    assert _pending_automation(api, api.name("engineer"))["id"] == item["id"], "a refused approval must leave it pending"
    other = open_as("engineer2")
    _approve_in_ui(other, item["id"])
    pg = other.page
    pg.wait_for_function("() => document.getElementById('dcDone').innerText.includes('אושרה')", timeout=15000)
    done = _decided(api, item["id"])
    assert done and done["option"] == "אושרה" and done["by"] == api.name("engineer2"), done
    assert not hp.errors and not other.errors, (hp.errors, other.errors)
    assert not other.failed_api, other.failed_api
