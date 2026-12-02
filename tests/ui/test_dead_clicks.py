"""Dead-click scan: every visible button, link, select or pointer element inside a view must do something
when clicked: change the view's DOM, navigate, open a dialog or modal, show a toast, scroll, or send a request.

Controls that call a model or change shared state are not clicked (they have their own tests, or none on
purpose). Links to the other static pages are not clicked either: they are fetched and must answer 200.
"""

from __future__ import annotations

import re
import warnings

import pytest

from uihelp import read_views

pytestmark = pytest.mark.ui

VIEWS = read_views()

NOT_CLICKED = ",".join([
    # navigation and sign-in, outside the views
    "[data-v]", "#gateForm", ".side-foot",
    # calls a language model
    "#askForm", "#chips", "#docForm", "#docChips", "[data-run-agent]", "[data-run]", "#advBtn",
    # changes shared demo state (covered by the decision and approval tests) or is destructive
    "#killBtn", "#unkillBtn", "#setReset", "#ivReset", "#logoutBtn", "#pauseBtn",
    "[data-ok]", "[data-no]", "[data-wo]", "#pumpWo", "#procReq", "[data-propose]", "[data-dca]", "#dcDo",
    "[data-stage]", "#pfForm", "#docUp", ".up-btn", "[data-choose]", "[data-pick]",
    # plug-in screens: buttons that create a request in the approvals center
    "[data-ch-prop]", "#stPropose", "#fnSend", "#ebSend", "[data-at-pilot]", "[data-op-prop]",
    # plug-in screens: calls a language model (a paid run), or uploads a scanned drawing
    "#ebVisRun", "#ebScanFile", "#ebScanDrop",
    # plug-in screens: moves a stored drawing to backups
    "[data-eb-del]",
    # opens the browser print dialog
    "#procPrint",
])

# Links to other pages of the app: checked with a GET instead of a click (a click would leave the hub).
PAGE_LINKS = {"/static/architecture.html", "/static/governance.html", "/static/implementation.html"}

# Real dead clicks found by this scan and not fixed yet (web/ is owned elsewhere). Listed so the suite stays
# green and each one is reported as a warning; delete an entry once it is fixed. (view, regex on signature): why
KNOWN_DEAD: dict = {}  # both entries found on 2.12.2026 were fixed in web/hub.js

COLLECT = """([view, skip]) => {
  document.querySelectorAll('[data-uit]').forEach(x => { x.removeAttribute('data-uit'); x.removeAttribute('data-uit-sig'); });
  const root = document.querySelector(`section.view[data-view="${view}"]`);
  if (!root) return [];
  const out = [], seen = {};
  root.querySelectorAll('*').forEach(el => {
    if (el.closest(skip)) return;
    const st = getComputedStyle(el), r = el.getBoundingClientRect();
    if (!r.width || !r.height || st.visibility === 'hidden' || st.pointerEvents === 'none') return;
    const tag = el.tagName.toLowerCase();
    if (['input', 'textarea', 'option', 'label', 'canvas'].includes(tag)) return;
    const parentPtr = el.parentElement && getComputedStyle(el.parentElement).cursor === 'pointer';
    const clickable = tag === 'button' || (tag === 'a' && el.hasAttribute('href')) || tag === 'select' || tag === 'summary'
      || el.getAttribute('role') === 'button' || (st.cursor === 'pointer' && !parentPtr);
    if (!clickable || el.disabled) return;
    const attrs = [...el.attributes].filter(a => a.name === 'id' || a.name === 'href' || (a.name.startsWith('data-') && !a.name.startsWith('data-uit')))
      .map(a => a.name + '=' + a.value).join('&');
    const text = (el.innerText || el.getAttribute('aria-label') || el.title || '').trim().replace(/\\s+/g, ' ').slice(0, 60);
    const sig = tag + '|' + attrs + '|' + text;
    seen[sig] = (seen[sig] || 0) + 1;
    el.setAttribute('data-uit', String(out.length)); el.setAttribute('data-uit-sig', sig);
    out.push({i: out.length, sig, nth: seen[sig], tag, text, href: el.getAttribute('href') || ''});
  });
  return out;
}"""

SNAP = """(view) => {
  const h = s => { let x = 0; for (let k = 0; k < s.length; k++) x = (x * 31 + s.charCodeAt(k)) | 0; return x; };
  const v = document.querySelector(`section.view[data-view="${view}"]`);
  const m = document.getElementById('mdl');
  let cls = '';
  if (v) v.querySelectorAll('*').forEach(e => { cls += (e.getAttribute('class') || '') + (e.getAttribute('style') || '') + (e.hidden ? 'H' : '') + ';'; });
  return [location.hash, h(v ? v.innerText : ''), h(cls), m && !m.hidden ? 'M' + h(m.innerText) : '',
    window.__toastAdds || 0, document.querySelector('.tour-tip') ? 1 : 0, document.querySelectorAll('[open]').length,
    Math.round(scrollY), v ? Math.round(v.scrollTop) : 0,
    document.documentElement.getAttribute('data-theme'), document.body.className, document.body.dataset.role].join('|');
}"""

WATCH_TOASTS = """() => { if (window.__toastWatch) return; const t = document.getElementById('toasts'); if (!t) return;
  window.__toastAdds = 0; window.__toastWatch = new MutationObserver(ms => ms.forEach(m => window.__toastAdds += m.addedNodes.length));
  window.__toastWatch.observe(t, {childList: true}); }"""


