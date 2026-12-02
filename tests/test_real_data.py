"""The real public data: the official tariff and the national desalination facts.

The expected tariff averages are worked out here by hand from the published table, so a typo in the
JSON or a change in the arithmetic shows up.
"""

import json

from plant_copilot import config, sector, tariff


def test_tariff_flat_average_is_the_arithmetic_over_the_published_table():
    t = json.loads((config.ROOT / "data" / "real" / "il_tou_tariff.json").read_text(encoding="utf-8"))
    r = t["energy_component_agorot_per_kwh"]["extra_high_voltage_מתח_עליון"]
    assert (r["winter"]["off_peak"], r["winter"]["peak"], r["summer"]["peak"]) == (26.72, 82.13, 128.97)  # table 5.2-1, p.55
    winter = 90 * (19 * 26.72 + 5 * 82.13)
    transition = 153 * 5 / 7 * (19 * 26.03 + 5 * 29.13) + 153 * 2 / 7 * 24 * 26.03
    summer = 122 * 5 / 7 * (18 * 29.81 + 6 * 128.97) + 122 * 2 / 7 * 24 * 29.81
    expected = (winter + transition + summer) / (365 * 24) / 100
    a = tariff.averages("ehv")
    assert abs(a["flat_ils_kwh"] - expected) < 1e-4
    assert a["off_peak_only_ils_kwh"] < a["flat_ils_kwh"] < 0.45
    assert tariff.averages("hv")["flat_ils_kwh"] > a["flat_ils_kwh"]
    assert tariff.averages("nope") is None


def test_tariff_summary_says_what_is_left_out():
    s = tariff.summary()
    assert s["available"] and s["url"].startswith("https://www.gov.il/")
    assert any("קיבולת" in x for x in s["not_included"]) and any("מע\"מ" in x for x in s["not_included"])


def test_sector_facts_all_carry_an_official_source_and_no_plant_name():
    f = sector.facts()
    assert f["available"] and len(f["facts"]) >= 3
    for x in f["facts"]:
        assert x["url"].startswith("https://") and ("gov.il" in x["url"]) and x["source"]
        for name in ("אשקלון", "פלמחים", "חדרה", "שורק", "אשדוד"):  # real plants are never named next to simulated data
            assert name not in x["label"] + x["detail"]
    assert f["facts"][0]["value"] == "14"
