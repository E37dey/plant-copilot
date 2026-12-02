"""Fixtures for the browser suite.

One throwaway server per session (own port, own temp data dir, no API key), one headless
Chromium per session, and a fresh browser context per signed-in tab. The whole suite is
skipped, not failed, when Playwright or its Chromium build is missing.
"""

from __future__ import annotations

import pytest

from uihelp import VIEWPORT, HubPage, Server


@pytest.fixture(scope="session")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("Playwright is not installed (pip install -e .[ui])")
    pw = sync_playwright().start()
    try:
        b = pw.chromium.launch(headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    except Exception as e:  # browser binary missing
        pw.stop()
        pytest.skip(f"Chromium for Playwright is not installed (python -m playwright install chromium): {str(e)[:200]}")
    yield b
    b.close()
    pw.stop()


@pytest.fixture(scope="session")
def server(browser, tmp_path_factory):
    """Its own server against a fresh temp data dir: the demo state in data/ and the server on :8600 are never touched.
    The historian is generated at startup (90 simulated days, seasonal sea curve, about a second)."""
    s = Server(tmp_path_factory.mktemp("plant_ui_data"))
    s.start()
    yield s
    s.stop()


@pytest.fixture(scope="session")
def api(server):
    return server.api


@pytest.fixture
def open_as(browser, server):
    """open_as("engineer") -> a signed-in HubPage in a fresh context; closed after the test."""
    pages: list[HubPage] = []

    def _open(role: str) -> HubPage:
        ctx = browser.new_context(viewport=VIEWPORT, locale="he-IL")
        hp = HubPage(ctx, server.base)
        pages.append(hp)
        return hp.login(role)

    yield _open
    for hp in pages:
        hp.close()


@pytest.fixture(scope="session")
def engineer_tab(browser, server):
    """One engineer tab shared by the read-only tests, like a person moving between screens
    (a sign-in costs several seconds: the first screen asks the server for a lot)."""
    ctx = browser.new_context(viewport=VIEWPORT, locale="he-IL")
    hp = HubPage(ctx, server.base).login("engineer")
    yield hp
    hp.close()


@pytest.fixture
def clean_demo(api):
    """Work orders, approvals and decisions back to empty (demo reset, as an operator)."""
    api.reset_demo()
    yield
