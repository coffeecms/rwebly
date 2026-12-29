"""Console, pageerror, dialog and raw CDP event tests."""

from __future__ import annotations

import asyncio

import pytest

from rwebly import ConsoleMessage, Dialog, PageError
from rwebly.errors import RWeblyError


def run(runner, coro):
    return runner.run(coro)


# ---------------------------------------------------------------------------
# Console
# ---------------------------------------------------------------------------


def test_console_messages_collected_and_handler_called(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    received: list[ConsoleMessage] = []
    page.on("console", received.append)
    run(runner, page.evaluate("console.log('hello', 42, {a: 1}); console.warn('careful'); console.error('bad')"))
    run(runner, page.wait_for_timeout(150))
    assert len(received) == 3
    assert all(isinstance(item, ConsoleMessage) for item in received)
    log = next(item for item in received if item.text == "hello 42 Object")
    assert log.type == "log"
    assert log.args[:2] == ["hello", 42]
    careful = next(item for item in received if item.text == "careful")
    assert careful.type in ("warning", "warn")
    assert any(item.text == "bad" and item.type == "error" for item in received)
    # The page keeps a bounded history as well.
    assert any(item.text == "hello 42 Object" for item in page.console_messages)


def test_console_handler_removed_with_off(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    received: list[ConsoleMessage] = []
    page.on("console", received.append)
    run(runner, page.evaluate("console.log('one')"))
    run(runner, page.wait_for_timeout(100))
    page.off("console", received.append)  # different bound method object, not registered
    page.off("console", received.append)
    assert len(received) == 1
    # Register a named function so off() can find it.
    named: list[ConsoleMessage] = []

    def handler(message: ConsoleMessage) -> None:
        named.append(message)

    page.on("console", handler)
    run(runner, page.evaluate("console.log('two')"))
    run(runner, page.wait_for_timeout(100))
    page.off("console", handler)
    run(runner, page.evaluate("console.log('three')"))
    run(runner, page.wait_for_timeout(100))
    assert [item.text for item in named] == ["two"]


def test_console_async_handler_is_awaited_in_background(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    received: list[str] = []

    async def handler(message: ConsoleMessage) -> None:
        await asyncio.sleep(0.02)
        received.append(message.text)

    page.on("console", handler)
    run(runner, page.evaluate("console.log('async console')"))
    run(runner, page.wait_for_timeout(200))
    assert received == ["async console"]


def test_console_handler_exception_does_not_break_page(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    page.on("console", lambda message: 1 / 0)
    run(runner, page.evaluate("console.log('still alive')"))
    run(runner, page.wait_for_timeout(100))
    assert run(runner, page.evaluate("1 + 1")) == 2


def test_console_handler_validation(runner, page) -> None:
    with pytest.raises(ValueError):
        page.on("", print)
    with pytest.raises(TypeError):
        page.on("console", "not callable")
    page.off("console", lambda: None)  # unknown handler is ignored
    page.off("unknown-event", lambda: None)


# ---------------------------------------------------------------------------
# Page errors
# ---------------------------------------------------------------------------


def test_pageerror_collected_for_uncaught_exceptions(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    errors: list[PageError] = []
    page.on("pageerror", errors.append)
    run(runner, page.evaluate("setTimeout(() => { throw new Error('uncaught boom'); }, 10)"))
    run(runner, page.wait_for_timeout(250))
    assert len(errors) >= 1
    assert "uncaught boom" in errors[0].message
    assert isinstance(errors[0], PageError)
    assert any("uncaught boom" in item.message for item in page.page_errors)


def test_syntax_error_in_script_creates_pageerror(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    errors: list[PageError] = []
    page.on("pageerror", errors.append)
    run(runner, page.evaluate("setTimeout(() => { eval('let = ;'); }, 0)"))
    run(runner, page.wait_for_timeout(250))
    assert len(errors) >= 1


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------


def _open_dialogs(runner, page, web_server):
    run(runner, page.goto(web_server.url("/dialogs.html")))


def test_alert_dialog_auto_dismissed_without_handler(runner, page, web_server) -> None:
    _open_dialogs(runner, page, web_server)
    run(runner, page.click("#alert"))
    run(runner, page.wait_for_timeout(150))
    assert run(runner, page.text_content("#out")) == "none"


def test_dialog_accept_alert_confirm_prompt_with_handler(runner, page, web_server) -> None:
    _open_dialogs(runner, page, web_server)
    seen: list[tuple[str, str, str]] = []

    async def on_dialog(dialog: Dialog) -> None:
        assert isinstance(dialog, Dialog)
        seen.append((dialog.type, dialog.message, dialog.default_prompt))
        if dialog.type == "prompt":
            await dialog.accept("Bob")
        else:
            await dialog.accept()
        assert dialog.handled is True

    page.on("dialog", on_dialog)
    run(runner, page.click("#alert"))
    run(runner, page.wait_for_timeout(150))
    run(runner, page.click("#confirm"))
    run(runner, page.wait_for_timeout(150))
    assert run(runner, page.text_content("#out")) == "true"
    run(runner, page.click("#prompt"))
    run(runner, page.wait_for_timeout(150))
    assert run(runner, page.text_content("#out")) == "Bob"
    assert seen == [
        ("alert", "Hello alert", ""),
        ("confirm", "Are you sure?", ""),
        ("prompt", "Your name?", "Default"),
    ]
    page.off("dialog", on_dialog)


def test_dialog_dismiss(runner, page, web_server) -> None:
    _open_dialogs(runner, page, web_server)
    seen: list[Dialog] = []

    async def on_dialog(dialog: Dialog) -> None:
        seen.append(dialog)
        assert "Dialog" in repr(dialog)
        await dialog.dismiss()

    page.on("dialog", on_dialog)
    run(runner, page.click("#confirm"))
    run(runner, page.wait_for_timeout(150))
    assert run(runner, page.text_content("#out")) == "false"
    assert seen[0].handled is True
    assert seen[0].message == "Are you sure?"


def test_dialog_handler_not_handling_falls_back_to_dismiss(runner, page, web_server) -> None:
    _open_dialogs(runner, page, web_server)
    seen: list[Dialog] = []
    page.on("dialog", lambda dialog: seen.append(dialog))
    run(runner, page.click("#confirm"))
    run(runner, page.wait_for_timeout(150))
    assert run(runner, page.text_content("#out")) == "false"
    assert seen[0].handled is True


def test_dialog_handler_exception_falls_back_to_dismiss(runner, page, web_server) -> None:
    _open_dialogs(runner, page, web_server)

    def broken(dialog: Dialog) -> None:
        raise RuntimeError("handler failed")

    page.on("dialog", broken)
    run(runner, page.click("#confirm"))
    run(runner, page.wait_for_timeout(150))
    assert run(runner, page.text_content("#out")) == "false"


def test_dialog_double_handle_is_idempotent(runner, page, web_server) -> None:
    _open_dialogs(runner, page, web_server)
    seen: list[Dialog] = []

    async def on_dialog(dialog: Dialog) -> None:
        seen.append(dialog)
        await dialog.accept()
        await dialog.accept()  # second call is a no-op
        await dialog.dismiss()  # also a no-op

    page.on("dialog", on_dialog)
    run(runner, page.click("#alert"))
    run(runner, page.wait_for_timeout(150))
    assert seen[0].handled is True


def test_dialog_prompt_text_only_allowed_for_prompt(runner, page, web_server) -> None:
    _open_dialogs(runner, page, web_server)

    async def on_dialog(dialog: Dialog) -> None:
        with pytest.raises(RWeblyError):
            await dialog.accept("nope")
        await dialog.accept()

    page.on("dialog", on_dialog)
    run(runner, page.click("#confirm"))
    run(runner, page.wait_for_timeout(150))
    assert run(runner, page.text_content("#out")) == "true"


# ---------------------------------------------------------------------------
# Raw CDP events through Page.on
# ---------------------------------------------------------------------------


def test_raw_cdp_events_and_wildcard(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    requests: list[dict] = []
    wildcard: list[str] = []

    def on_request(params: dict) -> None:
        requests.append(params)

    def on_any(params: dict) -> None:
        wildcard.append("hit")

    page.on("Network.requestWillBeSent", on_request)
    page.on("*", on_any)
    run(runner, page.goto(web_server.url("/page2.html")))
    run(runner, page.wait_for_timeout(100))
    urls = [item.get("request", {}).get("url", "") for item in requests]
    assert any(url.endswith("/page2.html") for url in urls)
    assert wildcard
    page.off("*", on_any)
    page.off("Network.requestWillBeSent", on_request)


def test_response_status_recorded_for_navigation(runner, page, web_server) -> None:
    result = run(runner, page.goto(web_server.url("/status/404")))
    assert result.status == 404
    assert "404" in run(runner, page.title())
