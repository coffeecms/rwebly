"""Real-browser launch, flags, stealth (no script injection) and connect tests."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import psutil
import pytest

import rwebly
from rwebly import find_browser
from rwebly.errors import BrowserLaunchError, BrowserNotFoundError, ConnectionClosedError, PageClosedError, RWeblyError


def test_shared_browser_info(browser, browser_executable) -> None:
    assert browser.connected is True and browser.closed is False
    assert browser.version is not None
    assert any(name in browser.version.browser for name in ("Chrome", "Chromium", "Edg"))
    assert browser.browser_version == browser.version.browser
    assert browser.version.protocol_version
    assert browser.version.user_agent == browser.user_agent
    assert browser.pid is not None and isinstance(browser.pid, int)
    assert browser.ws_endpoint.startswith("ws://127.0.0.1:")
    assert browser.user_data_dir is not None and browser.user_data_dir.is_dir()
    assert browser.executable_path is not None
    assert Path(browser.executable_path).resolve() == Path(browser_executable).resolve()
    assert browser.headless is True
    assert browser.pages == []
    assert "Browser" in repr(browser)


def test_launch_command_line_has_no_automation_flag(browser) -> None:
    command = psutil.Process(browser.pid).cmdline()
    assert "--remote-debugging-port=0" in command
    assert any(arg.startswith("--user-data-dir=") for arg in command)
    assert "--remote-allow-origins=*" in command
    assert "--headless=new" in command
    assert "--disable-blink-features=AutomationControlled" in command
    assert "--enable-automation" not in command
    assert "--remote-debugging-pipe" not in command
    assert "about:blank" in command


def test_navigator_webdriver_is_false_without_script_injection(runner, browser, web_server) -> None:
    page = runner.run(browser.new_page())
    try:
        runner.run(page.goto(web_server.url("/index.html")))
        assert runner.run(page.evaluate("navigator.webdriver")) is False
        # The property is a real browser boolean, not patched to a string/undefined.
        assert runner.run(page.evaluate("typeof navigator.webdriver")) == "boolean"
    finally:
        runner.run(page.close())


def test_page_creation_and_navigation_do_not_inject_scripts_or_evaluate(runner, browser, web_server) -> None:
    calls: list[str] = []
    original = browser.connection.send

    async def spy(method, params=None, **kwargs):
        calls.append(method)
        return await original(method, params, **kwargs)

    page = None
    browser.connection.send = spy  # type: ignore[method-assign]
    try:
        page = runner.run(browser.new_page())
        runner.run(page.goto(web_server.url("/index.html")))
    finally:
        del browser.connection.send  # type: ignore[attr-defined]
        if page is not None:
            runner.run(page.close())
    assert "Page.addScriptToEvaluateOnNewDocument" not in calls
    assert "Runtime.evaluate" not in calls
    assert "Runtime.callFunctionOn" not in calls
    # Standard enable calls are expected (no stealth patches hidden inside them).
    assert "Page.enable" in calls
    assert "Runtime.enable" in calls
    assert "Page.navigate" in calls


def test_no_persistent_scripts_registered_in_page(runner, browser, web_server) -> None:
    page = runner.run(browser.new_page())
    try:
        runner.run(page.goto(web_server.url("/index.html")))
        # window.__events is the page's own script; RWebly must not define globals.
        assert runner.run(page.evaluate("typeof window.__rwebly")) == "undefined"
        assert runner.run(page.evaluate("typeof window.__playwright__binding__")) == "undefined"
        assert runner.run(page.evaluate("typeof window.cdc_adoQpoasnfa76pfcZLmcfl_Array")) == "undefined"
        # navigator.webdriver stays false after interactions and reloads.
        runner.run(page.reload())
        assert runner.run(page.evaluate("navigator.webdriver")) is False
    finally:
        runner.run(page.close())


def test_stealth_disabled_removes_blink_flag_but_keeps_no_automation_flag(runner, browser_executable, web_server) -> None:
    browser = runner.run(
        rwebly.launch(browser_executable, headless=True, stealth=False, viewport=(640, 480))
    )
    try:
        command = psutil.Process(browser.pid).cmdline()
        assert not any(arg.startswith("--disable-blink-features=") for arg in command)
        assert "--enable-automation" not in command
        page = runner.run(browser.new_page())
        try:
            runner.run(page.goto(web_server.url("/index.html")))
            webdriver = runner.run(page.evaluate("navigator.webdriver"))
            # Chromium normally reports true when AutomationControlled is active;
            # assert the value is a boolean and document the engine's choice.
            assert isinstance(webdriver, bool)
        finally:
            runner.run(page.close())
    finally:
        runner.run(browser.close())


@pytest.mark.asyncio
async def test_async_context_manager_launch(browser_executable) -> None:
    async with await rwebly.launch(browser_executable, headless=True) as browser:
        assert browser.connected
        page = await browser.new_page()
        await page.set_content("<title>Async Launch</title><h1 id='x'>ok</h1>")
        assert await page.title() == "Async Launch"
        assert await page.evaluate("navigator.webdriver") is False
        profile = browser.user_data_dir
        assert profile is not None and profile.exists()
    assert browser.closed is True
    assert profile.exists() is False


def test_temp_profile_removed_after_close(runner, browser_executable) -> None:
    browser = runner.run(rwebly.launch(browser_executable, headless=True))
    profile = browser.user_data_dir
    assert profile is not None and profile.is_dir()
    pid = browser.pid
    runner.run(browser.close())
    assert browser.closed is True
    assert profile.exists() is False
    assert pid is not None and not psutil.pid_exists(pid)


def test_persistent_user_data_dir_is_kept_and_cookies_survive(runner, browser_executable, web_server, tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    browser = runner.run(rwebly.launch(browser_executable, headless=True, user_data_dir=profile))
    try:
        assert browser.user_data_dir == profile.resolve()
        page = runner.run(browser.new_page())
        runner.run(page.goto(web_server.url("/index.html")))
        # Use a persistent cookie (future expiry) so Chromium writes it to the profile.
        runner.run(
            page.set_cookie(
                "persist",
                "yes",
                url=web_server.url("/"),
                expires=time.time() + 3600,
            )
        )
        assert "persist=yes" in runner.run(page.evaluate("document.cookie"))
        runner.run(page.close())
    finally:
        runner.run(browser.close())
    assert profile.is_dir()
    browser2 = runner.run(rwebly.launch(browser_executable, headless=True, user_data_dir=profile))
    try:
        page2 = runner.run(browser2.new_page())
        runner.run(page2.goto(web_server.url("/index.html")))
        assert "persist=yes" in runner.run(page2.evaluate("document.cookie"))
        runner.run(page2.close())
    finally:
        runner.run(browser2.close())
    assert profile.is_dir()


def test_stale_devtools_active_port_is_ignored(runner, browser_executable, tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "DevToolsActivePort").write_text("1\n/devtools/browser/stale\n", encoding="utf-8")
    browser = runner.run(
        rwebly.launch(browser_executable, headless=True, user_data_dir=profile, startup_timeout=20)
    )
    try:
        assert browser.ws_endpoint != "ws://127.0.0.1:1/devtools/browser/stale"
        page = runner.run(browser.new_page())
        assert runner.run(page.evaluate("1+1")) == 2
        runner.run(page.close())
    finally:
        runner.run(browser.close())


def test_launch_with_custom_args_and_window(runner, browser_executable, web_server) -> None:
    browser = runner.run(
        rwebly.launch(
            browser_executable,
            headless=True,
            args=["--lang=vi-VN", "--enable-automation", "--user-data-dir=C:/evil", "--disable-extensions"],
            window_size=(1000, 700),
            viewport=(900, 500),
            command_timeout=20,
            startup_timeout=20,
        )
    )
    try:
        command = psutil.Process(browser.pid).cmdline()
        assert "--lang=vi-VN" in command
        assert "--disable-extensions" in command
        assert "--enable-automation" not in command
        assert "--user-data-dir=C:/evil" not in command
        assert "--window-size=1000,700" in command
        page = runner.run(browser.new_page())
        try:
            runner.run(page.goto(web_server.url("/index.html")))
            assert isinstance(runner.run(page.evaluate("navigator.language")), str)
            assert runner.run(page.evaluate("window.innerWidth")) == 900
            assert runner.run(page.evaluate("window.innerHeight")) == 500
            assert runner.run(page.evaluate("navigator.webdriver")) is False
        finally:
            runner.run(page.close())
    finally:
        runner.run(browser.close())


def test_new_page_with_initial_url(runner, browser, web_server) -> None:
    page = runner.run(browser.new_page(web_server.url("/page2.html")))
    try:
        assert page.url.endswith("/page2.html")
        assert runner.run(page.title()) == "RWebly Page Two"
    finally:
        runner.run(page.close())


def test_browser_page_tracking_and_closed_page_errors(runner, browser, web_server) -> None:
    page = runner.run(browser.new_page())
    try:
        assert page in browser.pages
        runner.run(page.close())
        assert page not in browser.pages
        assert page.closed is True
        with pytest.raises(PageClosedError):
            runner.run(page.title())
        with pytest.raises(PageClosedError):
            runner.run(page.goto(web_server.url("/index.html")))
        runner.run(page.close())  # idempotent
    finally:
        if not page.closed:
            runner.run(page.close())


def test_fresh_browser_close_is_idempotent_and_blocks_further_use(runner, browser_executable) -> None:
    browser = runner.run(rwebly.launch(browser_executable, headless=True))
    pid = browser.pid
    runner.run(browser.close())
    runner.run(browser.close())
    assert browser.closed is True and browser.connected is False
    with pytest.raises(RWeblyError):
        runner.run(browser.new_page())
    with pytest.raises(RWeblyError):
        runner.run(browser.new_context())
    assert pid is not None and not psutil.pid_exists(pid)


def test_launch_validation_errors(runner, browser_executable, tmp_path: Path) -> None:
    with pytest.raises(BrowserNotFoundError):
        runner.run(rwebly.launch(tmp_path / "missing-browser"))
    with pytest.raises(ValueError):
        runner.run(rwebly.launch(browser_executable, channel="firefox"))
    with pytest.raises(TypeError):
        runner.run(rwebly.launch(browser_executable, headless="yes"))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        runner.run(rwebly.launch(browser_executable, stealth=1))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        runner.run(rwebly.launch(browser_executable, viewport=(0, 100)))
    with pytest.raises(ValueError):
        runner.run(rwebly.launch(browser_executable, startup_timeout=0))
    with pytest.raises(TypeError):
        runner.run(rwebly.launch(browser_executable, args="--lang=vi"))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        runner.run(rwebly.launch(browser_executable, proxy=""))


def test_launch_non_executable_fails(runner, tmp_path: Path) -> None:
    fake = tmp_path / "fake-chrome.exe"
    fake.write_text("not an executable", encoding="utf-8")
    with pytest.raises(BrowserLaunchError):
        runner.run(rwebly.launch(fake, headless=True, startup_timeout=5))


def test_launch_each_available_channel(runner, web_server) -> None:
    launched = 0
    for channel in ("chromium", "chrome", "msedge", "brave"):
        candidate = find_browser(channel)
        if candidate is None:
            continue
        browser = runner.run(rwebly.launch(channel=channel, headless=True, startup_timeout=30))
        try:
            assert browser.connected
            command = psutil.Process(browser.pid).cmdline()
            assert "--enable-automation" not in command
            page = runner.run(browser.new_page())
            runner.run(page.goto(web_server.url("/index.html")))
            assert runner.run(page.evaluate("navigator.webdriver")) is False
            runner.run(page.close())
            launched += 1
        finally:
            runner.run(browser.close())
    assert launched >= 1


def test_connect_ws_endpoint_disconnects_without_closing_browser(runner, browser, web_server) -> None:
    async def scenario():
        other = await rwebly.connect(ws_endpoint=browser.ws_endpoint, auto_attach=False)
        page = await other.new_page()
        await page.goto(web_server.url("/page2.html"))
        assert await page.title() == "RWebly Page Two"
        await page.close()
        await other.close()
        assert other.closed is True
        assert browser.closed is False and browser.connected is True
        page2 = await browser.new_page()
        await page2.goto(web_server.url("/index.html"))
        title = await page2.title()
        await page2.close()
        return title

    assert runner.run(scenario()) == "RWebly Test Home"


def test_connect_via_http_port_auto_attaches_existing_pages(runner, browser, web_server) -> None:
    page = runner.run(browser.new_page(web_server.url("/page2.html")))

    async def scenario():
        port = int(browser.ws_endpoint.split(":")[2].split("/")[0])
        other = await rwebly.connect(port=port, auto_attach=True)
        try:
            attached = other.pages
            assert any(item.target_id == page.target_id for item in attached)
            found = next(item for item in attached if item.target_id == page.target_id)
            assert await found.title() == "RWebly Page Two"
            # New pages created through the second connection work too.
            extra = await other.new_page()
            await extra.goto(web_server.url("/index.html"))
            assert await extra.title() == "RWebly Test Home"
            await extra.close()
        finally:
            await other.close()
        # Disconnecting the external connection leaves the original browser intact.
        assert browser.closed is False
        return await page.title()

    try:
        assert runner.run(scenario()) == "RWebly Page Two"
        assert browser.closed is False
    finally:
        runner.run(page.close())


def test_connect_errors(runner) -> None:
    with pytest.raises(ConnectionClosedError):
        runner.run(rwebly.connect(port=1, timeout=1.0))
    with pytest.raises(ConnectionClosedError):
        runner.run(rwebly.connect(ws_endpoint="ws://127.0.0.1:1/devtools/browser/nope", timeout=0.5))
    with pytest.raises(ValueError):
        runner.run(rwebly.connect(port=0))
    with pytest.raises(ValueError):
        runner.run(rwebly.connect(port=70000))


def test_stealth_does_not_depend_on_playwright_marker(runner, browser_executable) -> None:
    """Stealth is a Chromium flag, not a stack of JavaScript patches."""
    args = rwebly.build_launch_args("/tmp/profile", stealth=True)
    assert "--disable-blink-features=AutomationControlled" in args
    assert not any("AutomationControlled" in arg and "disable-blink-features" not in arg for arg in args)
    assert not any("enable-automation" in arg for arg in args)
