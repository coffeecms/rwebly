"""Shared fixtures for the RWebly test-suite (fast loop + real browser)."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Coroutine

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
WEB_DIR = TESTS_DIR / "assets" / "web"


class AsyncRunner:
    """Runs coroutines on a dedicated background event loop thread."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="rwebly-test-loop", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro: Coroutine[Any, Any, Any], timeout: float = 90.0) -> Any:
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return future.result(timeout=timeout)

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=10)
        self.loop.close()


def _browser_executable() -> str:
    import rwebly

    for channel in ("chromium", "chrome", "msedge", "brave"):
        try:
            candidate = rwebly.find_browser(channel)
        except Exception:
            candidate = None
        if candidate is not None:
            return candidate.path
    raise pytest.UsageError(
        "RWebly browser tests require Chrome, Chromium, Edge or Brave. "
        "Install one or install Playwright's Chromium (`playwright install chromium`)."
    )


@pytest.fixture(scope="session")
def web_server():
    sys.path.insert(0, str(TESTS_DIR))
    from server import TestServer

    server = TestServer()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture(scope="session")
def base_url(web_server) -> str:
    return web_server.base_url


@pytest.fixture(scope="session")
def runner():
    r = AsyncRunner()
    try:
        yield r
    finally:
        r.close()


@pytest.fixture(scope="session")
def browser_executable() -> str:
    return _browser_executable()


@pytest.fixture(scope="session")
def browser(runner, browser_executable):
    import rwebly

    b = runner.run(
        rwebly.launch(
            browser_executable,
            headless=True,
            viewport=(1280, 720),
            command_timeout=30.0,
        )
    )
    try:
        yield b
    finally:
        try:
            runner.run(b.close(), timeout=30.0)
        except Exception:
            pass


@pytest.fixture
def page(runner, browser):
    p = runner.run(browser.new_page())
    try:
        yield p
    finally:
        try:
            runner.run(p.close(), timeout=20.0)
        except Exception:
            pass


@pytest.fixture
def dom_page(runner, page, web_server):
    runner.run(page.goto(web_server.url("/dom.html")))
    return page


@pytest.fixture
def form_page(runner, page, web_server):
    runner.run(page.goto(web_server.url("/form.html")))
    return page


@pytest.fixture(scope="session")
def test_assets_dir() -> Path:
    return TESTS_DIR / "assets"
