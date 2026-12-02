"""Bring your own data: parsing real-world exports, mapping, units, honest analysis, roles and limits."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from plant_copilot import analytics, byod, config, governance

ENG, OP, VIEW = {"name": "יוסי כהן", "role": "engineer"}, {"name": "דנה לוי", "role": "operator"}, {"name": "נועה", "role": "viewer"}


@pytest.fixture(scope="module", autouse=True)
def tmp_data(tmp_path_factory):
    """Uploads, analyses, backups, the audit log and the session secret go to a temp folder."""
    saved = (config.DATA_DIR, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("byod")
    config.DATA_DIR, config.AUDIT_PATH = d, d / "audit.jsonl"
    yield d
    config.DATA_DIR, config.AUDIT_PATH = saved


@pytest.fixture(scope="module")
def clean_report():
    pv = byod.save_sample("clean", ENG)
    return pv, byod.analyse(pv["id"], pv["mapping"], ENG)


@pytest.fixture(scope="module")
def messy_report():
    pv = byod.save_sample("messy", ENG)
    return pv, byod.analyse(pv["id"], pv["mapping"], ENG)


def _status(rep, key):
    return next(a for a in rep["analyses"] if a["key"] == key)


# ---------------------------------------------------------------- parsing
def test_numbers_decimal_comma_thousands_and_historian_words():
    p = byod.parse_number
    assert p("12,5", True) == (12.5, False) and p("1.234,5", True) == (1234.5, False) and p("57.600", True) == (57600.0, False)
    assert p("1,234.5", False) == (1234.5, False) and p("12,5", False) == (12.5, False) and p("1,234", False) == (1234.0, False)
    assert p("62.4 bar", False) == (62.4, False) and p("-3e2", False) == (-300.0, False)
    for na in ("", "  ", "NaN", "#N/A", "Bad", "I/O Timeout", "-"):
        assert p(na, False) == (None, False)
    assert p("open", False) == (None, True)


def test_timestamps_iso_ddmm_mmdd_excel_epoch():
    assert byod.parse_ts("2026-10-01 13:45", "iso") == datetime(2026, 10, 1, 13, 45)
    assert byod.parse_ts("2026-10-01T13:45:10Z", "iso") == datetime(2026, 10, 1, 13, 45, 10)
    assert byod.detect_ts_kind(["01/10/2026 00:00", "13/10/2026 05:00"])[0] == "dmy"
    assert byod.parse_ts("13/10/2026 05:00", "dmy") == datetime(2026, 10, 13, 5)
    assert byod.detect_ts_kind(["10/01/2026 00:00", "10/13/2026 05:00"])[0] == "mdy"
    assert byod.detect_ts_kind(["03.04.26 07:00"])[0] == "dmy"  # ambiguous: Israeli day-first by default
    kind, share = byod.detect_ts_kind(["46296", "46296.041666667", "46296,083333333"])
    assert kind == "excel" and share == 1.0
    assert byod.parse_ts("46296.5", "excel") == datetime(2026, 10, 1, 12)
    assert byod.parse_ts("1790000000", "epoch") == datetime(2026, 9, 21, 14, 13, 20)


WIDE = "timestamp,feed pressure (psi),permeate flow (gpm),feed temp (F),feed conductivity (mS/cm)\n" \
       "2026-10-01 00:00,900,792.5,77,57.6\n2026-10-01 01:00,905,790,78.8,57.5\n"


@pytest.mark.parametrize("delim", [",", ";", "\t"])
@pytest.mark.parametrize("enc", ["utf-8", "utf-8-sig", "cp1255"])
def test_delimiters_and_encodings(delim, enc):
    text = WIDE.replace(",", delim).replace("לחץ", "לחץ")
    if delim != ",":
        text = text.replace("792.5", "792,5").replace("57.6", "57,6").replace("57.5", "57,5").replace("78.8", "78,8")
    text = "ייצוא Historian, תחנה 3\n" + text  # an export line above the header
    t = byod.Table(text.encode(enc))
    assert t.delimiter == delim and t.skipped_top == 1 and len(t.header) == 5 and len(t.rows) == 2
    assert t.decimal_comma == (delim != ",")
    assert byod.parse_number(t.rows[0][2], t.decimal_comma)[0] == 792.5
    assert ("cp1255" in t.encoding) == (enc == "cp1255") and ("BOM" in t.encoding) == (enc == "utf-8-sig")


def test_long_layout_is_pivoted_to_one_column_per_tag():
    rows = ["Tag,Timestamp,Value,Quality"]
    for h in range(3):
        for tag, v in (("RO1.FeedPressure", 62 + h), ("RO1.PermFlow", 180), ("RO1.FeedTemp", 24.5)):
            rows.append(f"{tag},2026-10-01 0{h}:00,{v},Good")
    rows.append("RO1.FeedPressure,2026-10-01 02:00,99,Good")  # the same tag and time twice: the last wins, counted
    t = byod.Table("\n".join(rows).encode())
    assert t.layout == "long" and t.header == ["Timestamp", "RO1.FeedPressure", "RO1.PermFlow", "RO1.FeedTemp"]
    assert len(t.rows) == 3 and t.rows[2][1] == "99" and t.long_duplicates == 1
    cols = {c["column"]: c for c in byod.suggest(t)["columns"]}
    assert cols["Timestamp"]["role"] == "timestamp" and cols["RO1.FeedPressure"]["field"] == "feed_pressure"


# ---------------------------------------------------------------- mapping suggestion and units
def test_mapping_suggestion_english_and_hebrew(clean_report, messy_report):
    for pv in (clean_report[0], messy_report[0]):
        m = pv["suggested"]
        assert m["timestamp"] and m["train_column"] and m["status_column"]
        assert {"feed_pressure", "dp", "feed_flow", "perm_flow", "feed_cond", "perm_cond_1", "perm_cond_2", "feed_temp"} <= {c["field"] for c in m["columns"]}
    he = {c["column"]: c for c in messy_report[0]["columns"]}
    assert he["תאריך ושעה"]["role"] == "timestamp" and he["קו"]["role"] == "train" and he["מצב"]["role"] == "status"
    assert he["מוליכות הזנה (mS/cm)"]["unit"] == "mS/cm" and he["מוליכות תוצר 2 (uS/cm)"]["field"] == "perm_cond_2"
    assert messy_report[0]["format"]["ts_kind"] == "dmy" and messy_report[0]["format"]["decimal_comma"]


def test_train_labels_from_column_names_and_units_from_headers_and_values():
    text = ("Time;RO-A Feed Pressure;RO-B Feed Pressure;RO-A Permeate Flow (gpm);RO-B Permeate Flow (gpm);Seawater Temp (°F);לחץ תרכיז קו 1\n"
            "01/10/2026 00:00;905;910;792;790;77;60\n")
    s = byod.suggest(byod.Table(text.encode("utf-8")))
    c = {x["column"]: x for x in s["columns"]}
    assert (c["RO-A Feed Pressure"]["field"], c["RO-A Feed Pressure"]["train"]) == ("feed_pressure", "A")
    assert (c["RO-B Permeate Flow (gpm)"]["field"], c["RO-B Permeate Flow (gpm)"]["train"], c["RO-B Permeate Flow (gpm)"]["unit"]) == ("perm_flow", "B", "gpm")
    assert c["RO-A Feed Pressure"]["unit"] == "psi" and c["RO-A Feed Pressure"]["unit_reason"] == "לפי טווח הערכים"
    assert c["Seawater Temp (°F)"]["unit"] == "°F" and c["Seawater Temp (°F)"]["train"] is None
    assert (c["לחץ תרכיז קו 1"]["field"], c["לחץ תרכיז קו 1"]["train"]) == ("conc_pressure", "1")


def test_unit_conversion():
    cv = byod._convert
    assert cv(1000, "pressure", "psi") == pytest.approx(68.9476, rel=1e-4)
    assert cv(880.55, "flow", "gpm") == pytest.approx(200.0, rel=1e-3)
    assert cv(3000, "flow", "L/min") == pytest.approx(180.0)
    assert cv(77, "temp", "°F") == pytest.approx(25.0) and cv(25, "temp", "°C") == 25
    assert cv(57.6, "cond", "mS/cm") == pytest.approx(57600) and cv(0.45, "ratio", "fraction") == pytest.approx(45)
    assert cv(None, "pressure", "psi") is None


def _wide_us_units(hours=30 * 24, power=True):
    """A two-train export in US units with per-train columns, from the clean sample's values."""
    lines = open(byod.samples_dir() / byod.SAMPLES["clean"], encoding="utf-8").read().splitlines()[1:]
    by = {}
    for ln in lines:
        r = ln.split(",")
        by.setdefault(r[0], {})[r[1]] = r
    out = ["Time;Status A;Status B;A feed press psi;B feed press psi;A dP psi;B dP psi;A perm flow gpm;B perm flow gpm;"
           "A feed flow gpm;B feed flow gpm;Feed cond mS/cm;A perm cond;B perm cond;Feed temp degF" + (";A power kW;B power kW" if power else "")]
    for ts, tr in list(by.items())[:hours]:
        a, b = tr["A"], tr["B"]
        psi, gpm = lambda v: f"{float(v) / 0.0689475729:.2f}", lambda v: f"{float(v) / 0.227124707:.2f}"  # noqa: E731
        row = [datetime.fromisoformat(ts).strftime("%m/%d/%Y %I:%M %p"), a[2], b[2], psi(a[3]), psi(b[3]), psi(a[4]), psi(b[4]),
               gpm(a[6]), gpm(b[6]), gpm(a[5]), gpm(b[5]), f"{float(a[7]) / 1000:.4f}", a[8], b[8], f"{float(a[10]) * 9 / 5 + 32:.2f}"]
        if power:
            row += [a[12], b[12]]
        out.append(";".join(row))
    return ("\n".join(out) + "\n").encode()


