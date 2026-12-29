"""Browser contexts, cookie management and per-page emulation options."""

from __future__ import annotations

import time

import pytest

from rwebly import BrowserContext, RWeblyError
from rwebly.errors import PageClosedError


def run(runner, coro):
    return runner.run(coro)


# ---------------------------------------------------------------------------
# Contexts
# ---------------------------------------------------------------------------


def test_new_context_is_isolated_and_tracked(runner, browser, web_server) -> None:
    assert isinstance(browser.default_context, BrowserContext)
    context = run(runner, browser.new_context())
    assert isinstance(context, BrowserContext)
    assert context in browser.contexts
    assert context.id is not None and context.id != browser.default_context.id
    assert context.closed is False
    assert context.pages == []
    assert "BrowserContext" in repr(context)
    page = run(runner, context.new_page())
    assert context.pages == [page]
    assert page in browser.pages
    assert page.context is context
    run(runner, page.goto(web_server.url("/api/set-cookie?name=iso&value=ctx")))
    assert "iso=ctx" in run(runner, page.evaluate("document.cookie"))
    # The default context does not see the isolated context's cookie.
    other = run(runner, browser.new_page())
    try:
        run(runner, other.goto(web_server.url("/index.html")))
        assert "iso=ctx" not in run(runner, other.evaluate("document.cookie"))
    finally:
        run(runner, other.close())
    run(runner, context.close())
    assert context.closed is True
    assert page.closed is True
    assert context not in browser.contexts
    assert page not in browser.pages
    assert web_server.base_url not in " ".join(item.get("domain", "") for item in run(runner, browser.default_context.cookies()))


def test_context_cookie_isolation_between_two_contexts(runner, browser, web_server) -> None:
    first = run(runner, browser.new_context())
    second = run(runner, browser.new_context())
    try:
        p1 = run(runner, first.new_page())
        p2 = run(runner, second.new_page())
        run(runner, p1.goto(web_server.url("/api/set-cookie?name=c&value=1")))
        run(runner, p2.goto(web_server.url("/index.html")))
        assert run(runner, p1.evaluate("document.cookie")) == "c=1"
        assert run(runner, p2.evaluate("document.cookie")) == ""
    finally:
        run(runner, first.close())
        run(runner, second.close())


def test_context_manager_semantics(runner, browser, web_server) -> None:
    async def scenario():
        async with await browser.new_context() as context:
            page = await context.new_page()
            await page.goto(web_server.url("/page2.html"))
            title = await page.title()
        return title, context.closed, page.closed

    title, context_closed, page_closed = run(runner, scenario())
    assert title == "RWebly Page Two"
    assert context_closed is True and page_closed is True


def test_closed_context_rejects_new_pages_and_cookies(runner, browser) -> None:
    context = run(runner, browser.new_context())
    run(runner, context.close())
    run(runner, context.close())  # idempotent
    with pytest.raises(RWeblyError):
        run(runner, context.new_page())
    with pytest.raises(RWeblyError):
        run(runner, context.cookies())
    with pytest.raises(RWeblyError):
        run(runner, context.clear_cookies())
    with pytest.raises(RWeblyError):
        run(runner, context.add_cookies([{"name": "a", "value": "b", "url": "http://x.test/"}]))


def test_context_options_inherited_and_overridden(runner, browser, web_server) -> None:
    context = run(
        runner,
        browser.new_context(
            viewport=(800, 600),
            user_agent="RWeblyContext/1.0",
            locale="vi-VN",
            timezone="Asia/Ho_Chi_Minh",
            extra_headers={"X-Context": "yes"},
        ),
    )
    try:
        page = run(runner, context.new_page())
        run(runner, page.goto(web_server.url("/api/echo")))
        assert run(runner, page.evaluate("window.innerWidth")) == 800
        assert run(runner, page.evaluate("window.innerHeight")) == 600
        assert run(runner, page.evaluate("navigator.userAgent")) == "RWeblyContext/1.0"
        assert run(runner, page.evaluate("navigator.language")) == "vi-VN"
        assert run(runner, page.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone")) in (
            "Asia/Ho_Chi_Minh",
            "Asia/Saigon",
        )
        body = run(runner, page.inner_text("body"))
        assert '"x-context": "yes"' in body.lower()
        # Per-page overrides win over context defaults.
        override = run(runner, context.new_page(viewport=(640, 480), locale="en-US", extra_headers={"X-Page": "1"}))
        run(runner, override.goto(web_server.url("/api/echo")))
        assert run(runner, override.evaluate("window.innerWidth")) == 640
        assert run(runner, override.evaluate("navigator.language")) == "en-US"
        body2 = run(runner, override.inner_text("body")).lower()
        assert '"x-page": "1"' in body2
        assert '"x-context"' not in body2
    finally:
        run(runner, context.close())


