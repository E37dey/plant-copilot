"""Drawing to BOM, price, quote and tender check: counted by hand against the sample drawings.

The expected numbers below were counted from data/drawings/make_samples.py (the coordinates of every pipe
run are written next to it) and data/engbom_catalog.json, not taken from the code under test. Every hostile
file is made here, in the test, with ezdxf or as raw DXF text.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import time
from pathlib import Path
from urllib.parse import quote as urlquote

import ezdxf
import pytest

from plant_copilot import approvals, config, engbom, governance

ENG = {"name": "יוסי כהן", "role": "engineer"}
SAMPLES = engbom.samples_dir()


@pytest.fixture(scope="module", autouse=True)
def tmp_data(tmp_path_factory):
    """Loaded drawings, backups, approvals, the audit log and the session secret go to a temp folder."""
    saved = (config.DATA_DIR, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("engbom")
    config.DATA_DIR, config.AUDIT_PATH = d, d / "audit.jsonl"
    yield d
    config.DATA_DIR, config.AUDIT_PATH = saved


def _an(name: str) -> dict:
    return engbom.analyse_bytes((SAMPLES / name).read_bytes(), {"id": "t", "filename": name})


@pytest.fixture(scope="module")
def dosing():
    return _an("chem_dosing_skid_rev_B.dxf")


@pytest.fixture(scope="module")
def ro():
    return _an("ro_rack_section_rev_0.dxf")


def _lines(an):
    return {(ln["type"], ln["size"], ln["rating"], ln["material"]): ln for ln in an["bom"]}


def _check(an, key):
    return next(c for c in an["checks"] if c["key"] == key)


def _row(an, rid):
    return next(r for r in an["tender"]["rows"] if r["id"] == rid)


# ---------------------------------------------------------------- the dosing skid, counted by hand
def test_dosing_bom_counted_by_hand(dosing):
    L = _lines(dosing)
    pcs = {  # (type, size, rating, material): (qty, tags)
        ("metering_pump", "20L/H", "PN10", "PVDF"): (2, ["P-201A", "P-201B"]),
        ("tank", "2000L", "ATM", "PE100"): (1, ["T-201"]),
        ("pulsation_dampener", "DN15", "PN16", "PVDF"): (1, ["PD-201"]),
        ("calibration_column", "DN25", "PN10", "PVC-U"): (1, ["CC-201"]),
        ("ball_valve", "DN40", "PN10", "PVC-U"): (1, ["V-201"]),
        ("ball_valve", "DN25", "PN10", "PVC-U"): (3, ["V-202", "V-203", "V-209"]),  # V-209 isolates the calibration column
        ("ball_valve", "DN15", "PN16", "PVC-U"): (1, ["V-208"]),
        ("relief_valve", "DN15", "PN16", "PVC-U"): (2, ["PSV-204", "PSV-205"]),
        ("back_pressure_valve", "DN15", "PN16", "PVC-U"): (2, ["V-206", "V-207"]),
        ("y_strainer", "DN40", "PN10", "PVC-U"): (1, ["S-201"]),
        ("injection_quill", "DN15", "PN16", "PVC-U"): (1, ["INJ-201"]),
        ("pressure_transmitter", "DN15", "PN16", "PVDF"): (2, ["PT-202", "PT-202"]),  # the planted copy error
        ("flow_transmitter", "DN15", "PN16", "PVC-U"): (1, ["FT-201"]),
        ("level_transmitter", "DN50", "PN10", "PVDF"): (1, ["LT-201"]),
        ("tee", "DN40x25", "PN10", "PVC-U"): (2, []),
        ("tee", "DN15", "PN16", "PVC-U"): (1, []),
        ("elbow", "DN25", "PN10", "PVC-U"): (2, []),
    }
    for k, (qty, tags) in pcs.items():
        assert L[k]["qty"] == qty and L[k]["unit"] == "pcs" and L[k]["tags"] == tags, k
    # pipe, mm: DN40 400 + 400 + 500; DN25 2 x 1500 + 400 + 200 (calibration column branch);
    # DN15 2 x 2800 + 300 + 600 + 200 + 300 (discharge headers, dampener and PSV branches)
    pipe = {("pipe", "DN40", "PN10", "PVC-U"): 1300, ("pipe", "DN25", "PN10", "PVC-U"): 3600,
            ("pipe", "DN15", "PN16", "PVC-U"): 7000}
    for k, mm in pipe.items():
        assert abs(L[k]["qty_mm"] - mm) < 1 and L[k]["unit"] == "m" and L[k]["qty"] == round(mm / 1000, 2), k
    assert set(L) == set(pcs) | set(pipe)  # nothing more than the drawing shows
    assert dosing["title"]["dwg_no"] == "PC-DS-201" and dosing["title"]["rev"] == "B" and dosing["units"]["name"] == "mm"
    assert [r["rev"] for r in dosing["revisions"]] == ["A", "B"]


def test_ro_rack_bom_counted_by_hand(ro):
    L = _lines(ro)
    pcs = {
        ("ro_vessel", "8in", "1200 psi", "FRP"): (6, [f"PV-{n}" for n in range(301, 307)]),
        ("ball_valve", "DN150", "CL600", "SDSS"): (1, ["V-301"]),
        ("ball_valve", "DN100", "CL600", "SDSS"): (1, ["V-302"]),
        ("ball_valve", "", "PN10", "PVC-U"): (1, ["V-305"]),  # the planted valve with no size
        ("butterfly_valve", "DN80", "PN10", "PVC-U"): (1, ["V-303"]),
        ("check_valve", "DN80", "PN10", "PVC-U"): (1, ["V-304"]),
        ("sample_valve", "DN10", "PN16", "SS316L"): (6, [f"SP-{n}" for n in range(301, 307)]),
        ("sample_valve", "DN10", "CL600", "SDSS"): (2, ["SP-307", "SP-308"]),
        ("pressure_transmitter", "DN15", "CL600", "SS316L"): (1, ["PT-301"]),
        ("pressure_transmitter", "DN15", "CL600", "SDSS"): (1, ["PT-302"]),
        ("pressure_transmitter", "DN15", "PN16", "SS316L"): (1, ["PT-303"]),
        ("dp_transmitter", "DN15", "CL600", "SDSS"): (1, ["PDT-301"]),
        ("flow_transmitter", "DN80", "PN16", "SS316L"): (1, ["FT-301"]),
        ("conductivity_analyzer", "DN15", "PN10", "SS316L"): (1, ["CIT-301"]),
        ("tee", "DN150x50", "CL600", "SDSS"): (6, []),
        ("tee", "DN100x50", "CL600", "SDSS"): (6, []),
        ("tee", "DN80x40", "PN10", "PVC-U"): (6, []),
        ("elbow", "DN150", "CL600", "SDSS"): (1, []),
        ("elbow", "DN100", "CL600", "SDSS"): (1, []),
        ("elbow", "DN80", "PN10", "PVC-U"): (1, []),
    }
    for k, (qty, tags) in pcs.items():
        assert L[k]["qty"] == qty and L[k]["tags"] == tags, k
    pipe = {("pipe", "DN150", "CL600", "SDSS"): 400 + 500 + 4500,        # feed inlet, to the header, header
            ("pipe", "DN100", "CL600", "SDSS"): 4420 + 500 + 1000,       # concentrate header and outlet
            ("pipe", "DN80", "PN10", "PVC-U"): 4420 + 500 + 300 + 400 + 800,
            ("pipe", "DN50", "CL600", "SDSS"): 6 * 1000 + 6 * 600,       # feed and concentrate branches, one spec
            ("pipe", "DN40", "PN10", "PVC-U"): 6 * 1400}
    for k, mm in pipe.items():
        assert abs(L[k]["qty_mm"] - mm) < 1, (k, L[k]["qty_mm"], mm)
    assert set(L) == set(pcs) | set(pipe)
    dn50 = L[("pipe", "DN50", "CL600", "SDSS")]
    assert dn50["services"] == ["CONC", "HP"] and len(dn50["layers"]) == 2  # traceable to both layers
    assert L[("ball_valve", "DN150", "CL600", "SDSS")]["bar"] == 110  # CL600 compares as PN110


# ---------------------------------------------------------------- checks find the planted mistakes, by name
def test_planted_mistakes_are_found_and_named(dosing, ro):
    dup = _check(dosing, "dup_tags")
    assert dup["status"] == "fail" and [f["tags"] for f in dup["findings"]] == [["PT-202"]]
    assert "PT-202" in dup["findings"][0]["text"] and len(dup["findings"][0]["hl"]) == 2
    miss = _check(ro, "missing_attrs")
    assert miss["status"] == "fail" and len(miss["findings"]) == 1
    assert miss["findings"][0]["tags"] == ["V-305"] and "SIZE" in miss["findings"][0]["text"]
    assert _check(ro, "dup_tags")["status"] == "ok" and _check(dosing, "missing_attrs")["status"] == "ok"
    # Rev B has the DN15 tee of the dampener branch; Rev A has DN15 pipe and no DN15 fitting at all
    assert _check(dosing, "pipe_no_fittings")["status"] == "ok" and _check(ro, "pipe_no_fittings")["status"] == "ok"
    nf = _check(_an("chem_dosing_skid_rev_A.dxf"), "pipe_no_fittings")
    assert nf["status"] == "warn" and [f["tags"] for f in nf["findings"]] == [["PIPE-CHEM-DN15-PVCU-PN16"]]
    assert _check(dosing, "rev_compare")["status"] == "skip"


def test_unmatched_items_are_not_priced(dosing, ro):
    L = _lines(dosing)
    inj = L[("injection_quill", "DN15", "PN16", "PVC-U")]
    assert inj["priced"] is False and inj["material_cost"] is None and inj["hours"] is None and "מספק" in inj["reason"]
    R = _lines(ro)
    assert R[("ball_valve", "", "PN10", "PVC-U")]["priced"] is False and "SIZE" in R[("ball_valve", "", "PN10", "PVC-U")]["reason"]
    assert R[("conductivity_analyzer", "DN15", "PN10", "SS316L")]["priced"] is False
    assert R[("pressure_transmitter", "DN15", "CL600", "SS316L")]["priced"] is False  # no 316L transmitter for HP
    q = engbom.quote(ro, 240, 12, 15)
    assert sorted(t for u in q["unpriced"] for t in u["tags"]) == ["CIT-301", "PT-301", "V-305"]
    assert {ln["line"] for ln in q["lines"]}.isdisjoint({u["line"] for u in q["unpriced"]})
    nop = _check(ro, "no_price")
    assert nop["status"] == "warn" and sorted(t for f in nop["findings"] for t in f["tags"]) == ["CIT-301", "PT-301", "V-305"]


def test_totals_equal_the_arithmetic(dosing):
    # material, priced lines only (catalogue prices x quantities read above); INJ-201 has no price
    materials = (2 * 9800 + 4600 + 245 + 3 * 135 + 95 + 2 * 1150 + 2 * 980 + 520 + 2 * 3900 + 6200 + 4700
                 + 2 * 38 + 7 + 2 * 9 + 3200 + 850 + 1.3 * 39 + 3.6 * 26 + 7.0 * 19)
    # hours = qty x base x material factor x max(1, DN/50) for pipe, valves, fittings
    hours = (2 * 4.0 * 1.2 + 6.0 + 1.0 + 3 * 1.0 + 1.0 + 2 * 1.2 + 2 * 1.2 + 1.0 + 2 * 1.5 * 1.2 + 2.5 + 2.0 * 1.2
             + 2 * 0.8 + 0.8 + 2 * 0.6 + 2.0 * 1.2 + 1.5 + 1.3 * 0.6 + 3.6 * 0.6 + 7.0 * 0.6)
    assert materials == pytest.approx(52853.30, abs=0.005) and hours == pytest.approx(49.54, abs=0.005)
    for rate, oh, m in ((240, 12, 15), (180, 0, 0), (400, 25, 30)):
        q = engbom.quote(dosing, rate, oh, m)
        t = q["totals"]
        assert t["materials"] == pytest.approx(materials, abs=0.01) and t["labour_hours"] == pytest.approx(hours, abs=0.01)
        labour = round(hours * rate, 2)
        overhead = round((round(materials, 2) + labour) * oh / 100, 2)
        margin = round((round(materials, 2) + labour + overhead) * m / 100, 2)
        assert t["labour"] == pytest.approx(labour, abs=0.01) and t["overhead"] == pytest.approx(overhead, abs=0.01)
        assert t["margin"] == pytest.approx(margin, abs=0.01)
        assert t["total_before_vat"] == pytest.approx(round(materials, 2) + labour + overhead + margin, abs=0.02)
    q = engbom.quote(dosing, 240, 12, 15)
    assert q["totals"]["total_before_vat"] == 83388.86 and q["validity_days"] == 30 and q["exclusions"]
    assert [u["tags"] for u in q["unpriced"]] == [["INJ-201"]]
    assert {c["key"] for c in q["open_checks"]} == {"dup_tags", "no_price"}
    # every priced line shows its own hours and the factors they came from
    pd = next(ln for ln in q["lines"] if ln["tags"] == ["PD-201"])
    assert pd["hours"] == 2.4 and pd["hours_basis"]["base"] == 2.0 and pd["hours_basis"]["material_factor"] == 1.2
    assert "max(1, DN/50)" in q["hours_formula"]
    with pytest.raises(ValueError):
        engbom.check_inputs(5000, 12, 15)
    with pytest.raises(ValueError):
        engbom.check_inputs(240, float("nan"), 15)


def test_ro_quote_total_and_labour_by_hand(ro):
    """The RO rack, written out line by line from the catalogue (V-305, PT-301 and CIT-301 have no price)."""
    materials = (6 * 19500 + 68000 + 41000 + 1450 + 1280 + 2 * 1950 + 6 * 380 + 6400 + 3100 + 9600 + 8900
                 + 6 * 3900 + 6 * 2600 + 6 * 120 + 2800 + 1700 + 75
                 + 5.4 * 1480 + 5.92 * 980 + 6.42 * 88 + 9.6 * 430 + 8.4 * 39)
    # qty x base x material factor (FRP 1.2, SDSS 3.0, SS316L 1.6) x max(1, DN/50) for pipe, valves and fittings;
    # each line's hours are rounded to 0.01 as the BOM shows them, then added
    per_line = [6 * 8.0 * 1.2, 1.0 * 3.0 * 3, 1.0 * 3.0 * 2, 1.2 * 1.6, 1.0 * 1.6, 2 * 0.5 * 3.0, 6 * 0.5 * 1.6,
                1.5 * 3.0, 1.5 * 1.6, 2.5 * 1.6, 2.0 * 3.0,
                6 * 0.8 * 3.0 * 3, 6 * 0.8 * 3.0 * 2, 6 * 0.8 * 1.6, 0.6 * 3.0 * 3, 0.6 * 3.0 * 2, 0.6 * 1.6,
                5.4 * 0.6 * 3.0 * 3, 5.92 * 0.6 * 3.0 * 2, 6.42 * 0.6 * 1.6, 9.6 * 0.6 * 3.0, 8.4 * 0.6]
    hours = round(sum(round(h, 2) for h in per_line), 2)
    assert materials == pytest.approx(326019.16, abs=0.005) and hours == 269.41
    q = engbom.quote(ro, 240, 12, 15)
    t = q["totals"]
    assert t["materials"] == pytest.approx(materials, abs=0.01) and t["labour_hours"] == hours
    assert t["labour"] == round(hours * 240, 2) == 64658.40
    assert t["overhead"] == round((326019.16 + 64658.40) * 0.12, 2) == 46881.31
    assert t["margin"] == round((326019.16 + 64658.40 + 46881.31) * 0.15, 2) == 65633.83
    assert t["total_before_vat"] == 503192.70
    assert any("42 (6 כלים × 7)" in x for x in q["exclusions"])  # membrane elements, said and not priced
    assert any("אוגנים" in x for x in q["exclusions"]) and any("rack" in x for x in q["exclusions"])


def test_tender_matrix(dosing, ro):
    d = {r["id"]: r["status"] for r in dosing["tender"]["rows"]}
    assert d == {"T-1": "met", "T-2": "met", "T-3": "met", "T-4": "met", "T-5": "met", "T-6": "unknown"}
    assert _row(dosing, "T-3")["tags"] == ["P-201A", "P-201B"] and "STANDBY" in _row(dosing, "T-3")["detail"]
    assert set(_row(dosing, "T-4")["tags"]) == {"PT-202"}
    r = {r["id"]: r["status"] for r in ro["tender"]["rows"]}
    assert r == {"T-1": "not_met", "T-2": "met", "T-3": "unknown", "T-4": "unknown", "T-5": "met", "T-6": "unknown"}
    t1 = _row(ro, "T-1")
    assert t1["tags"] == ["PT-301"] and "SS316L" in t1["detail"] and t1["hl"]
    assert "אין משאבות" in _row(ro, "T-3")["detail"]
    assert "CL600=PN110" in ro["tender"]["rating_note"]


def test_class_ratings_map_to_nominal_pn():
    for cl, pn in ((150, 20), (300, 50), (600, 110), (900, 150), (1500, 260)):
        assert engbom.norm_rating(f"CL{cl}") == (f"CL{cl}", float(pn))
        assert engbom.norm_rating(f"{cl}#")[1] == float(pn)
    assert engbom.norm_rating("PN100") == ("PN100", 100.0) and engbom.norm_rating("CL700")[1] is None


# ---------------------------------------------------------------- defensive parsing on drawings made here
def _doc(insunits=4):
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = insunits
    for name in ("VLV-BALL", "EQ-PUMP-MD", "INST-PT"):
        v = doc.blocks.new(name)
        v.add_line((-150, 0), (150, 0))
        for tag in ("TAG", "SIZE", "PN", "MAT", "SERVICE", "DUTY", "LOC"):
            v.add_attdef(tag, (0, 0), dxfattribs={"height": 50})
    return doc


def _title(doc, **vals):
    tb = doc.blocks.new("TITLEBLOCK")
    for tag in ("DWG_NO", "REV", "TITLE", "SCALE", "DATE", "DRAWN", "CHECKED"):
        tb.add_attdef(tag, (0, 0), dxfattribs={"height": 50})
    doc.modelspace().add_blockref("TITLEBLOCK", (0, -2000)).add_auto_attribs(vals)


def _bytes(doc) -> bytes:
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode("utf-8")


def _run(doc) -> dict:
    return engbom.analyse_bytes(_bytes(doc), {"id": "t", "filename": "t.dxf"})


def _raw(entities: str) -> bytes:
    """A minimal ASCII DXF, written by hand: only an ENTITIES section."""
    return ("0\nSECTION\n2\nENTITIES\n" + entities + "0\nENDSEC\n0\nEOF\n").encode()


def _line(layer: str, x1, y1, x2, y2) -> str:
    return f"0\nLINE\n8\n{layer}\n10\n{x1}\n20\n{y1}\n11\n{x2}\n21\n{y2}\n"


def test_units_metres_unitless_and_arc_length():
    doc = _doc(insunits=6)  # metres
    _title(doc, DWG_NO="X-1", REV="A", SCALE="1:1")
    msp = doc.modelspace()
    msp.add_line((0, 0), (2.5, 0), dxfattribs={"layer": "PIPE-LP-DN100-PE100-PN10"})
    msp.add_lwpolyline([(0, 0, 1), (2, 0, 0)], format="xyb", dxfattribs={"layer": "PIPE-LP-DN100-PE100-PN10"})  # half circle, r=1
    msp.add_arc((0, 0), 1, 0, 90, dxfattribs={"layer": "PIPE-LP-DN100-PE100-PN10"})  # quarter circle
    an = _run(doc)
    ln = _lines(an)[("pipe", "DN100", "PN10", "PE100")]
    assert abs(ln["qty_mm"] - (2500 + 3141.59 + 1570.80)) < 1 and an["units"]["name"] == "m"
    assert _check(an, "units_scale")["status"] == "ok"
    doc = _doc(insunits=0)  # not set: millimetres assumed, and said
    doc.modelspace().add_line((0, 0), (1000, 0), dxfattribs={"layer": "PIPE-LP-DN100-PE100-PN10"})
    an = _run(doc)
    assert an["units"]["assumed"] and _lines(an)[("pipe", "DN100", "PN10", "PE100")]["qty"] == 1.0
    uf = _check(an, "units_scale")
    assert uf["status"] == "warn" and any("$INSUNITS=0" in f["text"] for f in uf["findings"])


@pytest.mark.parametrize("scale,status,priced", [
    ("1:20", "ok", True), ("", "missing", True), ("-", "missing", True),
    ("AS NOTED", "text", False), ("NONE", "text", False), ("NTS", "nts", False), ("N.T.S.", "nts", False),
])
def test_scale_blank_warns_and_text_does_not_price_pipe(scale, status, priced):
    doc = _doc()
    _title(doc, DWG_NO="X-2", REV="A", SCALE=scale)
    doc.modelspace().add_line((0, 0), (5000, 0), dxfattribs={"layer": "PIPE-CHEM-DN25-PVCU-PN10"})
    an = _run(doc)
    ln = _lines(an)[("pipe", "DN25", "PN10", "PVC-U")]
    assert an["scale_status"] == status and ln["priced"] is priced and ln["qty"] == 5.0  # the length is always listed
    us = _check(an, "units_scale")
    assert us["status"] == ("ok" if status == "ok" else "warn")
    if status == "missing":
        assert "לא צוין" in us["findings"][0]["text"]
    if status == "text":
        assert scale in ln["reason"] and "אינו מספר" in ln["reason"]
    if status == "nts":
        assert an["nts"] and "NTS" in ln["reason"]


def test_no_attributes_unknown_and_nested_blocks():
    doc = _doc()
    msp = doc.modelspace()
    msp.add_blockref("VLV-BALL", (0, 0))  # no attributes at all
    m = doc.blocks.new("MYSTERY")
    m.add_circle((0, 0), 10)
    msp.add_blockref("MYSTERY", (500, 0))
    msp.add_blockref("MYSTERY", (900, 0))
    skid = doc.blocks.new("SKID-ASSY")  # an unrecognised block that holds a valve and a pipe
    skid.add_blockref("VLV-BALL", (100, 0)).add_auto_attribs({"TAG": "V-900", "SIZE": "DN50", "PN": "PN16", "MAT": "SS316L"})
    skid.add_line((0, 0), (750, 0), dxfattribs={"layer": "PIPE-PERM-DN50-SS316L-PN16"})
    ref = msp.add_blockref("SKID-ASSY", (2000, 0), dxfattribs={"xscale": 2, "yscale": 2})
    an = _run(doc)
    tags = sorted(it["tag"] for it in an["items"])
    assert tags == ["", "V-900"]
    miss = _check(an, "missing_attrs")
    assert miss["status"] == "fail" and any("VLV-BALL בלי תג" in f["text"] for f in miss["findings"])
    unk = _check(an, "unknown_blocks")
    assert unk["status"] == "warn" and "MYSTERY (2" in unk["findings"][0]["text"] and "SKID-ASSY" not in json.dumps(unk)
    pipe = _lines(an)[("pipe", "DN50", "PN16", "SS316L")]
    assert abs(pipe["qty_mm"] - 1500) < 1 and pipe["hl"] == [ref.dxf.handle]  # scaled x2, highlighted on the parent
    nested = next(it for it in an["items"] if it["tag"] == "V-900")
    assert nested["hl"] == ref.dxf.handle and nested["x"] == 2200
    assert engbom.tender_check(an["items"], an["bom"], an["title"])["rows"][4]["status"] == "not_met"  # no title block


def test_inch_sizes_become_dn_and_huge_dn_is_kept_as_text():
    assert engbom.norm_size('2"') == ("DN50", [50]) and engbom.norm_size("1-1/2in") == ("DN40", [40])
    assert engbom.norm_size("6 in") == ("DN150", [150]) and engbom.norm_size("8in", to_dn=False) == ("8in", [200])
    doc = _doc()
    msp = doc.modelspace()
    msp.add_blockref("VLV-BALL", (0, 0)).add_auto_attribs({"TAG": "V-1", "SIZE": "1in", "PN": "PN16", "MAT": "PVC-U"})
    msp.add_blockref("VLV-BALL", (500, 0)).add_auto_attribs({"TAG": "V-2", "SIZE": "DN" + "9" * 5000, "PN": "PN16", "MAT": "PVC-U"})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "PIPE-CHEM-DN" + "9" * 5000 + "-PVCU-PN10"})
    t0 = time.perf_counter()
    an = _run(doc)
    assert time.perf_counter() - t0 < 1.0
    L = _lines(an)
    assert L[("ball_valve", "DN25", "PN16", "PVC-U")]["tags"] == ["V-1"]
    huge = next(ln for ln in an["bom"] if ln["tags"] == ["V-2"])
    assert huge["priced"] is False and huge["dns"] == [] and len(huge["size"]) <= 41  # no DN, no overflow, a short string


def test_rev_key_orders_letters_before_issued_numbers():
    assert sorted(["1", "B", "0", "AA", "A", "Z", "10", "2"], key=engbom.rev_key) == ["A", "B", "Z", "AA", "0", "1", "2", "10"]


def test_approval_ref_carries_the_file_hash(dosing):
    q = engbom.quote(dosing, 240, 12, 15)
    a = engbom.request_payload({**dosing, "meta": {"filename": "a.dxf", "sha256": "0123456789abcdef"}}, q)
    b = engbom.request_payload({**dosing, "meta": {"filename": "b.dxf", "sha256": "fedcba9876543210"}}, q)
    assert a["ref"] == "engbom:PC-DS-201:B:0123456789" and a["ref"] != b["ref"]  # same number and rev, two files
    assert "שורה אחת בלי מחיר" in a["request"] and "19 שורות מתומחרות" in a["request"]  # Hebrew singular and plural


# ---------------------------------------------------------------- the tender rules, on drawings made here
def test_tender_checks_every_service_of_a_pipe_line():
    """One BOM line (DN50 PVC-U PN16) drawn on a CHEM layer and on an HP layer: judged once per service."""
    doc = _doc()
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "PIPE-CHEM-DN50-PVCU-PN16"})
    msp.add_line((0, 500), (1000, 500), dxfattribs={"layer": "PIPE-HP-DN50-PVCU-PN16"})
    an = _run(doc)
    ln = _lines(an)[("pipe", "DN50", "PN16", "PVC-U")]
    assert ln["services"] == ["CHEM", "HP"] and len(an["bom"]) == 1
    t1, t2 = _row(an, "T-1"), _row(an, "T-2")
    assert t1["status"] == "not_met" and t1["tags"] == ["PIPE-HP-DN50-PVCU-PN16"] and "PVC-U בשירות HP" in t1["detail"]
    assert t2["status"] == "not_met" and t2["tags"] == ["PIPE-HP-DN50-PVCU-PN16"] and "PN80" in t2["detail"]
    hp_hl = {h for h in t1["hl"]}
    assert hp_hl and hp_hl < set(ln["hl"])  # the HP segment only is lit, not the CHEM one


def test_tender_frp_only_for_vessels_and_pipe_and_unknown_service():
    doc = _doc()
    msp = doc.modelspace()
    msp.add_blockref("VLV-BALL", (0, 0)).add_auto_attribs({"TAG": "V-1", "SIZE": "DN50", "PN": "PN100", "MAT": "FRP", "SERVICE": "HP"})
    msp.add_blockref("VLV-BALL", (500, 0)).add_auto_attribs({"TAG": "V-2", "SIZE": "DN50", "PN": "PN16", "MAT": "PVC-U", "SERVICE": "FOO"})
    an = _run(doc)
    t1 = _row(an, "T-1")
    assert t1["status"] == "not_met" and t1["tags"] == ["V-1"] and "מותר רק לכלי לחץ ולצנרת" in t1["detail"]
    assert "SERVICE לא מוכר" in t1["detail"] and "V-2 (FOO)" in t1["detail"]


def test_tender_pumps_untagged_and_whole_tag_match():
    doc = _doc()
    msp = doc.modelspace()
    for x in (0, 500):  # two pumps, no TAG
        msp.add_blockref("EQ-PUMP-MD", (x, 0)).add_auto_attribs({"SIZE": "20 l/h", "PN": "PN10", "MAT": "PVDF", "SERVICE": "CHEM", "DUTY": "DUTY"})
    an = _run(doc)
    for rid in ("T-3", "T-4"):
        assert _row(an, rid)["status"] == "unknown" and "בלי תג" in _row(an, rid)["detail"], rid
    # P-1 and P-10: the transmitter on the discharge of P-10 says nothing about P-1
    doc = _doc()
    msp = doc.modelspace()
    for x, tag, duty in ((0, "P-1", "DUTY"), (500, "P-10", "STANDBY")):
        msp.add_blockref("EQ-PUMP-MD", (x, 0)).add_auto_attribs({"TAG": tag, "SIZE": "20 l/h", "PN": "PN10", "MAT": "PVDF",
                                                                 "SERVICE": "CHEM", "DUTY": duty})
    msp.add_blockref("INST-PT", (500, 300)).add_auto_attribs({"TAG": "PT-10", "SIZE": "DN15", "PN": "PN16", "MAT": "PVDF",
                                                              "SERVICE": "CHEM", "LOC": "P-10 DISCH"})
    an = _run(doc)
    t4 = _row(an, "T-4")
    assert t4["status"] == "not_met" and t4["tags"] == ["P-1"] and "P-10" not in t4["tags"]


# ---------------------------------------------------------------- hostile files, made here
@pytest.mark.parametrize("data,name", [
    (b"", "a.dxf"), (b"   \n  ", "a.dxf"), (b"%PDF-1.7 scanned", "scan.dxf"), (b"AC1032\x00\x00", "a.dxf"),
    (b"hello, this is text", "a.dxf"), (b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, "a.dxf"),
    (b"x", "drawing.pdf"), (b"x", "drawing.dwg"), (b"x", "drawing.txt"),
])
def test_not_a_dxf_is_refused_by_the_upload_check(data, name):
    """The cheap checks on the bytes. A file that starts like a DXF and is broken inside passes these and is
    refused by the parser (the next test)."""
    with pytest.raises(ValueError):
        engbom.check_bytes(data, name)


@pytest.mark.parametrize("data", [
    b"", b"   \n  ", b"%PDF-1.7 scanned", b"AC1032\x00\x00", b"hello, this is text", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50,
    b"  0\nSECTION\n  2\nENTITIES\n  0\nLINE\n 10\nabc\n", b"  0\nSECTION\n  2\nHEADER\n  9\n",
    b"  0\nSECTION\n  2\nENTITIES\n  0\nENDSEC\n  0\nEOF\n",                     # well formed and empty
])
def test_not_a_dxf_is_refused_by_the_parser_itself(data):
    """read_doc on its own (a stored file, or a caller that skipped check_bytes) gives a Hebrew ValueError."""
    with pytest.raises(ValueError) as e:
        engbom.read_doc(data)
    assert any("֐" <= ch <= "׿" for ch in str(e.value))


def test_binary_dxf_is_refused_with_its_own_message():
    data = b"AutoCAD Binary DXF\r\n\x1a\x00" + b"\x00\x00SECTION\x00" * 20
    for f in (lambda: engbom.check_bytes(data, "plant.dxf"), lambda: engbom.read_doc(data)):
        with pytest.raises(ValueError) as e:
            f()
        assert "בינארי" in str(e.value) and "ASCII" in str(e.value)


@pytest.mark.parametrize("coord", ["nan", "inf", "-inf", "1e999", "1e12"])
def test_nan_inf_and_huge_coordinates_are_refused(coord):
    for data in (_raw(_line("PIPE-CHEM-DN25-PVCU-PN10", 0, 0, coord, 0)), _raw(_line("0", coord, 0, 5, 0)),
                 _raw(f"0\nCIRCLE\n8\n0\n10\n0\n20\n0\n40\n{coord}\n")):
        t0 = time.perf_counter()
        with pytest.raises(ValueError) as e:
            engbom.check_bytes(data, "x.dxf")
            engbom.analyse_bytes(data, {"id": "t"})
        assert time.perf_counter() - t0 < 1.0
        assert "קואורדינטה" in str(e.value) or "לא סביר" in str(e.value), str(e.value)


def test_pipe_longer_than_10_km_is_refused_with_a_units_hint():
    data = _raw(_line("PIPE-CHEM-DN25-PVCU-PN10", 0, 0, 20_000_000, 0))  # 20 km in millimetres
    with pytest.raises(ValueError) as e:
        engbom.analyse_bytes(data, {"id": "t"})
    assert "אורך צנרת לא סביר" in str(e.value) and "$INSUNITS" in str(e.value)


def test_minsert_is_counted_before_it_is_expanded():
    doc = _doc()
    leaf = doc.blocks.new("LEAF")
    leaf.add_line((0, 0), (1, 0))
    doc.modelspace().add_blockref("LEAF", (0, 0)).grid(size=(420, 420), spacing=(2, 2))  # 176,400 copies in one entity
    data = _bytes(doc)
    t0 = time.perf_counter()
    with pytest.raises(ValueError) as e:
        engbom.check_bytes(data, "minsert.dxf")
        engbom.analyse_bytes(data, {"id": "t"})
    assert time.perf_counter() - t0 < 1.0 and "MINSERT" in str(e.value)


def _fan(copies: int) -> bytes:
    """copies x a block of 130 inserts x a block of one line. Each copy counts 1 + 130 x (4 + 4) = 1,041: an
    entity reached through a block counts NESTED_COST = 4."""
    doc = _doc()
    leaf = doc.blocks.new("LEAF")
    leaf.add_line((0, 0), (10, 0))
    fan = doc.blocks.new("FAN")
    for i in range(130):
        fan.add_blockref("LEAF", (0, i * 2))
    for k in range(copies):
        doc.modelspace().add_blockref("FAN", (k * 20, 0))
    return _bytes(doc)


def test_renderer_fan_out_is_bounded_in_time_and_size():
    engbom.read_doc(_raw(_line("0", 0, 0, 1, 0)))  # ezdxf imported before the clock starts
    data = _fan(38)  # 38 x 1,041 = 39,558: just under the 40,000 budget, 9,880 entities opened twice
    t0 = time.perf_counter()
    engbom.check_bytes(data, "fan.dxf")
    an = engbom.analyse_bytes(data, {"id": "t"})
    took = time.perf_counter() - t0
    assert took < 3.0, took
    prims = sum(an["svg"].count(f"<{t}") for t in ("line", "polyline", "polygon", "circle", "text"))
    assert 4940 <= prims <= engbom.MAX_PRIMS
    assert len(json.dumps(engbom.public(an), ensure_ascii=False)) < engbom.MAX_RESPONSE
    data = _fan(39)  # 40,599: over the budget, refused before anything is expanded
    t0 = time.perf_counter()
    with pytest.raises(ValueError) as e:
        engbom.analyse_bytes(data, {"id": "t"})
    assert time.perf_counter() - t0 < 1.0 and "MINSERT" in str(e.value)


def test_picture_is_cut_at_the_primitive_budget_and_says_so():
    data = _raw("".join(_line("0", i, 0, i, 5) for i in range(14_000)))
    t0 = time.perf_counter()
    an = engbom.analyse_bytes(data, {"id": "t"})
    assert time.perf_counter() - t0 < 3.0
    assert an["svg"].count("<line") <= engbom.MAX_PRIMS and an["svg_note"]


def test_many_records_are_refused_before_parsing():
    data = _raw("".join("0\nPOINT\n8\n0\n10\n1\n20\n1\n" for _ in range(40_000)))
    t0 = time.perf_counter()
    with pytest.raises(ValueError) as e:
        engbom.read_doc(data)
    assert time.perf_counter() - t0 < 1.0 and "15,000" in str(e.value)


XSS = ['<img src=x onerror="window.__x_img=1">', '<svg onload="window.__x_svg=1">', '<script>window.__x_script=1</script>']


def _xss_doc():
    doc = _doc()
    _title(doc, DWG_NO=XSS[0], REV=XSS[1], TITLE=XSS[2], SCALE="1:1", DATE=XSS[0], DRAWN=XSS[1], CHECKED=XSS[2])
    msp = doc.modelspace()
    msp.add_blockref("VLV-BALL", (0, 0)).add_auto_attribs({"TAG": XSS[0], "SIZE": XSS[1], "PN": "PN16", "MAT": XSS[2], "SERVICE": XSS[1]})
    msp.add_blockref("VLV-BALL", (500, 0)).add_auto_attribs({"TAG": "V-1", "SIZE": "DN25", "PN": "PN10", "MAT": "PVC-U", "SERVICE": "CHEM",
                                                            "LOC": XSS[2] + "x" * 5000})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "PIPE-CHEM-DN25-PVCU-PN10-XSSLAYER"})
    msp.add_line((0, 300), (1000, 300), dxfattribs={"layer": "XSSPLAIN"})
    msp.add_text(XSS[1], dxfattribs={"height": 100, "layer": "NOTES"})
    unk = doc.blocks.new("EQ-XSSBLOCK")
    unk.add_circle((0, 0), 10)
    msp.add_blockref("EQ-XSSBLOCK", (2000, 0))
    return doc


def xss_bytes() -> bytes:
    """ezdxf refuses < > = in layer and block names, so they go into the file text after writing: a CAD
    program or a script can still write them, and the reader must not trust them."""
    data = _bytes(_xss_doc())
    for k, v in ((b"XSSLAYER", b'<img src=x onerror="window.__x_layer=1">'), (b"XSSPLAIN", b'<svg onload="window.__x_lay2=1">'),
                 (b"XSSBLOCK", b"<script>window.__x_block=1</script>")):
        data = data.replace(k, v)
    return data


def test_hostile_strings_are_cut_and_the_picture_escapes_them():
    an = engbom.analyse_bytes(xss_bytes(), {"id": "t", "filename": "xss.dxf"})
    s = an["svg"]
    assert s.count("<svg") == 1 and "<img" not in s and "<script" not in s and "<b>" not in s
    assert "&lt;img" in s or "&lt;svg" in s
    out = json.dumps(engbom.public(an), ensure_ascii=False)
    assert "__x_layer" in out.lower() and "__x_block" in out.lower()  # the payloads were read (escaping is the page's job)
    assert "x" * (engbom.MAX_TEXT + 2) not in out  # a 5,000-character attribute is cut to MAX_TEXT
    assert len(an["meta"].get("filename", "")) <= 80


def test_svg_has_the_items_and_escapes_text(ro):
    s = ro["svg"]
    assert s.startswith("<svg") and 'direction="ltr"' in s and "<script" not in s
    for ln in ro["bom"]:
        for h in ln["hl"]:
            assert f'data-eb="{h}"' in s, (ln["line"], h)
    assert "PV-301" in s and "PC-RO-301" in s
    doc = _doc()
    doc.modelspace().add_text("<script>alert(1)</script>", dxfattribs={"height": 100})
    assert "&lt;script&gt;" in _run(doc)["svg"]


def test_csv_guards_formula_injection():
    doc = _doc()
    doc.modelspace().add_blockref("VLV-BALL", (0, 0)).add_auto_attribs(
        {"TAG": "=HYPERLINK(\"http://x\")", "SIZE": "DN25", "PN": "PN10", "MAT": "PVC-U"})
    an = _run(doc)
    an["meta"] = {"filename": "@evil.dxf"}
    rows = list(csv.reader(io.StringIO(engbom.bom_csv(an))))
    cells = [c for r in rows for c in r]
    assert any(c.startswith("'=HYPERLINK") for c in cells)
    assert not any(c[:1] in ("=", "+", "@") for c in cells)


# ---------------------------------------------------------------- API: roles, limits, revisions, approval, removal
@pytest.fixture(scope="module")
def client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from plant_copilot import auth, engbom_api

    app = FastAPI()
    app.include_router(engbom_api.router)
    c = TestClient(app, raise_server_exceptions=False)
    hdr = lambda u, pin: {"Authorization": "Bearer " + auth.login(u, pin)["token"]}  # noqa: E731
    return c, {"eng": hdr("yossi", "3333"), "eng2": hdr("eiliya", "2222"), "op": hdr("dana", "1111"), "view": hdr("noa", "4444")}


def _up(c, h, who, data, name="x.dxf"):
    return c.post("/api/engbom/upload", headers=h[who], files={"file": (name, data, "application/dxf")})


def test_api_upload_rules(client):
    c, h = client
    good = (SAMPLES / "ro_rack_section_rev_0.dxf").read_bytes()
    assert _up(c, h, "op", good).status_code == 403 and _up(c, h, "view", good).status_code == 403
    assert _up(c, h, "eng", b"a,b\n1,2\n", "plant.csv").status_code == 400
    r = _up(c, h, "eng", b"%PDF-1.4 scanned drawing", "scan.pdf")
    assert r.status_code == 400 and "מודל ראייה" in r.json()["detail"]
    big = _up(c, h, "eng", b"  0\nSECTION\n" + b"999\n" + b"x" * engbom.MAX_BYTES, "big.dxf")
    assert big.status_code == 400 and "6MB" in big.json()["detail"]
    for bad in (b"  0\nSECTION\n  2\nENTITIES\n  0\nLINE\n 10\nabc\n", b"0\nSECTION\n2\nBLOCKS\n0\nBLOCK\n2\n" + b"\xff" * 300,
                b"999\ncomment only\n"):
        r = _up(c, h, "eng", bad, "broken.dxf")
        assert r.status_code == 400, (bad[:20], r.status_code, r.text)
    r = _up(c, h, "eng", good, "my rack.dxf")
    assert r.status_code == 200 and r.json()["title"]["dwg_no"] == "PC-RO-301" and r.json()["meta"]["by"] == "יוסי כהן"
    again = _up(c, h, "eng", good, "copy.dxf")
    assert again.json()["id"] == r.json()["id"] and again.json()["existing"]  # the same file is the same drawing
    stored = config.DATA_DIR / "engbom" / r.json()["id"]
    assert (stored / "source.dxf").read_bytes() == good and not (config.DATA_DIR / "engbom" / "broken.dxf").exists()


def test_api_hostile_uploads_are_refused_fast_stored_nowhere_and_audited(client):
    c, h = client
    before = sorted(p.name for p in engbom.root().iterdir()) if engbom.root().exists() else []
    doc = _doc()
    leaf = doc.blocks.new("LEAF")
    leaf.add_line((0, 0), (1, 0))
    doc.modelspace().add_blockref("LEAF", (0, 0)).grid(size=(420, 420), spacing=(2, 2))
    cases = {"nan.dxf": _raw(_line("PIPE-CHEM-DN25-PVCU-PN10", "nan", 0, 5, 0)),
             "inf.dxf": _raw(_line("0", 0, 0, "1e999", 0)),
             "minsert.dxf": _bytes(doc),
             "points.dxf": _raw("".join("0\nPOINT\n8\n0\n10\n1\n20\n1\n" for _ in range(20_000))),
             "binary.dxf": b"AutoCAD Binary DXF\r\n\x1a\x00" + b"\x00" * 200}
    for name, data in cases.items():
        t0 = time.perf_counter()
        r = _up(c, h, "eng", data, name)
        assert r.status_code == 400 and time.perf_counter() - t0 < 1.0, (name, r.status_code, r.text)
        assert any("֐" <= ch <= "׿" for ch in r.json()["detail"]), name
    after = sorted(p.name for p in engbom.root().iterdir()) if engbom.root().exists() else []
    assert after == before  # nothing kept
    refused = [x for x in governance.tail(40) if x["tool"] == "engbom_upload_refused"]
    files = {json.dumps(x, ensure_ascii=False) for x in refused}
    for name in cases:
        assert any(name in f for f in files), name


def test_api_a_stored_drawing_that_no_longer_reads_does_not_break_the_list(client, tmp_path):
    c, h = client
    bad = engbom.root() / "20990101-000000-0bad01"
    bad.mkdir(parents=True)
    (bad / "source.dxf").write_bytes(_raw(_line("0", "nan", 0, 5, 0)))
    (bad / "meta.json").write_text(json.dumps({"id": bad.name, "filename": "bad.dxf", "dwg_no": "", "rev": ""}), encoding="utf-8")
    worse = engbom.root() / "20990101-000000-0bad02"
    worse.mkdir()
    (worse / "meta.json").write_text("{not json", encoding="utf-8")
    try:
        lst = c.get("/api/engbom", headers=h["view"])
        assert lst.status_code == 200
        ids = {d["id"]: d for d in lst.json()["drawings"]}
        assert ids["20990101-000000-0bad02"]["broken"] is True and bad.name in ids
        r = c.get(f"/api/engbom/{bad.name}", headers=h["view"])
        assert r.status_code == 400 and len(r.json()["detail"]) < 200 and "קואורדינטה" in r.json()["detail"]
        assert c.get("/api/engbom", headers=h["view"]).status_code == 200  # still lists after the failed open
    finally:  # moved out of the way, never deleted
        for d in (bad, worse):
            shutil.move(str(d), str(tmp_path / d.name))


def test_api_samples_revisions_quote_csv(client):
    c, h = client
    assert c.post("/api/engbom/sample", headers=h["view"], json={"which": "dosing"}).status_code == 403
    assert c.post("/api/engbom/sample", headers=h["op"], json={"which": "nope"}).status_code == 400
    b = c.post("/api/engbom/sample", headers=h["op"], json={"which": "dosing"}).json()
    assert b["prev"] is None or b["prev"]["rev"] != "B"
    a = c.post("/api/engbom/sample", headers=h["op"], json={"which": "dosing_a"}).json()
    assert a["title"]["rev"] == "A"
    b = c.get(f"/api/engbom/{b['id']}", headers=h["view"]).json()  # rev A is loaded now: the comparison runs
    rc = _check(b, "rev_compare")
    text = " | ".join(f["text"] for f in rc["findings"])
    assert rc["status"] == "warn" and b["prev"]["rev"] == "A"
    assert "מד ספיקה DN15 PN16 PVC-U: 0 יח' ב-Rev A, 1 יח' עכשיו" in text
    assert "מפסק מפלס DN50 PN10 PVDF: 1 יח' ב-Rev A, 0 יח' עכשיו" in text
    assert "מגוף כדורי DN25 PN10 PVC-U: 2 יח' ב-Rev A, 3 יח' עכשיו" in text
    assert "צינור DN15 PN16 PVC-U: 6.70 מ' ב-Rev A, 7.00 מ' עכשיו" in text
    assert "צינור DN25 PN10 PVC-U: 3.00 מ' ב-Rev A, 3.60 מ' עכשיו" in text
    assert "תגים שהיו ואינם: LS-201, PT-201" in text and "תגים חדשים: CC-201, FT-201, LT-201, PD-201, V-209" in text
    lst = c.get("/api/engbom", headers=h["view"]).json()
    assert lst["can_upload"] is False and lst["can_send"] is False and len(lst["drawings"]) >= 2
    q = c.get(f"/api/engbom/{b['id']}/quote?rate=240&overhead_pct=12&margin_pct=15", headers=h["view"]).json()
    assert q["totals"]["total_before_vat"] == 83388.86
    bad = c.get(f"/api/engbom/{b['id']}/quote?rate=99999", headers=h["view"])
    assert bad.status_code == 400 and "תעריף" in bad.json()["detail"]
    r = c.get(f"/api/engbom/{b['id']}/bom.csv", headers=h["view"])
    cd = r.headers["content-disposition"]
    assert r.status_code == 200 and r.text.startswith("﻿line,") and 'filename="PC-DS-201_rev_B_BOM.csv"' in cd
    assert "filename*=UTF-8''PC-DS-201_rev_B_BOM.csv" in cd
    assert "INJ-201" in r.text and "Synthetic example prices" in r.text
    assert c.get("/api/engbom/..%2F..%2Fdata", headers=h["view"]).status_code == 404
    assert c.get("/api/engbom/20990101-000000-abcdef", headers=h["view"]).status_code == 404


def test_api_csv_name_with_a_hebrew_drawing_number(client):
    c, h = client
    doc = _doc()
    _title(doc, DWG_NO="שרטוט-7", REV="ב", SCALE="1:10")
    doc.modelspace().add_blockref("VLV-BALL", (0, 0)).add_auto_attribs({"TAG": "V-1", "SIZE": "DN25", "PN": "PN10", "MAT": "PVC-U"})
    did = _up(c, h, "eng", _bytes(doc), "hebrew.dxf").json()["id"]
    r = c.get(f"/api/engbom/{did}/bom.csv", headers=h["view"])
    assert r.status_code == 200, r.text
    cd = r.headers["content-disposition"]
    cd.encode("latin-1")  # a header that is not latin-1 would have been a 500
    assert 'filename="-7_rev_BOM.csv"' in cd  # the ASCII fallback: the Hebrew letters dropped
    assert "filename*=UTF-8''" + urlquote("שרטוט-7_rev_ב_BOM.csv", safe="") in cd


def test_api_quote_request_approval_and_duplicate(client):
    c, h = client
    did = c.post("/api/engbom/sample", headers=h["op"], json={"which": "ro"}).json()["id"]
    body = {"rate": 260, "overhead_pct": 10, "margin_pct": 12}
    assert c.post(f"/api/engbom/{did}/request", headers=h["view"], json=body).status_code == 403
    assert c.post(f"/api/engbom/{did}/request", headers=h["op"], json={**body, "margin_pct": 90}).status_code == 400
    r = c.post(f"/api/engbom/{did}/request", headers=h["op"], json=body)
    assert r.status_code == 200
    j = r.json()
    assert j["id"].startswith("ap-") and j["status"] == "PENDING" and j["risk"] == "גבוה"
    ev = " | ".join(j["evidence"])
    assert "שורות בלי מחיר (3)" in ev and "V-305" in ev and "PT-301" in ev and "T-1" in ev and "סינתטי" in ev
    q = c.get(f"/api/engbom/{did}/quote?rate=260&overhead_pct=10&margin_pct=12", headers=h["op"]).json()
    assert j["totals"] == q["totals"]  # recomputed on the server, the same arithmetic
    dup = c.post(f"/api/engbom/{did}/request", headers=h["op"], json=body).json()
    assert dup["duplicate"] is True and dup["id"] == j["id"] and dup["same_inputs"] is True and dup["not_saved"] is None
    # a second send with other numbers: nothing new is created, the numbers that wait are shown, the new ones are not saved
    other = {"rate": 300, "overhead_pct": 20, "margin_pct": 25}
    d2 = c.post(f"/api/engbom/{did}/request", headers=h["op"], json=other).json()
    assert d2["duplicate"] is True and d2["id"] == j["id"] and d2["same_inputs"] is False
    assert d2["totals"] == j["totals"] and d2["inputs"] == j["inputs"]
    q2 = c.get(f"/api/engbom/{did}/quote?rate=300&overhead_pct=20&margin_pct=25", headers=h["op"]).json()
    assert d2["not_saved"] == {"inputs": q2["inputs"], "totals": q2["totals"]} and "לא נשמרו" in d2["note"]
    rows = [x for x in approvals.queue()["pending"] if x["kind"] == "quote"]
    assert len(rows) == 1 and rows[0]["proposed_by"] == "דנה לוי" and rows[0]["evidence"] == j["evidence"]
    with pytest.raises(PermissionError):
        approvals.decide(j["id"], "approve", "דנה לוי")  # whoever proposed cannot decide
    assert approvals.decide(j["id"], "approve", "יוסי כהן")["status"] == "APPROVED"


def test_api_remove_moves_to_the_removed_folder_and_audit(client):
    c, h = client
    did = c.post("/api/engbom/sample", headers=h["op"], json={"which": "ro"}).json()["id"]
    assert c.delete(f"/api/engbom/{did}", headers=h["op"]).status_code == 403
    d = c.delete(f"/api/engbom/{did}", headers=h["eng"]).json()
    assert d["moved_to"].startswith("engbom/_removed/") and (config.DATA_DIR / d["moved_to"] / "source.dxf").exists()
    assert c.get(f"/api/engbom/{did}", headers=h["eng"]).status_code == 404
    assert did not in {x["id"] for x in engbom.list_drawings()} and "_removed" not in {x["id"] for x in engbom.list_drawings()}
    tools = {x["tool"] for x in governance.tail(120)}
    assert {"engbom_upload", "engbom_upload_refused", "engbom_sample", "engbom_quote_request", "engbom_remove"} <= tools
    assert governance.verify_chain()["ok"]


def test_reset_hook_moves_loaded_drawings(tmp_path, client):
    c, h = client
    c.post("/api/engbom/sample", headers=h["op"], json={"which": "dosing"})
    engbom.reset(tmp_path)
    assert (tmp_path / "engbom").exists() and engbom.list_drawings() == []


# ---------------------------------------------------------------- through the whole app: demo reset and approvals
@pytest.fixture(scope="module")
def app_client(tmp_data):
    from datetime import datetime

    from fastapi.testclient import TestClient

    from plant_copilot import web
    from plant_copilot.simulator import build_history

    end = datetime(2026, 11, 30, 12)
    saved = config.DB_PATH
    config.DB_PATH = tmp_data / "historian.db"
    build_history(path=config.DB_PATH, offline=True, end=end, seed=7).con.close()
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("PLANT_TICKER", "0")
            mp.setenv("PLANT_OPCUA", "0")
            mp.setenv("PLANT_DEMO_CONTROLS", "1")
            mp.setattr(web, "build_history", lambda offline=False: build_history(path=tmp_data / "web_engbom.db", offline=True, end=end))
            with TestClient(web.app) as c:
                hdr = {}
                for u, pin in (("yossi", "3333"), ("eiliya", "2222"), ("dana", "1111")):
                    r = c.post("/api/login", json={"user": u, "pin": pin})
                    assert r.status_code == 200, r.text
                    hdr[u] = {"Authorization": "Bearer " + r.json()["token"]}
                yield c, hdr
            web.STATE["sim"].con.close()
    finally:
        config.DB_PATH = saved


def test_app_same_person_rule_through_the_decide_route(app_client):
    c, h = app_client
    did = c.post("/api/engbom/sample", headers=h["yossi"], json={"which": "dosing"}).json()["id"]
    j = c.post(f"/api/engbom/{did}/request", headers=h["yossi"], json={"rate": 240, "overhead_pct": 12, "margin_pct": 15}).json()
    assert j["status"] == "PENDING"
    assert c.post(f"/api/approvals/{j['id']}/decide", headers=h["dana"], json={"verdict": "approve"}).status_code == 403  # an operator
    r = c.post(f"/api/approvals/{j['id']}/decide", headers=h["yossi"], json={"verdict": "approve"})
    assert r.status_code == 409  # the engineer who sent it cannot approve it
    r = c.post(f"/api/approvals/{j['id']}/decide", headers=h["eiliya"], json={"verdict": "approve", "note": "נבדק"})
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"


def test_app_demo_reset_moves_the_drawings_aside(app_client):
    c, h = app_client
    c.post("/api/engbom/sample", headers=h["dana"], json={"which": "ro"})
    assert engbom.list_drawings()
    assert c.post("/api/demo/reset", headers=h["dana"]).status_code == 403  # an operator cannot reset
    r = c.post("/api/demo/reset", headers=h["yossi"])
    assert r.status_code == 200, r.text
    kept = Path(r.json()["kept_in"])
    assert engbom.list_drawings() == [] and c.get("/api/engbom", headers=h["dana"]).json()["drawings"] == []
    moved = [p for p in (kept / "engbom").iterdir() if engbom.ID_RE.match(p.name)]
    assert moved and all((p / "source.dxf").exists() for p in moved)  # moved, not deleted