def test_us_units_give_the_same_kpis_as_the_plant_units(clean_report):
    pv = byod.save_upload(_wide_us_units(), "us_units.csv", ENG)
    m = pv["suggested"]
    assert pv["format"]["ts_kind"] == "mdy" and not m["train_column"]
    assert {c["train"] for c in m["columns"] if c["field"] == "feed_pressure"} == {"A", "B"}
    assert {c["train"] for c in m["columns"] if c["field"] == "status"} == {"A", "B"} and not m["status_column"]
    rep = byod.analyse(pv["id"], m, ENG)
    assert {t["label"] for t in rep["trains"]} == {"A", "B"}
    assert next(t for t in rep["trains"] if t["label"] == "B")["npf"]["cips"]  # B's own status column carried its CIP
    ref = {t["label"]: t["kpis"] for t in clean_report[1]["trains"]}
    for t in rep["trains"]:
        k = t["kpis"]
        assert k["feed_pressure_bar"] == pytest.approx(ref[t["label"]]["feed_pressure_bar"], abs=0.02)
        assert k["perm_flow_m3h"] == pytest.approx(ref[t["label"]]["perm_flow_m3h"], abs=0.05)
        assert k["feed_temp_c"] == pytest.approx(ref[t["label"]]["feed_temp_c"], abs=0.02)
        assert k["recovery_pct"] == ref[t["label"]]["recovery_pct"]


