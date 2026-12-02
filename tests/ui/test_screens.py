"""Data security filter and interview mode."""

from __future__ import annotations

import pytest

from uihelp import data_source_counts, read_modes

pytestmark = pytest.mark.ui

MODES = read_modes()
ROWS = "document.querySelectorAll('#dsTbl tbody tr').length"


@pytest.mark.parametrize("status", ["", "live", "demo", "planned"])
def test_datasec_filter_counts(engineer_tab, status):
    want = data_source_counts().get(status, 0)
    hp, pg = engineer_tab, engineer_tab.page
    hp.clear()
    hp.go("datasec")
    pg.wait_for_selector("#dsTbl table")
    pg.click(f'#dsSeg [data-ds="{status}"]')
    assert pg.evaluate(ROWS) == want
    assert pg.locator(f'#dsSeg [data-ds="{status}"]').get_attribute("class").split().count("on") == 1
    assert pg.locator("#dsSeg .on").count() == 1
    pg.click('#dsSeg [data-ds=""]')  # leave the filter as found
    assert not hp.errors, hp.errors


def test_interview_mode(engineer_tab):
    """Regression for a crash in ivDraw when another button reused data-mode: switching modes, moving
    forward and back, and visiting every view with the bar open must not throw."""
    assert {"m90", "m3", "m5"} <= set(MODES), MODES
    hp, pg = engineer_tab, engineer_tab.page
    hp.clear()
    hp.go("exec")
    pg.click("#ivBtn")
    try:
        pg.wait_for_selector("#ivBar:not([hidden])")
        buttons = pg.evaluate("[...document.querySelectorAll('#ivBar [data-mode]')].map(b => b.dataset.mode)")
        assert {"m90", "m3", "m5"} <= set(buttons), buttons
        for mode in ["m90", "m3", "m5"] + [b for b in buttons if b not in ("m90", "m3", "m5")]:
            views = MODES.get(mode)
            assert views, f"interview mode {mode} has a button but no MODES entry in hub.js"
            pg.click(f'#ivBar [data-mode="{mode}"]')
            pg.wait_for_function("v => location.hash === '#/' + v", arg=views[0])
            assert pg.locator(f'#ivBar [data-mode="{mode}"]').get_attribute("class").split().count("on") == 1
            assert pg.locator("#ivBar [data-mode].on").count() == 1
            assert pg.locator("#ivSteps li").count() == len(views)
            # the marker moves in the hashchange handler, a moment after the hash itself: wait for it, do not race it
            on_step = "i => { const li = document.querySelector('#ivSteps li.on'); return li && li.dataset.i === String(i); }"
            pg.wait_for_function(on_step, arg=0, timeout=10000)
            for i in range(1, len(views)):  # next, through the whole list
                pg.click("#ivNext")
                pg.wait_for_function("v => location.hash === '#/' + v", arg=views[i])
                pg.wait_for_function(on_step, arg=i, timeout=10000)
                assert pg.inner_text("#ivHint").strip(), f"no presenter hint on #{views[i]}"
            pg.click("#ivNext")  # stays on the last step
            assert hp.hash() == f"#/{views[-1]}"
            for i in range(len(views) - 2, -1, -1):  # previous, back to the start
                pg.click("#ivPrev")
                pg.wait_for_function("v => location.hash === '#/' + v", arg=views[i])
        # keyboard: in RTL the left arrow moves forward
        pg.click('#ivBar [data-mode="m3"]')
        pg.wait_for_function("v => location.hash === '#/' + v", arg=MODES["m3"][0])
        pg.keyboard.press("ArrowLeft")
        pg.wait_for_function("v => location.hash === '#/' + v", arg=MODES["m3"][1])
        pg.keyboard.press("ArrowRight")
        pg.wait_for_function("v => location.hash === '#/' + v", arg=MODES["m3"][0])
        # any other element that carries data-mode must not break the bar (the crash fixed on 1.12)
        others = pg.evaluate("[...document.querySelectorAll('[data-mode]')].filter(b => !b.closest('#ivBar')).length")
        if others:
            pg.evaluate("[...document.querySelectorAll('[data-mode]')].filter(b => !b.closest('#ivBar')).forEach(b => b.click())")
        pg.click("#ivNotes")
        assert pg.is_visible("#ivNote")
        pg.click("#ivNotes")
        hp.settle()
        assert not hp.errors, f"JS errors in interview mode: {hp.errors}"
        assert not hp.failed_api, hp.failed_api
    finally:
        if pg.is_visible("#ivExit"):
            pg.click("#ivExit")
    assert pg.is_hidden("#ivBar")
