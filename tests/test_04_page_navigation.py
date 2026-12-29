"""Page navigation, waiting, evaluation and content tests against a real browser."""

from __future__ import annotations

import math

import pytest

from rwebly import NavigationResult, PageClosedError
from rwebly.errors import JavaScriptError, NavigationError, RWeblyError, SelectorError, WaitTimeoutError


def run(runner, coro):
    return runner.run(coro)


# ---------------------------------------------------------------------------
# set_content / title / content
# ---------------------------------------------------------------------------


def test_set_content_and_title_content(runner, page) -> None:
    run(
        runner,
        page.set_content(
            "<!doctype html><html><head><title>Hello RWebly</title></head>"
            "<body><h1 id='h'>Hi</h1><p class='x'>One</p></body></html>"
        ),
    )
    assert run(runner, page.title()) == "Hello RWebly"
    content = run(runner, page.content())
    assert "<title>Hello RWebly</title>" in content
    assert "id=\"h\"" in content
    assert page.url == "about:blank"


def test_set_content_empty_and_unicode(runner, page) -> None:
    run(runner, page.set_content("<title>Tiếng Việt</title><p id='p'>Xin chào 🌍</p>"))
    assert run(runner, page.title()) == "Tiếng Việt"
    assert run(runner, page.text_content("#p")) == "Xin chào 🌍"


@pytest.mark.parametrize("wait_until", ["load", "domcontentloaded"])
def test_set_content_wait_until_values(runner, page, wait_until: str) -> None:
    run(runner, page.set_content(f"<title>{wait_until}</title><p>ok</p>", wait_until=wait_until))
    assert run(runner, page.title()) == wait_until
    with pytest.raises(ValueError):
        run(runner, page.set_content("<p>x</p>", wait_until="commit"))


def test_set_content_networkidle(runner, page) -> None:
    import sys

    if sys.platform == "darwin":
        pytest.skip("macOS headless Chromium may not emit Page.lifecycleEvent networkIdle for setDocumentContent")
    run(runner, page.set_content("<title>networkidle</title><p>ok</p>", wait_until="networkidle"))
    assert run(runner, page.title()) == "networkidle"


def test_set_content_validation(runner, page) -> None:
    with pytest.raises(TypeError):
        run(runner, page.set_content(None))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run(runner, page.set_content("<p>x</p>", wait_until="bogus"))


def test_set_content_waits_for_load_event(runner, page) -> None:
    html = "<title>Load</title><script>window.addEventListener('load', () => { document.title = 'Loaded'; });</script>"
    run(runner, page.set_content(html))
    assert run(runner, page.title()) == "Loaded"


# ---------------------------------------------------------------------------
# goto
# ---------------------------------------------------------------------------


def test_goto_returns_navigation_result(runner, page, web_server) -> None:
    result = run(runner, page.goto(web_server.url("/index.html")))
    assert isinstance(result, NavigationResult)
    assert result.ok is True
    assert result.status == 200
    assert result.url.endswith("/index.html")
    assert result.frame_id
    assert result.loader_id
    assert page.url == result.url
    assert run(runner, page.title()) == "RWebly Test Home"


@pytest.mark.parametrize("wait_until", ["load", "domcontentloaded", "commit", "networkidle", "none"])
def test_goto_wait_until_variants(runner, page, web_server, wait_until: str) -> None:
    result = run(runner, page.goto(web_server.url("/page2.html"), wait_until=wait_until))
    assert result.url.endswith("/page2.html")
    if wait_until != "none":
        assert run(runner, page.title()) == "RWebly Page Two"


def test_goto_404_is_not_ok(runner, page, web_server) -> None:
    result = run(runner, page.goto(web_server.url("/status/404")))
    assert result.status == 404
    assert result.ok is False
    assert run(runner, page.title()) == "Status 404"


def test_goto_500_page_still_commits(runner, page, web_server) -> None:
    result = run(runner, page.goto(web_server.url("/status/500")))
    assert result.status == 500 and not result.ok
    assert run(runner, page.text_content("h1")) == "Status 500"


def test_goto_follows_redirects(runner, page, web_server) -> None:
    result = run(runner, page.goto(web_server.url("/redirect-chain")))
    assert result.status == 200
    assert result.url.endswith("/page2.html")
    assert run(runner, page.title()) == "RWebly Page Two"


def test_goto_invalid_url_argument(runner, page) -> None:
    with pytest.raises(ValueError):
        run(runner, page.goto(""))
    with pytest.raises(ValueError):
        run(runner, page.goto("http://127.0.0.1:1", wait_until="bogus"))