# ---------------------------------------------------------------- the analysis finds what the simulated plant contains
def test_clean_sample_finds_the_planted_faults(clean_report):
    pv, rep = clean_report
    q = rep["quality"]
    assert q["rows_in_file"] == 1440 and q["bad_timestamps"] == 0 and q["interval_min"] == 60 and q["span_days"] > 29.9
    assert all(a["status"] == "ran" for a in rep["analyses"]), [a["key"] for a in rep["analyses"] if a["status"] != "ran"]
    kinds = {(f["train"], f["kind"]) for f in rep["anomalies"]}
    assert ("A", "pump_efficiency") in kinds and ("B", "sensor_drift") in kinds and ("*", "intake_event") in kinds
    assert ("B", "pump_efficiency") not in kinds and ("A", "sensor_drift") not in kinds
    tr = {t["label"]: t for t in rep["trains"]}
    assert tr["B"]["npf"]["cips"] and not tr["A"]["npf"]["cips"]  # train B was cleaned once in the file
    assert all(t["forecast"]["status"] == "ok" and t["forecast"]["days_to_cip"] >= 0 for t in tr.values())
    assert 40 < tr["A"]["kpis"]["recovery_pct"] < 50 and tr["A"]["kpis"]["salt_rejection_pct"] > 99
    assert 90 < min(p["v"] for p in tr["A"]["npf"]["points"]) and max(p["v"] for p in tr["A"]["npf"]["points"]) < 106
    assert tr["A"]["pump"]["tag"] is None and "vib" in tr["A"]["pump"]["now"]
    # the same database layout as the simulator, and the shared pump-model cache is left as it was
    import sqlite3
    db = config.DATA_DIR / "byod" / pv["id"] / rep["folder"] / tr["A"]["db"]
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 720
    assert {r[1] for r in con.execute("PRAGMA table_info(readings)")} >= {"ts", "train", "status", "feed_pressure", "dp", "perm_cond_2"}
    con.close()
    assert not any(k[0] == "2026-10-01T00:00" for k in analytics._PUMP_CACHE)


