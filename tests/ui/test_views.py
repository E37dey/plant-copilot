"""Every view in hub.js loads for an engineer: no uncaught JS error, no failed /api/ call, some content."""

from __future__ import annotations

import pytest

from uihelp import read_views

pytestmark = pytest.mark.ui

VIEWS = read_views()


def test_view_list_is_read_from_hub_js():
    assert len(VIEWS) >= 15, "could not read the VIEWS list from web/hub.js"
    assert "exec" in VIEWS and len(set(VIEWS)) == len(VIEWS)


def test_nav_matches_view_list(engineer_tab):
    nav = engineer_tab.page.evaluate("[...document.querySelectorAll('#nav a[data-v]')].map(a => a.dataset.v)")
    assert nav == VIEWS
    sections = set(engineer_tab.page.evaluate("[...document.querySelectorAll('section.view')].map(s => s.dataset.view)"))
    assert not set(VIEWS) - sections, f"views in hub.js without a <section> in index.html: {set(VIEWS) - sections}"


@pytest.mark.parametrize("view", VIEWS)
def test_view_loads(engineer_tab, view):
    hp = engineer_tab
    hp.clear()
    hp.go(view)
    pg = hp.page
    assert hp.hash() == f"#/{view}"
    title = pg.inner_text("#viewTitle").strip()
    assert title, "view title is empty"
    text = pg.inner_text(f'section.view[data-view="{view}"]').strip()
    assert len(text) > 20, f"view #{view} rendered almost nothing: {text!r}"
    assert not hp.errors, f"JS errors on #{view}: {hp.errors}"
    assert not hp.failed_api, f"failed API calls on #{view}: {hp.failed_api}"
