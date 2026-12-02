"""Screenshot every view of the hub at 1920x1080 (or --4k) into artifacts/screenshots/.

  python docs/screens.py [view ...] [--4k]     (the dashboard must be running on :8600)
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "artifacts" / "screenshots"
VIEWS = [("exec", "01_executive_dashboard"), ("twin", "02_digital_twin"), ("agents", "03_ai_agents"),
         ("eng", "04_engineering_copilot"), ("proc", "05_procurement"), ("maint", "06_maintenance"),
         ("ops", "07_operations_energy"), ("roi", "08_business_value"), ("legal", "09_legal"),
         ("portfolio", "10_innovation"), ("approvals", "11_approvals"), ("gov", "12_governance"),
         ("kb", "13_knowledge_base"), ("roadmap", "14_roadmap"), ("settings", "15_settings"),
         ("decisions", "16_decision_center"), ("auto", "17_automations"), ("datasec", "18_data_security"),
         ("byod", "19_your_data"), ("sites", "20_sites"), ("chem", "21_chemicals_lab"),
         ("finance", "22_finance_budget"), ("engbom", "23_drawing_to_quote"), ("aitools", "24_ai_tools_pilots"),
         ("optim", "25_forecast_optimisation"), ("adopt", "26_adoption_value")]


def main() -> None:
    want = [a for a in sys.argv[1:] if not a.startswith("--")]
    scale = 2 if "--4k" in sys.argv else 1
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11"])
        pg = b.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=scale, locale="he-IL")
        pg.goto("http://127.0.0.1:8600/")
        pg.wait_for_selector("#gate:not([hidden])", timeout=60000)
        pg.select_option("#gateUser", "yossi"); pg.fill("#gatePin", "3333"); pg.click("#gateForm button[type=submit]")
        pg.wait_for_selector("#execKpis .kpi", timeout=60000)
        for view, name in VIEWS:
            if want and view not in want:
                continue
            pg.evaluate(f"location.hash = '#/{view}'")
            pg.wait_for_timeout(7000 if view in ("twin", "eng", "maint", "exec") else 4000)
            if view == "byod":  # the results of the clean sample, which is what a reader needs to see
                pg.click("#bySample"); pg.wait_for_selector("#byStep2:not([hidden]) #byMap table", timeout=60000)
                pg.click("#byRun"); pg.wait_for_selector("#byStep3:not([hidden]) #byKpis .kpi", timeout=120000)
                pg.evaluate("document.getElementById('toasts').innerHTML = ''"); pg.wait_for_timeout(2500)
            if view == "engbom":  # the dosing-skid sample: drawing, bill of materials and draft quote
                pg.click('[data-eb-sample="dosing"]'); pg.wait_for_selector("#ebKpis .kpi", timeout=60000)
                pg.evaluate("document.getElementById('toasts').innerHTML = ''"); pg.wait_for_timeout(2500)
            if view == "eng":  # show a real grounded answer with its citation and the cited page
                pg.fill("#dq", "מהן דרישות הבדיקה של משאבה P-101?"); pg.click("#docBtn")
                pg.wait_for_selector("#docAnswer .txt, #docAnswer .nf, #docAnswer .err-box", timeout=90000)
                pg.wait_for_timeout(2500)
            pg.screenshot(path=str(OUT / f"{name}.png"))
            print("saved", name)
        b.close()


if __name__ == "__main__":
    main()