def test_goto_unreachable_port_raises_navigation_error(runner, page) -> None:
    with pytest.raises(NavigationError):
        run(runner, page.goto("http://127.0.0.1:9/never", timeout=10))


def test_goto_slow_page_timeout_raises(runner, page, web_server) -> None:
    with pytest.raises(WaitTimeoutError):
        run(runner, page.goto(web_server.url("/slow-page?ms=2500"), timeout=0.3))


def test_goto_with_referrer(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.set_content("<a id='go' href='/api/echo'>echo</a>"))
    # Navigate using the referrer option directly.
    result = run(
        runner,
        page.goto(
            web_server.url("/api/echo"),
            referrer=web_server.url("/index.html"),
            referrer_policy="origin",
        ),
    )
    assert result.status == 200
    body = run(runner, page.inner_text("body"))
    assert '"referer": "http://127.0.0.1:' in body.lower()


def test_url_updates_on_navigation_and_hash_change(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    assert page.url.endswith("/index.html")
    run(runner, page.evaluate("location.hash = 'section'"))
    run(runner, page.wait_for_timeout(100))
    assert page.url.endswith("/index.html#section")
    assert run(runner, page.evaluate("location.hash")) == "#section"


def test_spa_history_pushstate_updates_url(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.evaluate("history.pushState({}, '', '/spa/route')"))
    run(runner, page.wait_for_timeout(100))
    assert page.url.endswith("/spa/route")


# ---------------------------------------------------------------------------
# Links, history & reload
# ---------------------------------------------------------------------------


def test_click_link_navigates_and_history_round_trip(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    async def click_and_wait():
        async with page.expect_navigation() as navigation:
            await page.click("#link")
            await navigation
        return page.url

    run(runner, click_and_wait())
    assert page.url.endswith("/page2.html")
    assert run(runner, page.title()) == "RWebly Page Two"

    back = run(runner, page.go_back())
    assert back is not None
    assert page.url.endswith("/index.html")
    assert run(runner, page.title()) == "RWebly Test Home"

    forward = run(runner, page.go_forward())
    assert forward is not None
    assert page.url.endswith("/page2.html")
    assert run(runner, page.title()) == "RWebly Page Two"

    # No more forward entries.
    assert run(runner, page.go_forward()) is None


def test_go_back_returns_none_at_start(runner, browser, page, web_server) -> None:
    fresh = run(runner, browser.new_page())
    try:
        assert run(runner, fresh.go_back()) is None
        assert run(runner, fresh.go_forward()) is None
    finally:
        run(runner, fresh.close())
    # After navigating from about:blank the initial entry is real history.
    run(runner, page.goto(web_server.url("/index.html")))
    back = run(runner, page.go_back())
    assert back is None or back.url == "about:blank"


def test_reload_updates_page_state(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.evaluate("document.getElementById('title').textContent = 'mutated'"))
    assert run(runner, page.text_content("#title")) == "mutated"
    result = run(runner, page.reload())
    assert result.status == 200
    assert run(runner, page.text_content("#title")) == "Welcome to RWebly"


def test_reload_ignores_cache(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    result = run(runner, page.reload(ignore_cache=True, wait_until="domcontentloaded"))
    assert result.url.endswith("/index.html")


def test_reload_wait_until_validation(runner, page) -> None:
    with pytest.raises(ValueError):
        run(runner, page.reload(wait_until="bogus"))


# ---------------------------------------------------------------------------
# wait_for_url / wait_for_load_state / wait_for_function / wait_for_timeout
# ---------------------------------------------------------------------------


def test_wait_for_url_matches_glob(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.evaluate("setTimeout(() => { location.href = '/page2.html'; }, 80);"))
    run(runner, page.wait_for_url("**/page2.html", timeout=5))
    assert page.url.endswith("/page2.html")


def test_wait_for_url_timeout(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    with pytest.raises(WaitTimeoutError):
        run(runner, page.wait_for_url("**/nope.html", timeout=0.3))
    with pytest.raises(TypeError):
        run(runner, page.wait_for_url(123))  # type: ignore[arg-type]


def test_wait_for_load_state_variants(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/network.html"), wait_until="none"))
    run(runner, page.wait_for_load_state("load", timeout=5))
    run(runner, page.wait_for_load_state("domcontentloaded", timeout=5))
    run(runner, page.wait_for_load_state("networkidle", timeout=5))
    assert run(runner, page.text_content("#done")) == "done"


def test_wait_for_load_state_validation(runner, page) -> None:
    with pytest.raises(ValueError):
        run(runner, page.wait_for_load_state("almost"))


def test_networkidle_waits_for_slow_fetch(runner, page, web_server) -> None:
    import time

    start = time.perf_counter()
    run(runner, page.goto(web_server.url("/network.html"), wait_until="networkidle", timeout=10))
    elapsed = time.perf_counter() - start
    assert run(runner, page.text_content("#done")) == "done"
    assert elapsed >= 0.3


def test_wait_for_network_idle_direct(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/network.html"), wait_until="load"))
    run(runner, page.wait_for_network_idle(timeout=5, idle_ms=100))
    assert run(runner, page.text_content("#done")) == "done"


def test_wait_for_function(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    async def trigger():
        await page.evaluate("setTimeout(() => { document.getElementById('title').dataset.ready = 'yes'; }, 80)")
        return await page.wait_for_function("() => document.getElementById('title').dataset.ready === 'yes'", timeout=3)

    assert run(runner, trigger()) is True
    # Passing an argument works too.
    assert run(
        runner,
        page.wait_for_function("(value) => document.title.includes(value)", "RWebly", timeout=1),
    ) is True
    assert run(runner, page.wait_for_function("document.title.includes('RWebly')", timeout=1)) is True


def test_wait_for_function_timeout_and_validation(runner, page) -> None:
    with pytest.raises(WaitTimeoutError):
        run(runner, page.wait_for_function("() => false", timeout=0.25))
    with pytest.raises(ValueError):
        run(runner, page.wait_for_function(""))
    with pytest.raises(ValueError):
        run(runner, page.wait_for_function("() => true", polling=0))


def test_wait_for_timeout(runner, page) -> None:
    import time

    start = time.perf_counter()
    run(runner, page.wait_for_timeout(80))
    assert time.perf_counter() - start >= 0.07
    with pytest.raises(ValueError):
        run(runner, page.wait_for_timeout(-1))
    run(runner, page.wait_for_timeout(0))


# ---------------------------------------------------------------------------
# wait_for_selector / expect_navigation
# ---------------------------------------------------------------------------


def test_wait_for_selector_attached_visible_hidden_detached(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/dom.html")))
    handle = run(runner, page.wait_for_selector("#heading", state="visible"))
    assert handle is not None
    assert run(runner, handle.text_content()) == "DOM Heading"
    assert run(runner, page.wait_for_selector("#hidden-box", state="attached")) is not None
    assert run(runner, page.wait_for_selector("#hidden-box", state="hidden")) is None
    assert run(runner, page.wait_for_selector("#never-there", state="detached", timeout=1)) is None
    run(runner, page.evaluate("document.getElementById('para').remove()"))
    assert run(runner, page.wait_for_selector("#para", state="detached", timeout=2)) is None


def test_wait_for_selector_timeout_and_validation(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    with pytest.raises(WaitTimeoutError):
        run(runner, page.wait_for_selector("#missing", timeout=0.25))
    with pytest.raises(WaitTimeoutError):
        run(runner, page.wait_for_selector("#title", state="hidden", timeout=0.25))
    with pytest.raises(ValueError):
        run(runner, page.wait_for_selector("#title", state="bogus"))
    with pytest.raises(ValueError):
        run(runner, page.wait_for_selector(""))


def test_expect_navigation_waits_for_form_submit(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/form.html")))
    run(runner, page.fill("#q", "hello world"))
    async def submit():
        async with page.expect_navigation(timeout=5) as navigation:
            await page.press("#q", "Enter")
            await navigation
        return page.url, await page.title()

    url, title = run(runner, submit())
    assert "/submit?" in url and "q=hello+world" in url
    assert title == "Submitted q=hello world"


def test_expect_navigation_validation(runner, page) -> None:
    with pytest.raises(ValueError):
        page.expect_navigation(wait_until="none")
    with pytest.raises(ValueError):
        page.expect_navigation(wait_until="adjacent")


def test_expect_navigation_with_domcontentloaded_and_commit(runner, page, web_server) -> None:
    for wait_until in ("commit", "domcontentloaded"):
        run(runner, page.goto(web_server.url("/index.html")))
        async def click_wait():
            async with page.expect_navigation(wait_until=wait_until, timeout=5) as navigation:
                await page.click("#link")
                await navigation

        run(runner, click_wait())
        run(runner, page.wait_for_url("**/page2.html", timeout=5, wait_until="load"))
        assert run(runner, page.title()) == "RWebly Page Two"


# ---------------------------------------------------------------------------
# evaluate
# ---------------------------------------------------------------------------


def test_evaluate_expressions_and_functions(runner, page) -> None:
    run(runner, page.set_content("<title>Eval</title><input id='i' value='5'>"))
    assert run(runner, page.evaluate("1 + 2")) == 3
    assert run(runner, page.evaluate("'3' + 4")) == "34"
    assert run(runner, page.evaluate("document.title")) == "Eval"
    assert run(runner, page.evaluate("() => document.title")) == "Eval"
    assert run(runner, page.evaluate("(arg) => arg.a + arg.b", {"a": 2, "b": 3})) == 5
    assert run(runner, page.evaluate("x => x * 2", 21)) == 42
    assert run(runner, page.evaluate("function (n) { return n + 1; }", 1)) == 2
    assert run(runner, page.evaluate("({a: [1, 2], b: 'Tiếng Việt'})")) == {"a": [1, 2], "b": "Tiếng Việt"}
    assert run(runner, page.evaluate("[1, 2, 3].map(x => x * x)")) == [1, 4, 9]
    assert run(runner, page.evaluate("null")) is None
    assert run(runner, page.evaluate("undefined")) is None
    assert run(runner, page.evaluate("true")) is True


def test_evaluate_async_and_promise(runner, page) -> None:
    run(runner, page.set_content("<p>async</p>"))
    assert run(runner, page.evaluate("async () => 7")) == 7
    assert run(runner, page.evaluate("new Promise(resolve => setTimeout(() => resolve('later'), 30))")) == "later"
    assert run(runner, page.evaluate("async (ms) => { await new Promise(r => setTimeout(r, ms)); return 'waited'; }", 20)) == "waited"
    # With await_promise disabled the promise is not awaited and yields no value.
    assert not run(runner, page.evaluate("new Promise(resolve => setTimeout(() => resolve(1), 10))", await_promise=False))


def test_evaluate_unserializable_values(runner, page) -> None:
    assert math.isnan(run(runner, page.evaluate("NaN")))
    assert run(runner, page.evaluate("Infinity")) == float("inf")
    assert run(runner, page.evaluate("-Infinity")) == float("-inf")
    assert run(runner, page.evaluate("1n")) == 1
    assert math.copysign(1.0, run(runner, page.evaluate("-0"))) == -1.0


def test_evaluate_return_by_value_false(runner, page) -> None:
    result = run(runner, page.evaluate("({a: 1})", return_by_value=False))
    assert isinstance(result, dict)
    assert result.get("type") == "object"


def test_evaluate_exceptions_raise_javascript_error(runner, page) -> None:
    with pytest.raises(JavaScriptError) as info:
        run(runner, page.evaluate("missingVariable + 1"))
    assert "missingVariable" in str(info.value)
    assert isinstance(info.value.details, dict)
    with pytest.raises(JavaScriptError, match="boom"):
        run(runner, page.evaluate("(() => { throw new Error('boom'); })()"))
    with pytest.raises(JavaScriptError):
        run(runner, page.evaluate("async () => { throw new RangeError('async boom'); }"))


def test_evaluate_validation(runner, page) -> None:
    with pytest.raises(ValueError):
        run(runner, page.evaluate(""))
    with pytest.raises(ValueError):
        run(runner, page.evaluate("   "))
    with pytest.raises(ValueError):
        run(runner, page.evaluate(None))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run(runner, page.evaluate("1 + 1", 5))  # arg only valid for function expression


def test_evaluate_user_gesture_and_unicode(runner, page) -> None:
    run(runner, page.set_content("<p>gesture</p>"))
    assert run(runner, page.evaluate("() => 'Xin chào'")) == "Xin chào"
    assert run(runner, page.evaluate("1", user_gesture=False)) == 1


def test_title_on_page_without_title(runner, page) -> None:
    run(runner, page.set_content("<p>no title</p>"))
    assert run(runner, page.title()) == ""


def test_closed_page_methods_raise_page_closed(runner, browser) -> None:
    p = run(runner, browser.new_page())
    run(runner, p.close())
    assert p.closed
    for method, args in (
        ("title", ()),
        ("content", ()),
        ("reload", ()),
        ("evaluate", ("1",)),
        ("set_content", ("<p>x</p>",)),
        ("wait_for_timeout", (1,)),
    ):
        with pytest.raises(PageClosedError):
            run(runner, getattr(p, method)(*args))