def test_context_option_validation(runner, browser) -> None:
    with pytest.raises(ValueError):
        run(runner, browser.new_context(viewport=(0, 100)))
    with pytest.raises(ValueError):
        run(runner, browser.new_context(user_agent=""))
    with pytest.raises(ValueError):
        run(runner, browser.new_context(locale=""))
    with pytest.raises(ValueError):
        run(runner, browser.new_context(timezone=""))
    with pytest.raises(TypeError):
        run(runner, browser.new_context(extra_headers=[("a", "b")]))  # type: ignore[arg-type]


def test_default_context_close_closes_pages_but_keeps_browser(runner, browser, web_server) -> None:
    page = run(runner, browser.new_page(web_server.url("/index.html")))
    assert page in browser.pages
    run(runner, browser.default_context.close())
    assert page.closed is True
    assert browser.closed is False
    other = run(runner, browser.new_page())
    assert other in browser.pages
    run(runner, other.close())


# ---------------------------------------------------------------------------
# Page cookies
# ---------------------------------------------------------------------------


def test_page_set_cookie_and_cookies_urls(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.set_cookie("alpha", "1", url=web_server.url("/")))
    run(runner, page.set_cookie("beta", "2", url=web_server.url("/"), http_only=True, same_site="lax", expires=time.time() + 3600))
    cookies = run(runner, page.cookies())
    names = {cookie["name"]: cookie for cookie in cookies}
    assert names["alpha"]["value"] == "1"
    assert names["beta"]["httpOnly"] is True
    assert names["beta"]["sameSite"] == "Lax"
    assert names["beta"]["expires"] > time.time()
    assert "alpha=1" in run(runner, page.evaluate("document.cookie"))
    assert "beta=2" not in run(runner, page.evaluate("document.cookie"))  # httpOnly hidden from JS
    filtered = run(runner, page.cookies(urls=[web_server.url("/")]))
    assert {cookie["name"] for cookie in filtered} >= {"alpha", "beta"}
    assert run(runner, page.cookies(urls=["http://other.invalid/"])) == []


def test_page_cookie_domain_attribute(runner, page, web_server) -> None:
    host = f"127.0.0.1"
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.set_cookie("dom", "value", domain=host, path="/", same_site="Strict"))
    cookies = {cookie["name"]: cookie for cookie in run(runner, page.cookies())}
    assert cookies["dom"]["value"] == "value"
    assert cookies["dom"]["path"] == "/"
    assert cookies["dom"]["sameSite"] == "Strict"


def test_page_delete_and_clear_cookies(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.set_cookie("one", "1", url=web_server.url("/")))
    run(runner, page.set_cookie("two", "2", url=web_server.url("/")))
    run(runner, page.delete_cookies("one"))
    names = {cookie["name"] for cookie in run(runner, page.cookies())}
    assert "one" not in names and "two" in names
    run(runner, page.clear_cookies())
    assert all(cookie["name"] != "two" for cookie in run(runner, page.cookies()))
    assert "one" not in run(runner, page.evaluate("document.cookie"))