def test_messy_sample_is_read_and_reported_honestly(messy_report):
    pv, rep = messy_report
    q = rep["quality"]
    assert "cp1255" in q["encoding"] and q["delimiter"] == ";" and q["decimal_comma"] and q["skipped_top_lines"] == 1
    assert q["duplicates"] == 1 and q["unsorted_steps"] > 0 and q["bad_timestamps"] == 0
    tr = {t["label"]: t for t in q["trains"]}
    assert tr["קו 1"]["longest_gaps"][0]["missing_hours"] == 12 and tr["קו 1"]["missing_hours"] == 18 and tr["קו 2"]["missing_hours"] == 12
    assert tr["קו 1"]["excluded_hours"] > 0  # running hours with an empty cell are left out, not filled
    assert any(m["pct"] > 0 for m in q["missing"])
    assert q["missing"][0]["column"] == "לחץ הזנה (bar)"
    cond = next(t for t in rep["trains"] if t["label"] == "קו 1")["kpis"]
    assert cond["salt_rejection_pct"] > 99  # feed conductivity was in mS/cm and was converted
    pump = _status(rep, "pump_efficiency")
    assert pump["status"] == "not_run" and [m["field"] for m in pump["missing"]] == ["power_kw"] and pump["missing"][0]["why"]
    assert _status(rep, "intake_event")["missing"][0]["field"] == "turbidity"
    assert _status(rep, "npf")["status"] == "ran" and _status(rep, "forecast")["status"] == "ran"
    assert {(f["train"], f["kind"]) for f in rep["anomalies"]} == {("קו 2", "sensor_drift")}
    assert all("sec_kwh_m3" not in t["kpis"] for t in rep["trains"])  # no power column: no energy number at all


def test_missing_columns_are_named_with_the_reason():
    text = "time,permeate flow,feed pressure,feed temperature\n" + "".join(
        f"2026-10-{1 + h // 24:02d} {h % 24:02d}:00,180,{62 + h * 0.001:.3f},24\n" for h in range(60))
    pv = byod.save_upload(text.encode(), "partial.csv", ENG)
    rep = byod.analyse(pv["id"], pv["suggested"], ENG)
    npf = _status(rep, "npf")
    assert npf["status"] == "not_run" and {m["field"] for m in npf["missing"]} == {"dp", "feed_cond", "perm_cond_1"}
    assert all(m["why"] for m in npf["missing"]) and "npf" not in rep["trains"][0] and "forecast" not in rep["trains"][0]
    assert {m["field"] for m in _status(rep, "kpi_sec")["missing"]} == {"power_kw"}
    assert rep["anomalies"] == [] and any("קו אחד" in n for n in rep["quality"]["notes"])
    assert any("45%" in a for a in rep["assumptions"])
    k = rep["trains"][0]["kpis"]
    assert "recovery_pct" not in k and "sec_kwh_m3" not in k and k["perm_flow_m3h"] == 180


def test_not_enough_data_is_a_reason_not_a_number():
    text = "time,perm flow,feed flow,feed pressure,dP,feed cond,perm cond,feed temp,power kW\n" + "".join(
        f"2026-10-01 {h:02d}:00,180,400,62,1.2,57600,260,24,2000\n" for h in range(20))
    pv = byod.save_upload(text.encode(), "short.csv", ENG)
    rep = byod.analyse(pv["id"], pv["suggested"], ENG)
    f = _status(rep, "forecast")
    assert f["status"] == "not_run" and not f["missing"] and "72" in f["reasons"][0]["reason"]
    assert rep["trains"][0]["forecast"]["status"] == "not_enough_data" and "days_to_cip" not in rep["trains"][0]["forecast"]
    p = _status(rep, "pump_efficiency")
    assert p["status"] == "not_run" and "24" in p["reasons"][0]["reason"]
    assert _status(rep, "npf")["status"] == "ran"


