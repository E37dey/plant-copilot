"""Screenshots of every screen for the design review (dashboard is at :8600)."""
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent
B = "http://127.0.0.1:8600"

with sync_playwright() as p:
    b = p.chromium.launch()
    for name, vw in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 390, "height": 844})):
        pg = b.new_page(viewport=vw, device_scale_factor=1)
        pg.goto(B)
        pg.wait_for_selector("#anomList li", timeout=30000)
        pg.wait_for_timeout(3500)
        pg.screenshot(path=str(OUT / f"{name}_full.png"), full_page=True)
        pg.screenshot(path=str(OUT / f"{name}_top.png"))
        if name == "desktop":
            pg.evaluate("document.getElementById('twin').scrollIntoView({block:'center'})")
            pg.evaluate("() => window.Twin && Twin.select('pumpA')")
            pg.wait_for_timeout(2500)
            pg.screenshot(path=str(OUT / "desktop_twin_panel.png"))
            pg.select_option("#loginUser", "dana"); pg.fill("#loginPin", "1111")
            pg.evaluate("window.scrollTo(0,0)")
            pg.click("#loginForm button[type=submit]"); pg.wait_for_timeout(1500)
            pg.evaluate("document.getElementById('woList').scrollIntoView({block:'center'})")
            pg.wait_for_timeout(1200)
            pg.screenshot(path=str(OUT / "desktop_workorders_audit.png"))
        pg.goto(B + "/static/implementation.html")
        pg.wait_for_timeout(2500)
        pg.screenshot(path=str(OUT / f"{name}_implementation_full.png"), full_page=True)
        pg.close()
    b.close()
print("ok", sorted(x.name for x in OUT.glob("*.png")))