def test_page_add_cookies_batch(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(
        runner,
        page.add_cookies(
            [
                {"name": "a", "value": "1", "url": web_server.url("/")},
                {"name": "b", "value": "2", "url": web_server.url("/"), "same_site": "strict"},
            ]
        ),
    )
    cookie = run(runner, page.evaluate("document.cookie"))
    assert "a=1" in cookie and "b=2" in cookie


def test_page_cookie_validation(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    with pytest.raises(ValueError):
        run(runner, page.set_cookie("", "1", url=web_server.url("/")))
    with pytest.raises(TypeError):
        run(runner, page.set_cookie("a", 1, url=web_server.url("/")))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run(runner, page.set_cookie("a", "1"))
    with pytest.raises(ValueError):
        run(runner, page.set_cookie("a", "1", url=web_server.url("/"), domain="127.0.0.1"))
    with pytest.raises(ValueError):
        run(runner, page.set_cookie("a", "1", url=web_server.url("/"), same_site="weird"))
    with pytest.raises(TypeError):
        run(runner, page.add_cookies({"name": "a"}))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        run(runner, page.add_cookies(["not-a-mapping"]))  # type: ignore[list-item]
    with pytest.raises(TypeError):
        run(runner, page.cookies(urls="http://x.test/"))  # type: ignore[arg-type]


def test_context_cookie_helpers(runner, browser, web_server) -> None:
    context = run(runner, browser.new_context())
    try:
        run(runner, context.add_cookies([{"name": "ctx", "value": "yes", "url": web_server.url("/")}]))
        cookies = run(runner, context.cookies(urls=[web_server.url("/")]))
        assert any(cookie["name"] == "ctx" and cookie["value"] == "yes" for cookie in cookies)
        run(runner, context.set_cookie("second", "2", url=web_server.url("/")))
        assert any(cookie["name"] == "second" for cookie in run(runner, context.cookies()))
        run(runner, context.clear_cookies())
        assert run(runner, context.cookies()) == []
    finally:
        run(runner, context.close())


def test_context_cookie_helper_validation(runner, browser) -> None:
    context = run(runner, browser.new_context())
    try:
        with pytest.raises(TypeError):
            run(runner, context.cookies(urls="http://x.test/"))  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            run(runner, context.add_cookies({"name": "x"}))  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            run(runner, context.add_cookies([{"name": "x", "value": "1"}]))
        with pytest.raises(ValueError):
            run(runner, context.add_cookies([{"name": "x", "value": "1", "url": "http://x.test/", "same_site": "bogus"}]))
        with pytest.raises(ValueError):
            run(runner, context.set_cookie("x", "1", url="http://x.test/", domain="x.test"))
    finally:
        run(runner, context.close())


# ---------------------------------------------------------------------------
# Emulation options
# ---------------------------------------------------------------------------


def test_page_new_page_viewport_user_agent_locale_timezone_headers(runner, browser, web_server) -> None:
    page = run(
        runner,
        browser.new_page(
            viewport=(1024, 640),
            user_agent="RWeblyUA/2.0",
            locale="fr-FR",
            timezone="Europe/Paris",
            extra_headers={"X-Test": "abc"},
        ),
    )
    try:
        run(runner, page.goto(web_server.url("/api/echo")))
        assert run(runner, page.evaluate("[window.innerWidth, window.innerHeight]")) == [1024, 640]
        assert run(runner, page.evaluate("navigator.userAgent")) == "RWeblyUA/2.0"
        assert run(runner, page.evaluate("navigator.language")) == "fr-FR"
        assert run(runner, page.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone")) == "Europe/Paris"
        body = run(runner, page.inner_text("body")).lower()
        assert '"x-test": "abc"' in body
    finally:
        run(runner, page.close())


def test_set_viewport_dynamic_and_clear(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.set_viewport(900, 500, device_scale_factor=2))
    assert run(runner, page.evaluate("[window.innerWidth, window.innerHeight, window.devicePixelRatio]")) == [900, 500, 2]
    assert page.viewport is not None and page.viewport["width"] == 900
    assert page.viewport["device_scale_factor"] == 2.0
    run(runner, page.set_viewport({"width": 700, "height": 400}))
    assert run(runner, page.evaluate("[window.innerWidth, window.innerHeight]")) == [700, 400]
    run(runner, page.set_viewport(375, 667, mobile=True, has_touch=True, device_scale_factor=2))
    assert run(runner, page.evaluate("navigator.maxTouchPoints")) == 1
    assert run(runner, page.evaluate("matchMedia('(pointer: coarse)').matches")) is True
    assert run(runner, page.evaluate("window.devicePixelRatio")) == 2
    assert page.viewport["mobile"] is True and page.viewport["has_touch"] is True
    assert page.viewport["device_scale_factor"] == 2.0
    run(runner, page.set_viewport(None))
    assert page.viewport is None
    # Validation
    with pytest.raises(ValueError):
        run(runner, page.set_viewport(0, 400))
    with pytest.raises((ValueError, TypeError)):
        run(runner, page.set_viewport("big"))


def test_set_user_agent_and_headers_and_locale_and_timezone(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    run(runner, page.set_user_agent("CustomAgent/9", accept_language="de-DE", platform="Linux x86_64"))
    assert run(runner, page.evaluate("navigator.userAgent")) == "CustomAgent/9"
    assert run(runner, page.evaluate("navigator.language")) == "de-DE"
    assert run(runner, page.evaluate("navigator.platform")) == "Linux x86_64"
    run(runner, page.set_extra_headers({"X-One": "1", "X-Two": 2}))
    run(runner, page.set_extra_headers(None))
    run(runner, page.set_locale("ja-JP"))
    assert run(runner, page.evaluate("navigator.language")) == "ja-JP"
    run(runner, page.set_timezone("Asia/Tokyo"))
    assert run(runner, page.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone")) == "Asia/Tokyo"
    run(runner, page.set_extra_headers({"X-Final": "yes"}))
    run(runner, page.goto(web_server.url("/api/echo")))
    assert '"x-final": "yes"' in run(runner, page.inner_text("body")).lower()
    assert run(runner, page.evaluate("navigator.userAgent")) == "CustomAgent/9"
    assert run(runner, page.evaluate("navigator.language")) == "ja-JP"


def test_emulation_validation_errors(runner, page) -> None:
    with pytest.raises(ValueError):
        run(runner, page.set_user_agent(""))
    with pytest.raises(ValueError):
        run(runner, page.set_timezone(""))
    with pytest.raises(ValueError):
        run(runner, page.set_locale(""))
    with pytest.raises(TypeError):
        run(runner, page.set_extra_headers([("X", "Y")]))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run(runner, page.set_extra_headers({"": "v"}))


def test_bring_to_front(runner, page) -> None:
    run(runner, page.bring_to_front())


def test_closed_context_page_operations_fail(runner, browser, web_server) -> None:
    context = run(runner, browser.new_context())
    page = run(runner, context.new_page())
    run(runner, context.close())
    assert page.closed is True
    with pytest.raises(PageClosedError):
        run(runner, page.title())