def test_bad_mapping_is_refused():
    pv = byod.save_upload(WIDE.encode(), "w.csv", ENG)
    with pytest.raises(ValueError):
        byod.analyse(pv["id"], {"timestamp": "nope", "columns": []}, ENG)
    with pytest.raises(ValueError):
        byod.analyse(pv["id"], {"timestamp": "timestamp", "columns": [{"column": "feed pressure (psi)", "field": "feed_pressure", "unit": "gpm"}]}, ENG)
    with pytest.raises(ValueError):
        byod.save_upload(b"just one column\n1\n2\n", "x.csv", ENG)
    with pytest.raises(ValueError):
        byod.save_upload(WIDE.encode(), "x.txt", ENG)


# ---------------------------------------------------------------- API: roles, size limit, audit, removal
def test_api_roles_size_limit_audit_and_backup():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from plant_copilot import auth, byod_api

    app = FastAPI()
    app.include_router(byod_api.router)
    c = TestClient(app)
    hdr = lambda u, pin: {"Authorization": "Bearer " + auth.login(u, pin)["token"]}  # noqa: E731
    eng, op, viewer = hdr("yossi", "3333"), hdr("dana", "1111"), hdr("noa", "4444")
    up = lambda h, data, name="plant.csv": c.post("/api/byod/upload", headers=h, files={"file": (name, data, "text/csv")})  # noqa: E731

    assert up(viewer, WIDE.encode()).status_code == 403 and up(op, WIDE.encode()).status_code == 403
    assert c.post("/api/byod/sample", headers=op).status_code == 403
    big = up(eng, b"a,b\n" + b"1,2\n" * (byod.MAX_BYTES // 4))
    assert big.status_code == 400 and "20MB" in big.json()["detail"]
    assert up(eng, WIDE.encode(), "plant.xlsx").status_code == 400
    r = up(eng, WIDE.encode())
    assert r.status_code == 200 and r.json()["suggested"]["timestamp"] == "timestamp"
    s = c.post("/api/byod/sample", headers=eng, json={"which": "clean"}).json()
    assert s["meta"]["sample"] == "clean" and s["format"]["rows"] == 1440

    assert c.post(f"/api/byod/{s['id']}/analyse", headers=viewer, json=s["mapping"]).status_code == 403
    rep = c.post(f"/api/byod/{s['id']}/analyse", headers=eng, json=s["mapping"])
    assert rep.status_code == 200 and rep.json()["anomalies"]
    assert c.get(f"/api/byod/{s['id']}/report", headers=viewer).json()["id"] == s["id"]  # reading is open to every role
    assert c.get(f"/api/byod/{r.json()['id']}/report", headers=viewer).status_code == 404
    assert c.get("/api/byod/..%2F..%2Fdata/report", headers=viewer).status_code == 404
    lst = c.get("/api/byod", headers=viewer).json()
    assert lst["can_write"] is False and any(u["id"] == s["id"] and u.get("findings") for u in lst["uploads"])
    t = c.get("/api/byod/template.csv", headers=viewer)
    assert t.status_code == 200 and t.text.splitlines()[0] == ",".join(byod.TEMPLATE_HEADER)

    assert c.delete(f"/api/byod/{s['id']}", headers=op).status_code == 403
    d = c.delete(f"/api/byod/{s['id']}", headers=eng).json()
    assert d["moved_to"].startswith("backups/byod/") and (config.DATA_DIR.parent / d["moved_to"] / "source.csv").exists()
    assert c.get(f"/api/byod/{s['id']}", headers=eng).status_code == 404

    log = governance.tail(50)
    tools = {x["tool"] for x in log}
    assert {"byod_upload", "byod_upload_refused", "byod_sample", "byod_analyse", "byod_remove"} <= tools
    an = next(x for x in log if x["tool"] == "byod_analyse")
    assert an["caller"] == "human" and an["args"]["by"] == "יוסי כהן"
    assert governance.verify_chain()["ok"]
    assert json.dumps(log, ensure_ascii=False).count("ANTHROPIC") == 0
