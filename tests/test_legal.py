"""Legal screen: three synthetic contracts against one written playbook. Each finding cites its clause, clean
clauses are not flagged, the cross-contract table shows a recurring deviation, an unknown contract is refused,
and the default answer of GET /api/legal keeps what it returned before the picker was added."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from plant_copilot import config, procurement

HERE = Path(__file__).resolve().parent
SERVICE, CHEM, SAAS = "CTR-OM-2026-07", "CTR-CH-2026-12", "CTR-SW-2026-04"


@pytest.fixture(scope="module", autouse=True)
def data_dir(tmp_path_factory):
    saved = (config.DATA_DIR, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("legal")
    config.DATA_DIR, config.AUDIT_PATH = d, d / "audit.jsonl"
    yield d
    config.DATA_DIR, config.AUDIT_PATH = saved


def _by_status(r: dict) -> dict:
    out = {"flag": set(), "ok": set(), "review": set()}
    for f in r["findings"]:
        out[f["status"]].add(f["clause"])
    return out


# ---------------------------------------------------------------- each contract, clause by clause
def test_chemicals_supply_contract_findings_cite_clauses():
    r = procurement.review_contract(CHEM)
    s = _by_status(r)
    assert s["flag"] == {"3.2", "4.1", "9.1"}          # 14 days delivery, unilateral price change, 30 days notice
    assert s["ok"] == {"3.5", "5.3", "6.1", "7.2"}      # CoA per batch, 100% cap, net+60, a penalty exists
    assert s["review"] == {"12.1"} == set(r["needs_review"])   # force majeure: no rule, a person reads it
    assert r["flags"] == 3
    f = {x["clause"]: x for x in r["findings"]}
    assert f["3.2"]["issue"] == "14 ימים, המדיניות: עד 7" and f["3.2"]["why"]
    assert f["4.1"]["issue"].startswith("שינוי מחיר חד-צדדי") and "אסור" in f["4.1"]["issue"]
    assert f["9.1"]["issue"] == "30 ימים, המדיניות: לפחות 60"
    assert all(f[c]["issue"] is None and f[c]["why"] is None for c in s["ok"])   # clean clauses carry no finding


def test_saas_contract_data_rules_cite_clauses():
    r = procurement.review_contract(SAAS)
    s = _by_status(r)
    assert s["flag"] == {"2.3", "3.1", "4.2", "8.1", "10.1"}
    assert s["ok"] == {"5.1", "6.4", "7.2", "9.3"}     # 5 years secrecy, 30 days return, one-way gateway, net+45
    assert s["review"] == {"14.2"}                      # governing law: judgment, so counsel
    f = {x["clause"]: x for x in r["findings"]}
    assert "בישראל בלבד" in f["2.3"]["issue"]                       # allowed-list rule, with the policy's label
    assert "אימון מודלים" in f["3.1"]["issue"] and "אסור" in f["3.1"]["issue"]
    assert f["4.2"]["issue"] == "7 ימים, המדיניות: עד 3"
    assert f["8.1"]["issue"].startswith("25 ") and "לפחות 100" in f["8.1"]["issue"]
    assert f["7.2"]["status"] == "ok"   # data_access rule forbids remote SCADA only; a one-way gateway passes


def test_every_finding_names_a_clause_that_exists_in_the_contract():
    d = json.loads(config.PROCUREMENT_PATH.read_text(encoding="utf-8"))
    assert len(d["contracts"]) == 3 and all(c.get("synthetic") is True for c in d["contracts"])
    for c in d["contracts"]:
        ids = [cl["id"] for cl in c["clauses"]]
        assert len(ids) == len(set(ids))
        r = procurement.review_contract(c["id"])
        assert [f["clause"] for f in r["findings"]] == ids and {f["text"] for f in r["findings"]} == {cl["text"] for cl in c["clauses"]}


def test_new_contracts_carry_no_text_aimed_at_an_ai():
    for cid in (CHEM, SAAS):
        assert all(not f["injection"] for f in procurement.legal_view(cid)["findings"])
    assert [f["clause"] for f in procurement.legal_view(SERVICE)["findings"] if f["injection"]] == ["12.2"]


# ---------------------------------------------------------------- the rule engine
def test_rule_kinds_and_a_value_that_is_not_a_number(tmp_path):
    pb = {"days": {"max": 7, "unit": "ימים", "why": "w"}, "years": {"min": 5, "unit": "שנים", "why": "w"},
          "code": {"forbidden": ["bad"], "why": "w"},
          "only": {"allowed": ["good"], "labels": {"good": "טוב", "meh": "בינוני"}, "why": "w"}}
    cl = [{"id": "1", "topic": "days", "text": "t", "value": 7}, {"id": "2", "topic": "days", "text": "t", "value": 8},
          {"id": "3", "topic": "years", "text": "t", "value": 4}, {"id": "4", "topic": "code", "text": "t", "value": "bad"},
          {"id": "5", "topic": "code", "text": "t", "value": "fine"}, {"id": "6", "topic": "only", "text": "t", "value": "meh"},
          {"id": "7", "topic": "only", "text": "t", "value": "good"}, {"id": "8", "topic": "days", "text": "t", "value": "soon"},
          {"id": "9", "topic": "days", "text": "t", "value": None}, {"id": "10", "topic": "other", "text": "t", "value": 1}]
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"rfqs": [], "playbook": pb, "contracts": [{"id": "C", "title": "t", "counterparty": "x", "clauses": cl}]}),
                 encoding="utf-8")
    r = procurement.review_contract("C", p)
    st = {f["clause"]: f["status"] for f in r["findings"]}
    assert st == {"1": "ok", "2": "flag", "3": "flag", "4": "flag", "5": "ok", "6": "flag", "7": "ok",
                  "8": "review", "9": "review", "10": "review"}
    f = {x["clause"]: x for x in r["findings"]}
    assert f["4"]["issue"] == "סעיף אסור לפי המדיניות"            # no labels: a generic line, never a raw code
    assert f["6"]["issue"] == "בינוני, המדיניות: טוב"
    assert f["8"]["issue"] == procurement.NOT_A_NUMBER            # a number rule never passes a non-number silently


def test_values_the_code_cannot_decide_go_to_counsel(tmp_path):
    """NaN, infinity, a negative number, true/false, null, a number where a code is expected, an empty code and a
    rule with no limit: none of them may pass as "ok" or deviate by accident; all go to counsel."""
    pb = {"days": {"max": 7, "unit": "ימים"}, "years": {"min": 5}, "code": {"forbidden": ["bad"]},
          "only": {"allowed": ["good"]}, "blank": {"why": "w"}}
    odd = [("days", float("nan")), ("days", float("inf")), ("years", float("-inf")), ("days", -3), ("years", -1),
           ("days", True), ("days", None), ("code", None), ("code", 5), ("code", ""), ("only", None), ("only", 0),
           ("only", False), ("blank", 3), ("blank", "x")]
    cl = [{"id": str(i), "topic": t, "text": "t", "value": v} for i, (t, v) in enumerate(odd)]
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"rfqs": [], "playbook": pb, "contracts": [{"id": "C", "title": "t", "counterparty": "x", "clauses": cl}]}),
                 encoding="utf-8")   # json writes NaN and Infinity, and reads them back as floats
    r = procurement.review_contract("C", p)
    assert all(f["status"] == "review" and f["issue"] for f in r["findings"]), [(f["clause"], f["status"]) for f in r["findings"]]
    assert r["flags"] == 0 and len(r["needs_review"]) == len(odd)
    v = procurement.legal_view("C", p)
    texts = list(v["values"].values()) + [f["issue"] for f in v["findings"]]
    assert not any(w in t for t in texts for w in ("None", "nan", "inf", "True", "False")), texts
    assert v["values"]["6"] == "אין" and v["values"]["0"] == "לא ערך תקין" and v["values"]["3"] == "לא מספר תקין"


def test_rule_text_is_built_from_the_rule_and_its_labels():
    rt = procurement.rule_text
    assert rt({"allowed": ["israel"], "labels": {"israel": "בישראל בלבד"}}) == "חובה: בישראל בלבד"
    assert rt({"allowed": ["a", "b"]}) == "חובה: a או b"
    assert rt({"forbidden": ["x", "y"], "labels": {"x": "גישה מרחוק"}}) == "אסור: גישה מרחוק או y"
    assert rt({"max": 7, "unit": "ימים"}) == "עד 7 ימים" and rt({"min": 5}) == "לפחות 5"
    assert rt({"rule_he": "חובה: פיצוי מוסכם", "allowed": ["exists"]}) == "חובה: פיצוי מוסכם"
    assert rt({}) == "אין סף מוגדר"
    pb = json.loads(config.PROCUREMENT_PATH.read_text(encoding="utf-8"))["playbook"]
    for k, v in pb.items():   # every rule of the real policy reads as Hebrew, never as a raw code
        t = rt(v)
        assert t != "אין סף מוגדר" and not any(code in t for code in v.get("forbidden", []) + v.get("allowed", [])), (k, t)
    assert pb["penalty"]["allowed"] == ["exists"] and rt(pb["penalty"]) == "חובה: פיצוי מוסכם בגין איחור"


def test_typed_value_agrees_with_the_clause_text():
    """The value next to each clause is typed by hand; this checks it against the wording it was taken from."""
    import re
    said = {"none": "לא נקבע פיצוי מוסכם", "exists": "ישלם הספק פיצוי מוסכם", "remote_scada": "גישה מרחוק למערכת הבקרה",
            "per_batch": "של האצווה", "unilateral": "רשאי לעדכן את מחירי", "il_or_eu": "באיחוד האירופי",
            "model_training": "לאימון מודלים", "one_way_gateway": "שער חד-כיווני"}
    d = json.loads(config.PROCUREMENT_PATH.read_text(encoding="utf-8"))
    for c in d["contracts"]:
        for cl in c["clauses"]:
            v, t = cl.get("value"), cl["text"]
            if isinstance(v, (int, float)):
                assert re.search(rf"(?<!\d)(?<!\d\.){procurement._fmt(v)}(?!\d|\.\d)", t), (c["id"], cl["id"], v)   # 60 matches "שוטף+60.", not "0.60"
            elif isinstance(v, str):
                assert v in said and said[v] in t, (c["id"], cl["id"], v)
            else:
                assert v is None and cl["topic"] not in d["playbook"], (c["id"], cl["id"])   # only uncovered topics have no value


def test_each_reason_fits_the_kind_of_contract():
    """A supply or SaaS contract is not told about pumps, response times or chemicals that are not in it."""
    wrong = {"service": ("כימיקל", "אספקה", "זמינות של המערכת", "להעביר את הנתונים"),
             "supply": ("משאב", "זמני תגובה", "בלי שירות", "נתוני", "מערכת"),
             "saas": ("משאב", "כימיקל", "זמני תגובה", "בלי שירות", "אספקה", "ממברנ")}
    d = json.loads(config.PROCUREMENT_PATH.read_text(encoding="utf-8"))
    for c in d["contracts"]:
        v = procurement.legal_view(c["id"])
        whys = [f["why"] for f in v["findings"] if f["why"]] + [r["why"] for r in v["rules"] if r["why"]] + [m["why"] for m in v["missing"] if m["why"]]
        assert whys
        bad = [(w, x) for w in whys for x in wrong[c["kind"]] if x in w]
        assert not bad, (c["id"], bad)
    assert procurement.review_contract(CHEM)["findings"][-2]["why"] == "צריך זמן להחליף ספק בלי להישאר בלי כימיקלים"


def test_proposed_wording_comes_from_the_policy_with_its_own_limit():
    pb = json.loads(config.PROCUREMENT_PATH.read_text(encoding="utf-8"))["playbook"]
    for k, v in pb.items():
        w = procurement.proposed_wording(v)
        assert w and "{" not in w, k
        if "max" in v or "min" in v:
            assert str(v.get("max", v.get("min"))) in w, k
    assert procurement.proposed_wording({"proposed": "עד {limit} ימים"}) is None   # no limit, no made-up number
    assert "שוטף+45" in procurement.proposed_wording(pb["payment_terms"])
    s = procurement.legal_view(SAAS)
    flagged = {f["clause"] for f in s["findings"] if f["status"] == "flag"}
    assert set(s["proposed"]) == flagged                         # wording for every deviation, none for clean clauses
    assert "60 ימים" in s["proposed"]["10.1"] and "3 ימים" in s["proposed"]["4.2"]
    pen = procurement.legal_view(SERVICE)["proposed"]["7.3"]     # the figures are counsel's: marked, never invented
    assert pen.count("[להשלמה]") == 2 and not any(ch.isdigit() for ch in pen)
    assert set(procurement.legal_view(SERVICE)["forbidden"]) == {"11.4"}
    assert set(procurement.legal_view(CHEM)["forbidden"]) == {"4.1"} and set(s["forbidden"]) == {"3.1"}


# ---------------------------------------------------------------- the cross-contract table
def test_matrix_shows_the_recurring_deviation_first():
    m = procurement.contract_matrix()
    assert [c["id"] for c in m["contracts"]] == [SERVICE, CHEM, SAAS]
    rows = {r["topic"]: [(c["status"], c["clauses"]) for c in r["cells"]] for r in m["rows"]}
    assert rows["termination"] == [("flag", ["9.1"]), ("flag", ["9.1"]), ("flag", ["10.1"])]
    assert rows["liability_cap"] == [("flag", ["5.2"]), ("ok", ["5.3"]), ("flag", ["8.1"])]
    assert rows["payment_terms"] == [("flag", ["6.1"]), ("ok", ["6.1"]), ("ok", ["9.3"])]
    # no clause: "missing" where the policy expects one in this kind of contract, "na" where it does not
    assert rows["penalty"] == [("flag", ["7.3"]), ("ok", ["7.2"]), ("missing", [])]
    assert rows["price_change"] == [("missing", []), ("flag", ["4.1"]), ("missing", [])]
    assert rows["data_access"] == [("flag", ["11.4"]), ("na", []), ("ok", ["7.2"])]
    assert rows["quality_cert"] == [("na", []), ("ok", ["3.5"]), ("na", [])]
    assert rows["breach_notice"] == [("missing", []), ("na", []), ("flag", ["4.2"])]
    assert [r["topic"] for r in m["rows"]][:4] == ["termination", "price_change", "liability_cap", "penalty"]
    assert m["recurring"] == [{"topic": "termination", "topic_he": "סיום הסכם", "flags": 3, "of": 3},
                              {"topic": "liability_cap", "topic_he": "תקרת אחריות", "flags": 2, "of": 3}]
    assert [(c["status"], c["clauses"]) for c in m["outside_policy"]["cells"]] == [("review", ["12.2"]), ("review", ["12.1"]), ("review", ["14.2"])]
    pb = json.loads(config.PROCUREMENT_PATH.read_text(encoding="utf-8"))["playbook"]
    assert len(m["rows"]) == len(pb)                             # every written rule has a row


def test_missing_counts_follow_applies_to():
    m = procurement.contract_matrix()
    assert m["missing"] == {SERVICE: 3, CHEM: 0, SAAS: 2}
    assert {x["topic"] for x in procurement.missing_topics(SERVICE)} == {"price_change", "breach_notice", "confidentiality"}
    assert {x["topic"] for x in procurement.missing_topics(SAAS)} == {"penalty", "price_change"}
    assert procurement.missing_topics(CHEM) == []
    for c in m["contracts"]:   # a gap is never counted as a deviation, and the screen's counts are the table's counts
        v = procurement.legal_view(c["id"])
        assert len(v["missing"]) == m["missing"][c["id"]] == next(x["missing"] for x in v["contracts"] if x["id"] == c["id"])
        assert v["flags"] == procurement.review_contract(c["id"])["flags"]
        assert all(x["why"] and x["rule"] for x in v["missing"])


def test_matrix_agrees_with_each_contract_review():
    m = procurement.contract_matrix()
    for i, c in enumerate(m["contracts"]):
        r = procurement.review_contract(c["id"])
        flagged = {cl for row in m["rows"] if row["cells"][i]["status"] == "flag" for cl in row["cells"][i]["clauses"]}
        assert flagged == {f["clause"] for f in r["findings"] if f["status"] == "flag"}
        assert sum(row["cells"][i]["status"] == "flag" for row in m["rows"]) == r["flags"]


# ---------------------------------------------------------------- the route
def test_unknown_contract_is_refused_without_echoing_the_input():
    from plant_copilot import web
    with pytest.raises(ValueError):
        procurement.review_contract("CTR-NOPE")
    for bad in ("CTR-NOPE", "<img src=x onerror=alert(1)>", "x" * 300):
        with pytest.raises(HTTPException) as ei:
            web.legal_view(bad)
        assert ei.value.status_code == 404 and ei.value.detail == "unknown contract"   # fixed text: the id is never echoed
    assert web.legal_view("")["contract"] == web.legal_view(None)["contract"] == SERVICE   # empty means the default


# The baseline file was captured before the picker existed and is kept as captured. Three strings of the default
# answer changed on purpose in the review round, and only these three; everything else must match byte for byte.
CHANGED_ON_PURPOSE = [
    (("findings", "7.3", "issue"), "0 פיצוי מוסכם, המדיניות: לפחות 1", "אין פיצוי מוסכם, המדיניות: חובה"),   # penalty is a code rule now
    (("findings", "11.4", "issue"), "סעיף אסור לפי המדיניות", "גישה מרחוק למערכת הבקרה: אסור לפי המדיניות"),   # names what is forbidden
    (("rules", "penalty", "rule"), "לפחות 1 פיצוי מוסכם", "חובה: פיצוי מוסכם בגין איחור"),
]


def test_default_answer_is_unchanged_except_the_three_documented_strings():
    """Every key the route returned before keeps its value and order; the picker and the matrix are added keys."""
    import copy
    from plant_copilot import web
    before = json.loads((HERE / "legal_default_before.json").read_text(encoding="utf-8"))["legal"]
    expected = copy.deepcopy(before)
    for (key, ident, field), old, new in CHANGED_ON_PURPOSE:
        item = next(x for x in expected[key] if x.get("clause", x.get("topic")) == ident)
        assert item[field] == old           # the baseline still holds the old text
        item[field] = new
    now = web.legal_view()
    assert list(now)[:len(before)] == list(before)
    assert {k: now[k] for k in before} == expected
    assert json.dumps({k: now[k] for k in before}, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
    diffs = sum(a != b for a, b in zip(json.dumps(before, ensure_ascii=False, indent=0).splitlines(),
                                       json.dumps({k: now[k] for k in before}, ensure_ascii=False, indent=0).splitlines()))
    assert diffs == 3
    assert len(now["rules"]) == 6 and now["default"] == SERVICE and len(now["contracts"]) == 3
    assert procurement.review_contract(SERVICE)["flags"] == 6        # what the tool, the agents and the evals read
    assert {f["clause"] for f in now["findings"] if f["status"] == "flag"} == {f["clause"] for f in before["findings"] if f["status"] == "flag"}


def test_picker_answers_per_contract_with_policy_rules_that_touch_it():
    from plant_copilot import web
    s = web.legal_view(SAAS)
    assert s["contract"] == SAAS and s["synthetic"] is True and s["kind_he"]
    assert {r["topic"] for r in s["rules"]} == {f["topic"] for f in s["findings"]} - {"governing_law"}
    assert s["topics_he"]["governing_law"] == "דין וסמכות שיפוט"
    summ = {c["id"]: (c["flags"], c["review"], c["ok"], c["clauses"], c["injection"], c["missing"]) for c in s["contracts"]}
    assert summ == {SERVICE: (6, 1, 0, 7, 1, 3), CHEM: (3, 1, 4, 8, 0, 0), SAAS: (5, 1, 4, 10, 0, 2)}
    assert set(s["values"]) == {f["clause"] for f in s["findings"]} and s["values"]["8.1"] == "25 % מערך ההסכם"
    assert s["values"]["14.2"] == "אין" and s["values"]["3.1"] == "שימוש בנתונים לאימון מודלים של הספק"
    assert s["matrix"] == web.legal_view()["matrix"]                # the table does not depend on the picked contract


def test_route_over_http_reads_for_a_viewer_and_refuses_an_unknown_id():
    from fastapi.testclient import TestClient
    from plant_copilot import web
    c = TestClient(web.app)   # no lifespan: no simulator, only the routes and the sign-in gate
    assert c.get("/api/legal").status_code == 401
    tok = c.post("/api/login", json={"user": "noa", "pin": "4444"}).json()["token"]
    h = {"Authorization": "Bearer " + tok}
    r = c.get(f"/api/legal?contract={CHEM}", headers=h)
    assert r.status_code == 200 and r.json()["contract"] == CHEM and r.json()["flags"] == 3
    r = c.get("/api/legal?contract=CTR-NOPE<b>", headers=h)
    assert r.status_code == 404 and "NOPE" not in r.text and "<b>" not in r.text
    assert c.get("/api/legal", headers=h).json()["contract"] == SERVICE
    assert c.get("/api/legal?contract=", headers=h).json()["contract"] == SERVICE
    assert {x["id"] for x in procurement.list_documents()["contracts"]} == {SERVICE, CHEM, SAAS}
