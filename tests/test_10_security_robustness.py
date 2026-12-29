"""Security properties, isolation, resource cleanup and stress robustness."""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path

import pytest

import rwebly
from rwebly import PageClosedError
from rwebly.errors import CDPError, JavaScriptError, NavigationError, StaleElementError


def run(runner, coro):
    return runner.run(coro)


# ---------------------------------------------------------------------------
# Network exposure & launch hardening
# ---------------------------------------------------------------------------


def _ws_port(browser) -> int:
    return int(browser.ws_endpoint.split(":")[2].split("/")[0])


def test_devtools_endpoint_listens_on_loopback_only(browser) -> None:
    psutil = pytest.importorskip("psutil")
    port = _ws_port(browser)
    try:
        connections = psutil.net_connections(kind="tcp")
    except (psutil.AccessDenied, PermissionError):  # pragma: no cover - platform dependent
        pytest.skip("network connections are not readable on this platform")
    listeners = [
        conn
        for conn in connections
        if getattr(conn.laddr, "port", None) == port and conn.status == psutil.CONN_LISTEN
    ]
    assert listeners, "browser DevTools port should be listening"
    for listener in listeners:
        host = listener.laddr.ip
        assert host in ("127.0.0.1", "::1"), f"DevTools must be bound to loopback, found {host}"


def test_external_port_cannot_hijack_debugging_endpoint(runner, browser_executable, web_server) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        hijack_port = probe.getsockname()[1]
    browser = runner.run(
        rwebly.launch(
            browser_executable,
            headless=True,
            args=[f"--remote-debugging-port={hijack_port}", "--remote-debugging-address=0.0.0.0"],
        )
    )
    try:
        actual_port = _ws_port(browser)
        assert actual_port != hijack_port
        assert browser.ws_endpoint.startswith("ws://127.0.0.1:")
        # Nothing is listening on the port the caller tried to force.
        with socket.socket() as probe:
            probe.settimeout(0.3)
            assert probe.connect_ex(("127.0.0.1", hijack_port)) != 0
    finally:
        runner.run(browser.close())


def test_user_flags_cannot_enable_automation(runner, browser_executable, web_server) -> None:
    browser = runner.run(
        rwebly.launch(
            browser_executable,
            headless=True,
            args=["--enable-automation", "--user-data-dir=C:/rwebly-hijack-profile"],
        )
    )
    try:
        page = runner.run(browser.new_page())
        try:
            runner.run(page.goto(web_server.url("/index.html")))
            assert runner.run(page.evaluate("navigator.webdriver")) is False
        finally:
            runner.run(page.close())
        assert not Path("C:/rwebly-hijack-profile").exists()
    finally:
        runner.run(browser.close())


def test_launch_uses_ephemeral_port_and_private_profile(browser) -> None:
    assert browser.ws_endpoint.startswith("ws://127.0.0.1:")
    assert _ws_port(browser) > 0
    assert browser.user_data_dir is not None and browser.user_data_dir.is_dir()
    assert "rwebly-profile-" in browser.user_data_dir.name
    assert browser.user_data_dir.parent != Path.cwd()


# ---------------------------------------------------------------------------
# No script injection / no hidden evaluation
# ---------------------------------------------------------------------------


def test_no_script_registration_or_evaluate_on_lifecycle(runner, browser, web_server) -> None:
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
        runner.run(page.reload())
        runner.run(page.goto(web_server.url("/page2.html")))
        runner.run(page.go_back())
    finally:
        del browser.connection.send  # type: ignore[attr-defined]
        if page is not None:
            runner.run(page.close())
    forbidden = {
        "Page.addScriptToEvaluateOnNewDocument",
        "Page.addScriptToEvaluateOnLoad",
        "Page.removeScriptToEvaluateOnNewDocument",
        "Runtime.evaluate",
        "Runtime.callFunctionOn",
        "Runtime.runIfWaitingForDebugger",
    }
    assert not (set(calls) & forbidden), f"unexpected hidden calls: {set(calls) & forbidden}"
    assert "Page.navigate" in calls
    assert "Runtime.enable" in calls