@pytest.fixture(scope="module")
def background(engineer_tab):
    """Endpoints the app polls on a timer: a request to one of them does not prove a click did anything."""
    hp = engineer_tab
    n0 = len(hp.requests)
    hp.page.wait_for_timeout(5500)
    return {p for p in hp.requests[n0:]} | {"/api/status", "/api/agents", "/api/workorders", "/api/ops", "/api/info"}


def _back_to(hp, view):
    if hp.hash() != f"#/{view}":
        hp.go(view, quiet_ms=250)
    hp.page.keyboard.press("Escape")
    hp.page.evaluate("() => { scrollTo(0, 0); const m = document.getElementById('mdl'); if (m && !m.hidden) m.hidden = true;"
                     " if (document.querySelector('.tour-tip') && window.Tour) Tour.end(); }")


def _snap_changed(hp, view, before, n0, fx0, background):
    if hp.side_effects != fx0 or [p for p in hp.requests[n0:] if p not in background]:
        return True
    return hp.page.evaluate(SNAP, view) != before


def _known(view, it):
    return next((why for (v, rx), why in KNOWN_DEAD.items() if v == view and re.search(rx, it["sig"])), None)


SELECTED = """e => ['on', 'now'].some(c => e.classList.contains(c) || (e.parentElement && e.parentElement.tagName === 'LI'
  && e.parentElement.classList.contains(c))) || e.getAttribute('aria-selected') === 'true'
  || e.getAttribute('aria-current') === 'true' || e.getAttribute('aria-current') === 'page'"""


@pytest.mark.parametrize("view", VIEWS)
def test_no_dead_clicks(engineer_tab, background, server, view):
    hp, pg = engineer_tab, engineer_tab.page
    hp.clear()
    hp.go(view)
    pg.evaluate(WATCH_TOASTS)
    items = pg.evaluate(COLLECT, [view, NOT_CLICKED])
    dead, known, broken_links, checked = [], [], [], 0
    for it in items:
        href = it["href"]
        if it["tag"] == "a" and href.startswith("#/"):
            # a route link: navigation is the browser's job; the target must be a real view
            if href[2:].split("?")[0] not in VIEWS:
                broken_links.append((it["text"], href, "no such view"))
            checked += 1
            continue
        if it["tag"] == "a" and href and not href.startswith("#"):
            path = href.split("?")[0]
            if path in PAGE_LINKS or path.startswith("/static/"):
                st = pg.request.get(server.base + href).status
                if st != 200:
                    broken_links.append((it["text"], href, st))
                checked += 1
                continue
        _back_to(hp, view)
        loc = pg.locator('[data-uit="%s"]' % it["i"])
        if not loc.count() or not loc.evaluate("(e, s) => e.getAttribute('data-uit-sig') === s", it["sig"]):
            # an earlier click re-rendered the view: find the same element again
            cur = pg.evaluate(COLLECT, [view, NOT_CLICKED])
            match = [c for c in cur if c["sig"] == it["sig"] and c["nth"] == it["nth"]]
            if not match:
                continue  # replaced by other content after an earlier click: not a dead click
            loc = pg.locator('[data-uit="%s"]' % match[0]["i"])
            fresh = {c["sig"] + "#" + str(c["nth"]): c["i"] for c in cur}
            for later in items:  # renumber the rest to the fresh markers
                later["i"] = fresh.get(later["sig"] + "#" + str(later["nth"]), -1)
        if not loc.is_visible() or not loc.is_enabled() or loc.evaluate(SELECTED):
            continue  # hidden or disabled by an earlier click (another tab or mode), or already selected
        before, n0, fx0 = pg.evaluate(SNAP, view), len(hp.requests), hp.side_effects
        try:
            if it["tag"] == "select":
                opts = loc.evaluate("s => [...s.options].filter(o => !o.disabled).map(o => o.value)")
                other = [o for o in opts if o != loc.evaluate("s => s.value")]
                if not other:
                    continue
                loc.select_option(other[0], timeout=3000)
            else:
                loc.click(timeout=3000)
        except Exception as e:
            dead.append((it["tag"], it["text"], it["sig"][:80], "click failed: " + str(e).splitlines()[0][:100]))
            continue
        checked += 1
        pg.wait_for_timeout(250)
        alive = _snap_changed(hp, view, before, n0, fx0, background)
        if not alive:
            pg.wait_for_timeout(700)  # slow handlers: one more look
            alive = _snap_changed(hp, view, before, n0, fx0, background)
        if alive:
            hp.settle(quiet_ms=200, timeout_ms=8000)  # let a modal or re-render that follows a request land first
        else:
            why = _known(view, it)
            (known if why else dead).append((it["text"], why) if why else (it["tag"], it["text"], it["sig"][:80]))
    _back_to(hp, view)
    for text, why in known:
        warnings.warn(f"known dead click on #{view}: {text!r}: {why}")
    assert not broken_links, f"links on #{view} that go nowhere: {broken_links}"
    assert not dead, f"clicks on #{view} that did nothing ({len(dead)} of {checked}): {dead}"
    assert not hp.errors, f"JS errors while clicking through #{view}: {hp.errors}"