def test_no_stealth_patches_or_playwright_markers(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/dom.html")))
    checks = {
        "navigator.webdriver": "navigator.webdriver === false",
        "pluginArray": "navigator.plugins.length >= 0",
        "languages": "Array.isArray(navigator.languages) && navigator.languages.length > 0",
        "chrome": "typeof window.chrome === 'object' || typeof window.chrome === 'undefined'",
        "webdriverGet": "navigator.webdriver === false",
        "noRweblyGlobal": "typeof window.__rwebly === 'undefined'",
        "noPlaywright": "typeof window.__playwright__binding__ === 'undefined'",
        "noCdc": "typeof window.cdc_adoQpoasnfa76pfcZLmcfl_Array === 'undefined'",
        "noSelenium": "typeof window._selenium === 'undefined' && typeof window.__selenium_unwrapped === 'undefined'",
        "noWebdriverProps": "typeof window.__webdriver_evaluate === 'undefined' && typeof window.__driver_evaluate === 'undefined'",
    }
    for name, expression in checks.items():
        assert run(runner, page.evaluate(expression)) is True, name
    # RWebly reports the browser's real user agent. Headless Chromium's genuine
    # UA contains "HeadlessChrome"; RWebly does not spoof it unless the caller
    # asks for a custom user_agent (unlike stealth patches, which rewrite it).
    ua = run(runner, page.evaluate("navigator.userAgent"))
    assert ua.startswith("Mozilla/5.0") and "Chrome/" in ua
    assert "AppleWebKit/537.36" in ua


def test_evaluate_has_no_command_line_api(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    assert run(runner, page.evaluate("typeof $")) == "undefined"
    assert run(runner, page.evaluate("typeof $$")) == "undefined"
    assert run(runner, page.evaluate("typeof inspect")) == "undefined"
    assert run(runner, page.evaluate("typeof $_")) == "undefined"


def test_selector_strings_are_not_evaluated_as_javascript(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    payload = "'); window.__xss = 1; //\" onmouseover=\"window.__xss = 2"
    run(
        runner,
        page.evaluate(
            "(markup) => { const el = document.createElement('div'); el.id = 'payload'; el.setAttribute('title', markup); document.body.appendChild(el); }",
            payload,
        ),
    )
    handle = run(runner, page.query_selector("#payload"))
    assert handle is not None
    assert run(runner, handle.get_attribute("title")) == payload
    # A selector that looks like injection is treated as a plain CSS selector and rejected.
    from rwebly.errors import SelectorError

    with pytest.raises(SelectorError):
        run(runner, page.query_selector("div'); window.__xss = 3; //"))
    assert run(runner, page.evaluate("window.__xss")) is None


def test_javascript_errors_do_not_break_connection(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    for expression in ("missingVar", "throw new Error('x')", "JSON.parse('{')", "null.x"):
        with pytest.raises(JavaScriptError):
            run(runner, page.evaluate(expression))
    assert run(runner, page.evaluate("1 + 1")) == 2
    assert run(runner, page.title()) == "RWebly Test Home"


def test_evaluate_is_isolated_between_pages(runner, browser, web_server) -> None:
    first = run(runner, browser.new_page())
    second = run(runner, browser.new_page())
    try:
        for page_handle in (first, second):
            run(runner, page_handle.goto(web_server.url("/index.html")))
        run(runner, first.evaluate("window.shared = 'first-only'"))
        assert run(runner, first.evaluate("window.shared")) == "first-only"
        assert run(runner, second.evaluate("typeof window.shared")) == "undefined"
        # Same-origin localStorage is shared per profile; sessionStorage is per tab.
        run(runner, first.evaluate("sessionStorage.setItem('k', 'one')"))
        assert run(runner, second.evaluate("sessionStorage.getItem('k')")) is None
    finally:
        run(runner, first.close())
        run(runner, second.close())


def test_dangerous_url_schemes_do_not_execute_scripts(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    with pytest.raises(NavigationError):
        run(runner, page.goto("javascript:window.__pwned = true", timeout=5))
    assert run(runner, page.evaluate("window.__pwned")) is None
    with pytest.raises(NavigationError):
        run(runner, page.goto("vbscript:msgbox(1)", timeout=5))
    assert run(runner, page.evaluate("1 + 1")) == 2


# ---------------------------------------------------------------------------
# Cleanup & stress
# ---------------------------------------------------------------------------


def test_close_terminates_browser_process_tree(runner, browser_executable) -> None:
    psutil = pytest.importorskip("psutil")
    browser = runner.run(rwebly.launch(browser_executable, headless=True))
    pid = browser.pid
    profile = browser.user_data_dir
    assert pid is not None and psutil.pid_exists(pid)
    page = runner.run(browser.new_page())
    runner.run(page.goto("data:text/html,<title>bye</title>"))
    run(runner, browser.close())
    assert not psutil.pid_exists(pid)
    assert profile is not None and not profile.exists()
    # No orphan process keeps using the deleted profile path.
    leftover = []
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmdline = " ".join(proc.info["cmdline"] or [])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if profile.name in cmdline:
            leftover.append(proc.info["pid"])
    assert leftover == []


def test_many_pages_open_close_cycle(runner, browser, web_server) -> None:
    for index in range(6):
        page = run(runner, browser.new_page())
        run(runner, page.set_content(f"<title>Page {index}</title><p>{index}</p>"))
        assert run(runner, page.title()) == f"Page {index}"
        run(runner, page.close())
    # Browser remains healthy and page tracking stays consistent.
    final = run(runner, browser.new_page(web_server.url("/index.html")))
    try:
        assert run(runner, final.title()) == "RWebly Test Home"
        assert len([item for item in browser.pages if not item.closed]) >= 1
    finally:
        run(runner, final.close())


@pytest.mark.asyncio
async def test_concurrent_pages_in_same_browser(browser_executable) -> None:
    browser = await rwebly.launch(browser_executable, headless=True)
    try:
        pages = [await browser.new_page() for _ in range(4)]

        async def work(page, index):
            await page.set_content(f"<title>Task {index}</title><div id='v'>{index}</div>")
            value = await page.evaluate("(n) => n * n", index)
            return await page.title(), value

        results = await asyncio.gather(*[work(page, index) for index, page in enumerate(pages)])
        assert results == [(f"Task {index}", index * index) for index in range(4)]
        for page in pages:
            await page.close()
        assert browser.pages == []
    finally:
        await browser.close()


def test_large_payloads_and_unicode_round_trip(runner, page) -> None:
    run(runner, page.set_content("<title>Payload</title><div id='big'></div>"))
    big = "Tiếng Việt 🚀 " * 5000
    run(runner, page.evaluate("(value) => { window.__big = value; document.getElementById('big').textContent = value; }", big))
    assert run(runner, page.evaluate("window.__big")) == big
    assert run(runner, page.text_content("#big")) == big
    values = list(range(500))
    assert run(runner, page.evaluate("(items) => items.map(x => x * 2)", values)) == [item * 2 for item in values]


def test_stress_repeated_evaluate_and_queries(runner, dom_page) -> None:
    for index in range(40):
        assert run(runner, dom_page.evaluate("(n) => n + 1", index)) == index + 1
        assert run(runner, dom_page.locator(".item").nth(index % 5).text_content()) == f"Item {index % 5}"
    assert run(runner, dom_page.title()) == "DOM Playground"


def test_stale_handles_mapped_after_dom_replacement(runner, dom_page) -> None:
    handle = run(runner, dom_page.query_selector("#heading"))
    run(runner, dom_page.evaluate("document.body.innerHTML = '<p id=\"fresh\">fresh</p>'"))
    with pytest.raises(StaleElementError):
        run(runner, handle.text_content())
    fresh = run(runner, dom_page.query_selector("#fresh"))
    assert run(runner, fresh.text_content()) == "fresh"


def test_browser_close_unblocks_pending_operations(runner, browser_executable) -> None:
    async def scenario():
        other = await rwebly.launch(browser_executable, headless=True)
        page = await other.new_page()
        await page.set_content("<title>closing</title><div id='x'>x</div>")
        # Closing the browser closes pages and rejects later use.
        await other.close()
        try:
            await page.evaluate("1 + 1")
        except PageClosedError:
            return "page-closed"
        return "unexpected"

    assert runner.run(scenario()) == "page-closed"


def test_cdp_error_from_bad_method_is_reported(runner, page) -> None:
    with pytest.raises(CDPError) as info:
        run(runner, page._send("Page.definitelyNotARealMethod"))
    assert info.value.method == "Page.definitelyNotARealMethod"
    assert run(runner, page.evaluate("2 + 2")) == 4
