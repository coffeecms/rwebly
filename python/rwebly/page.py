"""Async CDP Page: navigation, evaluation, DOM actions, screenshots, PDFs and network state."""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import logging
import math
import os
import time
import urllib.parse
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._utils import UNSET, ensure_timeout, headers_to_dict, normalize_viewport
from .cdp import CDPConnection, CDPEvent, EventContext
from .element import ElementHandle, Locator, _exception_message, _parse_unserializable, is_function_expression
from .errors import (
    CDPError,
    CDPTimeoutError,
    ConnectionClosedError,
    ElementNotFoundError,
    ElementNotVisibleError,
    JavaScriptError,
    NavigationError,
    PageClosedError,
    RWeblyError,
    SelectorError,
    StaleElementError,
    WaitTimeoutError,
)

if TYPE_CHECKING:  # pragma: no cover
    from .browser import Browser, BrowserContext

__all__ = [
    "ConsoleMessage",
    "Dialog",
    "NavigationResult",
    "Page",
    "PageError",
]

logger = logging.getLogger("rwebly.page")

_WAIT_UNTIL = {"load", "domcontentloaded", "networkidle", "commit", "none"}
_LOAD_STATES = {"load", "domcontentloaded", "networkidle"}
_PAPER_SIZES = {
    "A3": (11.7, 16.5),
    "A4": (8.27, 11.7),
    "A5": (5.83, 8.27),
    "Letter": (8.5, 11.0),
    "Legal": (8.5, 14.0),
    "Tabloid": (11.0, 17.0),
}


@dataclass
class NavigationResult:
    """Result of :meth:`Page.goto`, :meth:`reload`, history navigation or :meth:`set_content`."""

    url: str
    frame_id: str
    loader_id: str
    status: int | None = None
    error_text: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_text is None and (self.status is None or self.status < 400)


@dataclass
class ConsoleMessage:
    type: str
    text: str
    args: list[Any] = field(default_factory=list)
    url: str | None = None
    line_number: int | None = None


@dataclass
class PageError:
    message: str
    stack: str | None = None
    url: str | None = None
    line_number: int | None = None


class Dialog:
    """A JavaScript dialog (alert / confirm / prompt / beforeunload)."""

    __slots__ = ("page", "type", "message", "default_prompt", "url", "frame_id", "_handled")

    def __init__(
        self,
        page: "Page",
        *,
        type: str,
        message: str,
        default_prompt: str,
        url: str,
        frame_id: str | None,
    ) -> None:
        self.page = page
        self.type = type
        self.message = message
        self.default_prompt = default_prompt
        self.url = url
        self.frame_id = frame_id
        self._handled = False

    @property
    def handled(self) -> bool:
        return self._handled

    async def accept(self, prompt_text: str | None = None) -> None:
        if self._handled:
            return
        params: dict[str, Any] = {"accept": True}
        if prompt_text is not None:
            if self.type != "prompt":
                raise RWeblyError("prompt_text is only valid for prompt dialogs")
            params["promptText"] = str(prompt_text)
        await self.page._send("Page.handleJavaScriptDialog", params, timeout=10.0)
        self._handled = True

    async def dismiss(self) -> None:
        if self._handled:
            return
        await self.page._send("Page.handleJavaScriptDialog", {"accept": False}, timeout=10.0)
        self._handled = True

    def __repr__(self) -> str:
        return f"<Dialog type={self.type!r} message={self.message!r}>"


class Page:
    """A single Chromium page driven directly over the Chrome DevTools Protocol."""

    def __init__(
        self,
        browser: "Browser",
        connection: CDPConnection,
        target_id: str,
        session_id: str,
        context: "BrowserContext",
        *,
        options: Mapping[str, Any] | None = None,
        command_timeout: float = 30.0,
        default_timeout: float = 30.0,
    ) -> None:
        self.browser = browser
        self.connection = connection
        self.target_id = target_id
        self.session_id = session_id
        self.context = context
        self.command_timeout = float(command_timeout)
        self.default_timeout = float(default_timeout)
        self._options: dict[str, Any] = dict(options or {})
        self._closed = False
        self._main_frame_id: str | None = None
        self._main_frame_loader_id: str | None = None
        self._url = "about:blank"
        self._viewport: dict[str, Any] | None = None
        self._user_agent: str | None = None
        self._user_agent_platform: str | None = None
        self._accept_language: str | None = None
        self._locale: str | None = None
        self._timezone: str | None = None
        self._extra_headers: dict[str, str] = {}

        self._handlers: dict[str, list[Any]] = {}
        self._inflight: set[str] = set()
        self._last_network_activity = time.monotonic()
        self._responses: dict[str, dict[str, Any]] = {}
        self._document_responses: dict[str, dict[str, Any]] = {}
        self.console_messages: deque[ConsoleMessage] = deque(maxlen=500)
        self.page_errors: deque[PageError] = deque(maxlen=200)
        self._dialog_tasks: set[asyncio.Task[Any]] = set()
        self._registered = True
        self.connection.add_handler(self._on_event)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def url(self) -> str:
        """Last known main-frame URL (updated from navigation events)."""
        return self._url

    @property
    def main_frame_id(self) -> str | None:
        return self._main_frame_id

    @property
    def viewport(self) -> dict[str, Any] | None:
        return dict(self._viewport) if self._viewport is not None else None

    def __repr__(self) -> str:
        return f"<Page url={self._url!r} target_id={self.target_id!r} closed={self._closed}>"

    async def _initialize(self) -> None:
        await self._send("Page.enable")
        await self._send("Page.setLifecycleEventsEnabled", {"enabled": True})
        await self._send("Runtime.enable")
        await self._send("Network.enable")
        frame_tree = await self._send("Page.getFrameTree")
        frame = frame_tree.get("frameTree", {}).get("frame", {})
        self._main_frame_id = frame.get("id")
        self._url = frame.get("url") or "about:blank"
        self._main_frame_loader_id = frame.get("loaderId")
        await self._apply_options(self._options)

    async def _apply_options(self, options: Mapping[str, Any]) -> None:
        viewport = options.get("viewport", UNSET)
        if viewport is not UNSET:
            if viewport is None:
                await self.set_viewport(None)
            else:
                await self.set_viewport(viewport)
        user_agent = options.get("user_agent")
        locale = options.get("locale")
        if user_agent is not None or locale is not None:
            await self.set_user_agent(user_agent, accept_language=locale)
        if locale is not None:
            await self.set_locale(locale)
        timezone = options.get("timezone")
        if timezone is not None:
            await self.set_timezone(timezone)
        extra_headers = options.get("extra_headers")
        if extra_headers:
            await self.set_extra_headers(extra_headers)

    def _ensure_open(self) -> None:
        if self._closed:
            raise PageClosedError("page is closed")
        if self.browser.closed:
            raise PageClosedError("browser is closed")

    async def _send(self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        self._ensure_open()
        effective = self.command_timeout if timeout is None else float(timeout)
        return await self.connection.send(method, params, session_id=self.session_id, timeout=effective)

    def _mark_closed(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._registered:
            self.connection.remove_handler(self._on_event)
            self._registered = False
        for task in list(self._dialog_tasks):
            task.cancel()
        self._dialog_tasks.clear()

    async def close(self) -> None:
        """Close this page (its target) without closing the browser."""
        if self._closed:
            return
        self._closed = True
        if self._registered:
            self.connection.remove_handler(self._on_event)
            self._registered = False
        for task in list(self._dialog_tasks):
            task.cancel()
        self._dialog_tasks.clear()
        try:
            if not self.browser.closed:
                await self.browser._send("Target.closeTarget", {"targetId": self.target_id}, timeout=5.0)
        except (CDPError, ConnectionClosedError, CDPTimeoutError):
            pass
        finally:
            self.browser._page_closed(self)

    async def __aenter__(self) -> "Page":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    # ------------------------------------------------------------------
    # Event pump
    # ------------------------------------------------------------------

    def _on_event(self, event: CDPEvent) -> None:
        if event.session_id != self.session_id or self._closed:
            return
        method = event.method
        params = event.params
        if method == "Page.frameNavigated":
            frame = params.get("frame", {})
            if not frame.get("parentId"):
                self._main_frame_id = frame.get("id") or self._main_frame_id
                self._url = frame.get("url") or self._url
                self._main_frame_loader_id = frame.get("loaderId") or frame.get("id")
        elif method == "Page.navigatedWithinDocument":
            if params.get("frameId") == self._main_frame_id:
                self._url = params.get("url") or self._url
        elif method == "Page.javascriptDialogOpening":
            task = asyncio.ensure_future(self._handle_dialog(params))
            self._dialog_tasks.add(task)
            task.add_done_callback(self._dialog_tasks.discard)
        elif method == "Network.requestWillBeSent":
            request_id = params.get("requestId")
            if request_id:
                self._inflight.add(request_id)
                request = params.get("request", {})
                self._responses[request_id] = {
                    "url": request.get("url"),
                    "method": request.get("method"),
                    "type": params.get("type"),
                    "requestId": request_id,
                    "status": None,
                }
            self._last_network_activity = time.monotonic()
        elif method == "Network.responseReceived":
            request_id = params.get("requestId")
            response = params.get("response", {})
            if request_id:
                record = self._responses.setdefault(request_id, {"requestId": request_id})
                record["status"] = response.get("status")
                record["url"] = response.get("url", record.get("url"))
                record["type"] = params.get("type", record.get("type"))
                if params.get("type") == "Document":
                    frame_id = params.get("frameId")
                    if frame_id:
                        self._document_responses[frame_id] = {
                            "url": response.get("url"),
                            "status": response.get("status"),
                            "mimeType": response.get("mimeType"),
                        }
            self._last_network_activity = time.monotonic()
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            request_id = params.get("requestId")
            if request_id:
                self._inflight.discard(request_id)
                self._responses.pop(request_id, None)
            self._last_network_activity = time.monotonic()
        elif method == "Runtime.consoleAPICalled":
            self._record_console(params)
        elif method == "Runtime.exceptionThrown":
            self._record_page_error(params)

        handlers = list(self._handlers.get(method, ())) + list(self._handlers.get("*", ()))
        if handlers:
            for handler in handlers:
                self._invoke_handler(handler, params)

    def _invoke_handler(self, handler: Any, payload: Any) -> None:
        try:
            result = handler(payload)
            if inspect.isawaitable(result):
                task = asyncio.ensure_future(result)
                self._dialog_tasks.add(task)
                task.add_done_callback(self._dialog_tasks.discard)
        except Exception:  # pragma: no cover - user handler error must not break event pump
            logger.exception("page event handler failed")

    def _record_console(self, params: dict[str, Any]) -> None:
        args: list[Any] = []
        for item in params.get("args", []) or []:
            if not isinstance(item, dict):
                continue
            if "value" in item:
                args.append(item["value"])
            elif "unserializableValue" in item:
                args.append(_parse_unserializable(str(item["unserializableValue"])))
            elif item.get("description") is not None:
                args.append(item["description"])
            else:
                args.append(item.get("type"))
        text = " ".join("" if value is None else str(value) for value in args)
        stack = params.get("stackTrace", {}) or {}
        frames = stack.get("callFrames") or []
        url = frames[0].get("url") if frames else None
        line = frames[0].get("lineNumber") if frames else None
        message = ConsoleMessage(type=str(params.get("type", "log")), text=text, args=args, url=url, line_number=line)
        self.console_messages.append(message)
        for handler in list(self._handlers.get("console", ())):
            self._invoke_handler(handler, message)

    def _record_page_error(self, params: dict[str, Any]) -> None:
        details = params.get("exceptionDetails", {}) or {}
        exception = details.get("exception", {}) or {}
        message = exception.get("description") or details.get("text") or "page error"
        stack = None
        if isinstance(exception, dict):
            stack = exception.get("description")
        error = PageError(
            message=str(message),
            stack=stack,
            url=details.get("url"),
            line_number=details.get("lineNumber"),
        )
        self.page_errors.append(error)
        for handler in list(self._handlers.get("pageerror", ())):
            self._invoke_handler(handler, error)

    async def _handle_dialog(self, params: dict[str, Any]) -> None:
        dialog = Dialog(
            self,
            type=str(params.get("type", "alert")),
            message=str(params.get("message", "")),
            default_prompt=str(params.get("defaultPrompt", "")),
            url=str(params.get("url", "")),
            frame_id=params.get("frameId"),
        )
        handlers = list(self._handlers.get("dialog", ()))
        if not handlers:
            try:
                await dialog.dismiss()
            except Exception:  # pragma: no cover - page may be gone
                pass
            return
        for handler in handlers:
            try:
                result = handler(dialog)
                if inspect.isawaitable(result):
                    await result
            except Exception:  # pragma: no cover - user dialog handler errors are logged
                logger.exception("dialog handler failed")
        if not dialog.handled and not self._closed:
            try:
                await dialog.dismiss()
            except Exception:  # pragma: no cover
                pass

    # ------------------------------------------------------------------
    # Event subscriptions
    # ------------------------------------------------------------------

    def on(self, event: str, handler: Any) -> None:
        """Register a page event handler.

        Convenience events: ``"dialog"``, ``"console"``, ``"pageerror"``.
        Any raw CDP method name (for example ``"Network.requestWillBeSent"``)
        is also accepted and receives the raw params dictionary.
        """
        if not isinstance(event, str) or not event:
            raise ValueError("event must be a non-empty string")
        if not callable(handler):
            raise TypeError("handler must be callable")
        self._handlers.setdefault(event, []).append(handler)

    def off(self, event: str, handler: Any) -> None:
        items = self._handlers.get(event)
        if not items:
            return
        try:
            items.remove(handler)
        except ValueError:
            return
        if not items:
            self._handlers.pop(event, None)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def _load_waiter(self, wait_until: str, timeout: float) -> EventContext | None:
        if wait_until == "none":
            return None
        if wait_until == "load":
            return self.connection.expect_event("Page.loadEventFired", session_id=self.session_id, timeout=timeout)
        if wait_until == "domcontentloaded":
            return self.connection.expect_event("Page.domContentEventFired", session_id=self.session_id, timeout=timeout)
        if wait_until == "networkidle":
            return self.connection.expect_event(
                "Page.lifecycleEvent",
                session_id=self.session_id,
                predicate=lambda event: event.params.get("name") == "networkIdle",
                timeout=timeout,
            )
        if wait_until == "commit":
            return self.connection.expect_event(
                "Page.frameNavigated",
                session_id=self.session_id,
                predicate=lambda event: not event.params.get("frame", {}).get("parentId"),
                timeout=timeout,
            )
        raise ValueError(f"invalid wait_until value: {wait_until!r}")

    async def _await_waiter(self, waiter: EventContext | None, description: str) -> None:
        if waiter is None:
            return
        try:
            await waiter.wait()
        except CDPTimeoutError as exc:
            raise WaitTimeoutError(str(exc)) from exc

    def _navigation_result(self, result: Mapping[str, Any] | None = None) -> NavigationResult:
        result = result or {}
        frame_id = result.get("frameId") or self._main_frame_id or ""
        loader_id = result.get("loaderId") or self._main_frame_loader_id or ""
        doc = self._document_responses.get(self._main_frame_id or "") or {}
        status = doc.get("status")
        return NavigationResult(
            url=self._url,
            frame_id=str(frame_id),
            loader_id=str(loader_id),
            status=int(status) if isinstance(status, (int, float)) else None,
            error_text=result.get("errorText"),
        )

    async def goto(
        self,
        url: str,
        *,
        wait_until: str = "load",
        timeout: float | None = None,
        referrer: str | None = None,
        referrer_policy: str | None = None,
    ) -> NavigationResult:
        """Navigate the main frame to ``url`` and wait for ``wait_until``."""
        self._ensure_open()
        if not isinstance(url, str) or not url:
            raise ValueError("url must be a non-empty string")
        if wait_until not in _WAIT_UNTIL:
            raise ValueError(f"wait_until must be one of {sorted(_WAIT_UNTIL)}")
        scheme = urllib.parse.urlsplit(url).scheme.lower()
        if scheme in ("javascript", "vbscript"):
            raise NavigationError(f"refusing to navigate to {scheme}: URL; evaluate() runs JavaScript explicitly")
        effective = ensure_timeout(timeout, self.default_timeout)
        params: dict[str, Any] = {"url": url}
        if referrer is not None:
            params["referrer"] = referrer
        if referrer_policy is not None:
            params["referrerPolicy"] = referrer_policy
        last_error = ""
        # A freshly created tab can still be committing its initial about:blank
        # load; Chromium may report net::ERR_ABORTED for a navigation issued in
        # that window. Retry that transient result a couple of times.
        for attempt in range(3):
            self._document_responses.pop(self._main_frame_id or "", None)
            waiter = self._load_waiter(wait_until, effective)
            if waiter is None:
                try:
                    result = await self._send("Page.navigate", params, timeout=effective)
                except CDPTimeoutError as exc:
                    raise WaitTimeoutError(f"navigation to {url!r} did not start within {effective}s: {exc}") from exc
                error_text = result.get("errorText")
                if not error_text:
                    # With wait_until="none" the frameNavigated event may not have been
                    # dispatched yet; record the target URL the browser accepted.
                    self._url = url
                    return self._navigation_result(result)
            else:
                async with waiter:
                    try:
                        result = await self._send("Page.navigate", params, timeout=effective)
                    except CDPTimeoutError as exc:
                        raise WaitTimeoutError(f"navigation to {url!r} timed out after {effective}s: {exc}") from exc
                    error_text = result.get("errorText")
                    if not error_text:
                        await self._await_waiter(waiter, f"navigation to {url!r} ({wait_until})")
                        return self._navigation_result(result)
            last_error = str(error_text)
            if last_error != "net::ERR_ABORTED" or attempt == 2:
                break
            await asyncio.sleep(0.05)
        raise NavigationError(f"navigation to {url!r} failed: {last_error}")

    async def set_content(
        self,
        html: str,
        *,
        wait_until: str = "load",
        timeout: float | None = None,
    ) -> None:
        """Replace the main frame document using ``Page.setDocumentContent``."""
        self._ensure_open()
        if not isinstance(html, str):
            raise TypeError("html must be a string")
        if wait_until not in ("load", "domcontentloaded", "networkidle"):
            raise ValueError("wait_until must be 'load', 'domcontentloaded' or 'networkidle'")
        if self._main_frame_id is None:
            tree = await self._send("Page.getFrameTree")
            self._main_frame_id = tree.get("frameTree", {}).get("frame", {}).get("id")
        if not self._main_frame_id:
            raise RWeblyError("could not determine the main frame id")
        effective = ensure_timeout(timeout, self.default_timeout)
        waiter = self._load_waiter(wait_until, effective)
        async with waiter:
            await self._send(
                "Page.setDocumentContent",
                {"frameId": self._main_frame_id, "html": html},
                timeout=effective,
            )
            await self._await_waiter(waiter, "set_content")

    async def reload(
        self,
        *,
        wait_until: str = "load",
        timeout: float | None = None,
        ignore_cache: bool = False,
    ) -> NavigationResult:
        self._ensure_open()
        if wait_until not in _WAIT_UNTIL:
            raise ValueError(f"wait_until must be one of {sorted(_WAIT_UNTIL)}")
        effective = ensure_timeout(timeout, self.default_timeout)
        self._document_responses.pop(self._main_frame_id or "", None)
        waiter = self._load_waiter(wait_until, effective)
        if waiter is None:
            await self._send("Page.reload", {"ignoreCache": bool(ignore_cache)}, timeout=effective)
            return self._navigation_result()
        async with waiter:
            await self._send("Page.reload", {"ignoreCache": bool(ignore_cache)}, timeout=effective)
            await self._await_waiter(waiter, "reload")
        return self._navigation_result()

    async def _history_navigation(self, delta: int, timeout: float | None) -> NavigationResult | None:
        self._ensure_open()
        effective = ensure_timeout(timeout, self.default_timeout)
        history = await self._send("Page.getNavigationHistory")
        entries = history.get("entries", [])
        index = int(history.get("currentIndex", -1))
        target_index = index + delta
        if target_index < 0 or target_index >= len(entries):
            return None
        entry = entries[target_index]
        self._document_responses.pop(self._main_frame_id or "", None)
        main_frame = self._main_frame_id

        def _is_history_event(event: CDPEvent) -> bool:
            if event.method == "Page.frameNavigated":
                return not event.params.get("frame", {}).get("parentId")
            if event.method == "Page.navigatedWithinDocument":
                return event.params.get("frameId") == main_frame
            return False

        # History traversal may be a full document load or a same-document
        # (hash / pushState) entry; wait for either without touching page JS.
        commit = self.connection.expect_event(None, session_id=self.session_id, predicate=_is_history_event, timeout=effective)

        def _is_history_done(event: CDPEvent) -> bool:
            if event.method == "Page.navigatedWithinDocument":
                return event.params.get("frameId") == main_frame
            if event.method == "Page.frameStoppedLoading":
                return event.params.get("frameId") == main_frame
            return False

        done = self.connection.expect_event(None, session_id=self.session_id, predicate=_is_history_done, timeout=effective)
        async with commit, done:
            await self._send("Page.navigateToHistoryEntry", {"entryId": entry["id"]}, timeout=effective)
            try:
                event = await commit.wait()
            except CDPTimeoutError as exc:
                raise WaitTimeoutError(str(exc)) from exc
            try:
                await done.wait()
            except CDPTimeoutError:
                # BFCache restores usually emit frameStoppedLoading; if a browser
                # version does not, fall back to checking the ready state.
                if event.method == "Page.frameNavigated":
                    await self.wait_for_load_state("load", timeout=max(0.05, effective / 2))
        return self._navigation_result()

    async def go_back(self, *, timeout: float | None = None) -> NavigationResult | None:
        return await self._history_navigation(-1, timeout)

    async def go_forward(self, *, timeout: float | None = None) -> NavigationResult | None:
        return await self._history_navigation(1, timeout)

    # ------------------------------------------------------------------
    # Wait helpers
    # ------------------------------------------------------------------

    async def wait_for_timeout(self, milliseconds: float) -> None:
        self._ensure_open()
        if milliseconds < 0:
            raise ValueError("milliseconds must be >= 0")
        await asyncio.sleep(float(milliseconds) / 1000.0)

    async def wait_for_network_idle(self, *, timeout: float | None = None, idle_ms: float = 500.0) -> None:
        self._ensure_open()
        effective = ensure_timeout(timeout, self.default_timeout)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + effective
        idle_seconds = float(idle_ms) / 1000.0
        while True:
            remaining = deadline - loop.time()
            if not self._inflight and (time.monotonic() - self._last_network_activity) >= idle_seconds:
                return
            if remaining <= 0:
                raise WaitTimeoutError(f"network did not become idle within {effective}s")
            await asyncio.sleep(min(0.05, remaining))

    async def wait_for_load_state(self, state: str = "load", *, timeout: float | None = None) -> None:
        self._ensure_open()
        if state not in _LOAD_STATES:
            raise ValueError(f"state must be one of {sorted(_LOAD_STATES)}")
        effective = ensure_timeout(timeout, self.default_timeout)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + effective
        if state in ("load", "domcontentloaded"):
            while True:
                try:
                    ready = await self.evaluate("document.readyState", timeout=min(5.0, max(0.5, deadline - loop.time())))
                except PageClosedError:
                    raise
                if state == "load" and ready == "complete":
                    return
                if state == "domcontentloaded" and ready in ("interactive", "complete"):
                    return
                if loop.time() >= deadline:
                    raise WaitTimeoutError(f"load state {state!r} not reached within {effective}s (readyState={ready!r})")
                await asyncio.sleep(0.05)
        # networkidle
        await self.wait_for_load_state("load", timeout=max(0.01, deadline - loop.time()))
        await self.wait_for_network_idle(timeout=max(0.01, deadline - loop.time()))

    async def wait_for_function(
        self,
        expression: str,
        arg: Any = UNSET,
        *,
        timeout: float | None = None,
        polling: float = 0.05,
    ) -> Any:
        self._ensure_open()
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("expression must be a non-empty string")
        if polling <= 0:
            raise ValueError("polling must be positive (seconds)")
        effective = ensure_timeout(timeout, self.default_timeout)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + effective
        last_value: Any = None
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise WaitTimeoutError(f"wait_for_function timed out after {effective}s")
            last_value = await self.evaluate(expression, arg, timeout=min(self.command_timeout, max(0.5, remaining)))
            if last_value:
                return last_value
            await asyncio.sleep(min(float(polling), max(0.0, deadline - loop.time())))

    async def wait_for_url(self, url: str, *, timeout: float | None = None, wait_until: str = "load") -> None:
        import fnmatch

        self._ensure_open()
        if not isinstance(url, str):
            raise TypeError("url must be a string")
        effective = ensure_timeout(timeout, self.default_timeout)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + effective
        while not fnmatch.fnmatch(self._url, url):
            if loop.time() >= deadline:
                raise WaitTimeoutError(f"URL did not match {url!r} within {effective}s (current {self._url!r})")
            await asyncio.sleep(0.05)
        if wait_until != "commit":
            await self.wait_for_load_state(wait_until, timeout=max(0.01, deadline - loop.time()))

    def expect_navigation(self, *, wait_until: str = "load", timeout: float | None = None) -> EventContext:
        """Return an event context that completes when the next navigation loads.

        Usage::

            async with page.expect_navigation() as navigation:
                await page.click("#link")
                await navigation
        """
        if wait_until not in _WAIT_UNTIL or wait_until == "none":
            raise ValueError("wait_until must be 'load', 'domcontentloaded', 'networkidle' or 'commit'")
        waiter = self._load_waiter(wait_until, ensure_timeout(timeout, self.default_timeout))
        assert waiter is not None
        return waiter

    async def wait_for_selector(
        self,
        selector: str,
        *,
        state: str = "visible",
        timeout: float | None = None,
    ) -> ElementHandle | None:
        self._ensure_open()
        if state not in ("attached", "visible", "hidden", "detached"):
            raise ValueError("state must be 'attached', 'visible', 'hidden' or 'detached'")
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("selector must be a non-empty string")
        effective = ensure_timeout(timeout, self.default_timeout)
        if state in ("attached", "visible"):
            return await Locator(self, selector)._handle(timeout=effective, state=state)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + effective
        while True:
            handle = await self.query_selector(selector)
            if handle is None:
                if state == "detached":
                    return None
            elif state == "hidden":
                if not await handle.is_visible():
                    return None
            if loop.time() >= deadline:
                raise WaitTimeoutError(f"selector {selector!r} did not become {state} within {effective}s")
            await asyncio.sleep(0.05)

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------

    async def evaluate(
        self,
        expression: str,
        arg: Any = UNSET,
        *,
        await_promise: bool = True,
        return_by_value: bool = True,
        timeout: float | None = None,
        user_gesture: bool = False,
    ) -> Any:
        """Evaluate a JavaScript expression or function expression in the page.

        ``"document.title"`` is evaluated as an expression; ``"() => document.title"``
        (or ``"function() { ... }"``) is called as a function, optionally with
        ``arg`` serialized to JSON.  RWebly only executes what the caller asks for
        here — evaluation is never used automatically during page creation.
        """
        self._ensure_open()
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("expression must be a non-empty string")
        if is_function_expression(expression):
            if arg is UNSET:
                call = f"({expression})()"
            else:
                serialized = json.dumps(arg, ensure_ascii=False, separators=(",", ":"))
                call = f"({expression})({serialized})"
        else:
            if arg is not UNSET:
                raise ValueError("arg can only be used when expression is a function expression")
            call = expression
        response = await self._send(
            "Runtime.evaluate",
            {
                "expression": call,
                "returnByValue": bool(return_by_value),
                "awaitPromise": bool(await_promise),
                "userGesture": bool(user_gesture),
                "includeCommandLineAPI": False,
            },
            timeout=self.command_timeout if timeout is None else timeout,
        )
        if "exceptionDetails" in response:
            details = response["exceptionDetails"]
            raise JavaScriptError(_exception_message(details), details)
        result = response.get("result", {})
        if not return_by_value:
            return result
        if "value" in result:
            return result["value"]
        if "unserializableValue" in result:
            return _parse_unserializable(str(result["unserializableValue"]))
        return None

    async def title(self) -> str:
        value = await self.evaluate("document.title")
        return "" if value is None else str(value)

    async def content(self) -> str:
        document = await self._send("DOM.getDocument", {"depth": 0})
        node_id = document.get("root", {}).get("nodeId")
        if node_id is None:
            return ""
        result = await self._send("DOM.getOuterHTML", {"nodeId": node_id})
        return str(result.get("outerHTML", ""))

    # ------------------------------------------------------------------
    # DOM queries & elements
    # ------------------------------------------------------------------

    async def _query_nodes(self, selector: str) -> list[int]:
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("selector must be a non-empty string")
        if selector.lstrip().startswith(">>"):
            raise SelectorError("pierce combinators are not supported; use a standard CSS selector")
        document = await self._send("DOM.getDocument", {"depth": 0})
        root_id = document.get("root", {}).get("nodeId")
        if root_id is None:
            return []
        try:
            result = await self._send("DOM.querySelectorAll", {"nodeId": root_id, "selector": selector})
        except CDPError as exc:
            # querySelectorAll on an existing document only fails for invalid selectors.
            raise SelectorError(f"invalid selector {selector!r}: {exc.message}") from exc
        return [int(node_id) for node_id in result.get("nodeIds", [])]

    async def _handle_from_node(self, node_id: int) -> ElementHandle:
        described = await self._send("DOM.describeNode", {"nodeId": node_id, "depth": 0})
        backend = described.get("node", {}).get("backendNodeId")
        if backend is None:
            raise StaleElementError("DOM node has no backendNodeId")
        return ElementHandle(self, int(backend), node_id)

    async def query_selector(self, selector: str) -> ElementHandle | None:
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError("selector must be a non-empty string")
        if selector.lstrip().startswith(">>"):
            raise SelectorError("pierce combinators are not supported; use a standard CSS selector")
        document = await self._send("DOM.getDocument", {"depth": 0})
        root_id = document.get("root", {}).get("nodeId")
        if root_id is None:
            return None
        try:
            result = await self._send("DOM.querySelector", {"nodeId": root_id, "selector": selector})
        except CDPError as exc:
            raise SelectorError(f"invalid selector {selector!r}: {exc.message}") from exc
        node_id = int(result.get("nodeId") or 0)
        if node_id == 0:
            return None
        return await self._handle_from_node(node_id)

    async def query_selector_all(self, selector: str) -> list[ElementHandle]:
        nodes = await self._query_nodes(selector)
        handles: list[ElementHandle] = []
        for node_id in nodes:
            try:
                handles.append(await self._handle_from_node(node_id))
            except StaleElementError:
                continue
        return handles

    def locator(self, selector: str) -> Locator:
        return Locator(self, selector)

    async def click(self, selector: str, **kwargs: Any) -> None:
        await self.locator(selector).click(**kwargs)

    async def dblclick(self, selector: str, **kwargs: Any) -> None:
        await self.locator(selector).dblclick(**kwargs)

    async def hover(self, selector: str, **kwargs: Any) -> None:
        await self.locator(selector).hover(**kwargs)

    async def fill(self, selector: str, value: str, **kwargs: Any) -> None:
        await self.locator(selector).fill(value, **kwargs)

    async def type(self, selector: str, text: str, **kwargs: Any) -> None:
        await self.locator(selector).type(text, **kwargs)

    async def press(self, selector: str, key: str, **kwargs: Any) -> None:
        await self.locator(selector).press(key, **kwargs)

    async def focus(self, selector: str, **kwargs: Any) -> None:
        await self.locator(selector).focus(**kwargs)

    async def text_content(self, selector: str, **kwargs: Any) -> str | None:
        return await self.locator(selector).text_content(**kwargs)

    async def inner_text(self, selector: str, **kwargs: Any) -> str:
        return await self.locator(selector).inner_text(**kwargs)

    async def inner_html(self, selector: str, **kwargs: Any) -> str:
        return await self.locator(selector).inner_html(**kwargs)

    async def outer_html(self, selector: str, **kwargs: Any) -> str:
        return await self.locator(selector).outer_html(**kwargs)

    async def get_attribute(self, selector: str, name: str, **kwargs: Any) -> str | None:
        return await self.locator(selector).get_attribute(name, **kwargs)

    async def input_value(self, selector: str, **kwargs: Any) -> str:
        return await self.locator(selector).input_value(**kwargs)

    async def select_option(self, selector: str, **kwargs: Any) -> list[str]:
        return await self.locator(selector).select_option(**kwargs)

    async def set_input_files(self, selector: str, files: Any, **kwargs: Any) -> None:
        await self.locator(selector).set_input_files(files, **kwargs)

    async def is_visible(self, selector: str) -> bool:
        return await self.locator(selector).is_visible()

    async def is_enabled(self, selector: str) -> bool:
        return await self.locator(selector).is_enabled()

    async def is_checked(self, selector: str) -> bool:
        return await self.locator(selector).is_checked()

    # ------------------------------------------------------------------
    # Keyboard helper used by ElementHandle.type
    # ------------------------------------------------------------------

    async def _type_text(self, text: str, *, delay: float = 0.0) -> None:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        for char in text:
            if char == "\n":
                key = "Enter"
                vk = 13
                code = "Enter"
                key_name = "Enter"
                text_value: str | None = "\r"
            elif char in (" ",):
                key_name, code, vk = " ", "Space", 32
                text_value = " "
            elif "a" <= char.lower() <= "z" and char.isascii():
                key_name, code, vk = char, f"Key{char.upper()}", ord(char.upper())
                text_value = char
            elif "0" <= char <= "9":
                key_name, code, vk = char, f"Digit{char}", ord(char)
                text_value = char
            elif char.isascii() and char.isprintable():
                punctuation = {
                    "`": ("Backquote", 192), "-": ("Minus", 189), "=": ("Equal", 187),
                    "[": ("BracketLeft", 219), "]": ("BracketRight", 221), "\\": ("Backslash", 220),
                    ";": ("Semicolon", 186), "'": ("Quote", 222), ",": ("Comma", 188),
                    ".": ("Period", 190), "/": ("Slash", 191),
                }
                if char in punctuation:
                    code, vk = punctuation[char]
                    key_name, text_value = char, char
                else:
                    code, vk = "", 0
                    key_name, text_value = char, char
            else:
                # Unicode / emoji: insert as text (equivalent to IME composition).
                await self._send("Input.insertText", {"text": char})
                if delay > 0:
                    await asyncio.sleep(delay)
                continue
            await self._send(
                "Input.dispatchKeyEvent",
                {
                    "type": "keyDown",
                    "key": key_name,
                    "code": code,
                    "windowsVirtualKeyCode": vk,
                    "nativeVirtualKeyCode": vk,
                    **({"text": text_value} if text_value is not None else {}),
                },
            )
            await self._send(
                "Input.dispatchKeyEvent",
                {
                    "type": "keyUp",
                    "key": key_name,
                    "code": code,
                    "windowsVirtualKeyCode": vk,
                    "nativeVirtualKeyCode": vk,
                },
            )
            if delay > 0:
                await asyncio.sleep(delay)

    # ------------------------------------------------------------------
    # Options during a session
    # ------------------------------------------------------------------

    async def set_viewport(
        self,
        width: Any,
        height: int | None = None,
        *,
        device_scale_factor: float = 1.0,
        mobile: bool = False,
        has_touch: bool = False,
    ) -> None:
        self._ensure_open()
        if width is None:
            await self._send("Emulation.clearDeviceMetricsOverride")
            await self._send("Emulation.setTouchEmulationEnabled", {"enabled": False})
            self._viewport = None
            return
        if height is None and isinstance(width, (tuple, list, Mapping)):
            normalized = normalize_viewport(width)
        else:
            normalized = normalize_viewport(
                {
                    "width": width,
                    "height": height,
                    "device_scale_factor": device_scale_factor,
                    "mobile": mobile,
                    "has_touch": has_touch,
                }
            )
        assert normalized is not None
        await self._send(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": normalized["width"],
                "height": normalized["height"],
                "deviceScaleFactor": normalized["device_scale_factor"],
                "mobile": normalized["mobile"],
            },
        )
        touch_enabled = bool(normalized["has_touch"] or normalized["mobile"])
        touch_params: dict[str, Any] = {"enabled": touch_enabled}
        if touch_enabled:
            touch_params["maxTouchPoints"] = 1
        await self._send("Emulation.setTouchEmulationEnabled", touch_params)
        self._viewport = normalized

    async def set_user_agent(
        self,
        user_agent: str | None,
        *,
        accept_language: str | None = None,
        platform: str | None = None,
    ) -> None:
        self._ensure_open()
        if user_agent is not None and (not isinstance(user_agent, str) or not user_agent):
            raise ValueError("user_agent must be a non-empty string or None")
        params: dict[str, Any] = {}
        if user_agent is not None:
            params["userAgent"] = user_agent
        if accept_language is not None:
            params["acceptLanguage"] = accept_language
        if platform is not None:
            params["platform"] = platform
        await self._send("Emulation.setUserAgentOverride", params)
        if user_agent is not None:
            self._user_agent = user_agent
        if platform is not None:
            self._user_agent_platform = platform
        if accept_language is not None:
            self._accept_language = accept_language

    async def set_extra_headers(self, headers: Mapping[str, Any] | None) -> None:
        self._ensure_open()
        normalized = headers_to_dict(headers)
        await self._send("Network.setExtraHTTPHeaders", {"headers": normalized})
        self._extra_headers = normalized

    async def set_timezone(self, timezone_id: str) -> None:
        self._ensure_open()
        if not isinstance(timezone_id, str) or not timezone_id:
            raise ValueError("timezone_id must be a non-empty IANA timezone name")
        await self._send("Emulation.setTimezoneOverride", {"timezoneId": timezone_id})
        self._timezone = timezone_id

    async def set_locale(self, locale: str) -> None:
        self._ensure_open()
        if not isinstance(locale, str) or not locale:
            raise ValueError("locale must be a non-empty locale string")
        await self._send("Emulation.setLocaleOverride", {"locale": locale})
        # Keep navigator.language in sync with the requested locale, preserving
        # any user-agent/platform override that is already active.
        ua_params: dict[str, Any] = {"acceptLanguage": locale}
        if self._user_agent is not None:
            ua_params["userAgent"] = self._user_agent
        if self._user_agent_platform is not None:
            ua_params["platform"] = self._user_agent_platform
        await self._send("Emulation.setUserAgentOverride", ua_params)
        self._locale = locale
        self._accept_language = locale

    async def bring_to_front(self) -> None:
        await self._send("Page.bringToFront")

    # ------------------------------------------------------------------
    # Cookies
    # ------------------------------------------------------------------

    async def cookies(self, urls: list[str] | None = None) -> list[dict[str, Any]]:
        self._ensure_open()
        if urls is not None:
            if not isinstance(urls, (list, tuple)) or not all(isinstance(item, str) for item in urls):
                raise TypeError("urls must be a list of URL strings or None")
            result = await self._send("Network.getCookies", {"urls": list(urls)})
            return list(result.get("cookies", []))
        context_id = self.context.id
        params = {"browserContextId": context_id} if context_id is not None else {}
        result = await self.connection.send("Storage.getCookies", params)
        return list(result.get("cookies", []))

    async def set_cookie(
        self,
        name: str,
        value: str,
        *,
        url: str | None = None,
        domain: str | None = None,
        path: str | None = None,
        secure: bool = False,
        http_only: bool = False,
        same_site: str | None = None,
        expires: float | None = None,
    ) -> None:
        self._ensure_open()
        if not isinstance(name, str) or not name:
            raise ValueError("cookie name must be a non-empty string")
        if not isinstance(value, str):
            raise TypeError("cookie value must be a string")
        if url is not None and domain is not None:
            raise ValueError("provide either url or domain, not both")
        if url is None and domain is None:
            raise ValueError("cookie requires either url or domain")
        params: dict[str, Any] = {"name": name, "value": value}
        if url is not None:
            params["url"] = url
        else:
            params["domain"] = domain
            params["path"] = path or "/"
        if path is not None and url is not None:
            params["path"] = path
        if secure:
            params["secure"] = True
        if http_only:
            params["httpOnly"] = True
        if same_site is not None:
            normalized = {"strict": "Strict", "lax": "Lax", "none": "None"}.get(str(same_site).lower())
            if normalized is None:
                raise ValueError("same_site must be 'Strict', 'Lax' or 'None'")
            params["sameSite"] = normalized
        if expires is not None:
            params["expires"] = float(expires)
        try:
            response = await self._send("Network.setCookie", params)
        except CDPError as exc:
            raise RWeblyError(f"could not set cookie: {exc.message}") from exc
        if response.get("success") is False:
            raise RWeblyError(f"browser rejected cookie {name!r}")

    async def add_cookies(self, cookies: list[Mapping[str, Any]]) -> None:
        if not isinstance(cookies, (list, tuple)):
            raise TypeError("cookies must be a list of mappings")
        for cookie in cookies:
            if not isinstance(cookie, Mapping):
                raise TypeError("each cookie must be a mapping")
            await self.set_cookie(
                cookie.get("name"),  # type: ignore[arg-type]
                cookie.get("value"),  # type: ignore[arg-type]
                url=cookie.get("url"),
                domain=cookie.get("domain"),
                path=cookie.get("path"),
                secure=bool(cookie.get("secure", False)),
                http_only=bool(cookie.get("httpOnly", cookie.get("http_only", False))),
                same_site=cookie.get("sameSite", cookie.get("same_site")),
                expires=cookie.get("expires"),
            )

    async def delete_cookies(
        self,
        name: str | None = None,
        *,
        url: str | None = None,
        domain: str | None = None,
        path: str | None = None,
    ) -> None:
        if url is not None and domain is not None:
            raise ValueError("provide either url or domain, not both")
        if url is None and domain is None:
            # CDP requires a scope. Default to the current page origin so the
            # common "delete cookie by name" call works without boilerplate.
            parsed = urllib.parse.urlsplit(self._url)
            if parsed.scheme in ("http", "https") and parsed.netloc:
                url = f"{parsed.scheme}://{parsed.netloc}/"
            else:
                raise ValueError(
                    "delete_cookies requires url or domain when the page is not on an http(s) URL"
                )
        params: dict[str, Any] = {}
        if name is not None:
            if not isinstance(name, str) or not name:
                raise ValueError("cookie name must be a non-empty string or None")
            params["name"] = name
        if url is not None:
            params["url"] = url
        if domain is not None:
            params["domain"] = domain
        if path is not None:
            params["path"] = path
        await self._send("Network.deleteCookies", params)

    async def clear_cookies(self) -> None:
        await self._send("Network.clearBrowserCookies")

    # ------------------------------------------------------------------
    # Screenshots & PDF
    # ------------------------------------------------------------------

    @staticmethod
    def _write_output(data: bytes, path: str | os.PathLike[str] | None) -> bytes:
        if path is not None:
            Path(path).write_bytes(data)
        return data

    async def screenshot(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        full_page: bool = False,
        format: str = "png",
        quality: int | None = None,
        clip: Mapping[str, float] | tuple[float, float, float, float] | None = None,
        timeout: float | None = None,
    ) -> bytes:
        """Capture a PNG/JPEG/WebP screenshot; returns raw bytes and optionally writes ``path``."""
        self._ensure_open()
        fmt = format.lower()
        if fmt == "jpg":
            fmt = "jpeg"
        if fmt not in ("png", "jpeg", "webp"):
            raise ValueError("format must be 'png', 'jpeg' or 'webp'")
        if quality is not None:
            if fmt == "png":
                raise ValueError("quality is only valid for jpeg/webp screenshots")
            if isinstance(quality, bool) or not isinstance(quality, int) or not 0 <= quality <= 100:
                raise ValueError("quality must be an integer between 0 and 100")
        params: dict[str, Any] = {"format": fmt, "fromSurface": True}
        if quality is not None:
            params["quality"] = quality
        if clip is not None:
            normalized_clip = self._normalize_clip(clip)
            params["clip"] = normalized_clip
            params["captureBeyondViewport"] = True
        if full_page:
            metrics = await self._send("Page.getLayoutMetrics")
            size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
            width = math.ceil(float(size.get("width", 0)))
            height = math.ceil(float(size.get("height", 0)))
            if width <= 0 or height <= 0:
                raise RWeblyError("cannot capture full page: document has no layout size")
            params["clip"] = {"x": 0, "y": 0, "width": width, "height": height, "scale": 1}
            params["captureBeyondViewport"] = True
        response = await self._send("Page.captureScreenshot", params, timeout=timeout)
        data = base64.b64decode(response["data"])
        return self._write_output(data, path)

    @staticmethod
    def _normalize_clip(clip: Mapping[str, float] | tuple[float, float, float, float]) -> dict[str, float]:
        if isinstance(clip, Mapping):
            try:
                x, y, width, height = clip["x"], clip["y"], clip["width"], clip["height"]
                scale = float(clip.get("scale", 1.0))
            except KeyError as exc:
                raise ValueError("clip mapping requires x, y, width and height") from exc
        elif isinstance(clip, (tuple, list)) and len(clip) == 4:
            x, y, width, height = clip
            scale = 1.0
        else:
            raise TypeError("clip must be a mapping or (x, y, width, height) tuple")
        values = {"x": float(x), "y": float(y), "width": float(width), "height": float(height), "scale": float(scale)}
        if values["width"] <= 0 or values["height"] <= 0 or values["scale"] <= 0:
            raise ValueError("clip width, height and scale must be positive")
        return values

    async def _screenshot_element(
        self,
        handle: ElementHandle,
        *,
        path: str | os.PathLike[str] | None = None,
        timeout: float | None = None,
    ) -> bytes:
        await handle.scroll_into_view_if_needed(timeout=timeout)
        box = await handle.bounding_box(timeout=timeout)
        if not box or box["width"] <= 0 or box["height"] <= 0:
            raise ElementNotVisibleError("element has no visible bounding box")
        response = await self._send(
            "Page.captureScreenshot",
            {
                "format": "png",
                "fromSurface": True,
                "captureBeyondViewport": True,
                "clip": {
                    "x": box["x"],
                    "y": box["y"],
                    "width": box["width"],
                    "height": box["height"],
                    "scale": 1,
                },
            },
            timeout=timeout,
        )
        data = base64.b64decode(response["data"])
        return self._write_output(data, path)

    async def pdf(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        format: str = "A4",
        landscape: bool = False,
        print_background: bool = True,
        scale: float = 1.0,
        margin: Mapping[str, float] | None = None,
        prefer_css_page_size: bool = False,
        timeout: float | None = None,
    ) -> bytes:
        """Print the page to PDF (Chromium headless). Returns bytes and optionally writes ``path``."""
        self._ensure_open()
        if format not in _PAPER_SIZES:
            raise ValueError(f"format must be one of {sorted(_PAPER_SIZES)}")
        if not 0.1 <= float(scale) <= 2.0:
            raise ValueError("scale must be between 0.1 and 2.0")
        margins = dict(margin or {})
        unknown = set(margins) - {"top", "bottom", "left", "right"}
        if unknown:
            raise ValueError(f"unknown margin keys: {sorted(unknown)}")
        paper_width, paper_height = _PAPER_SIZES[format]
        params: dict[str, Any] = {
            "landscape": bool(landscape),
            "printBackground": bool(print_background),
            "scale": float(scale),
            "paperWidth": paper_width,
            "paperHeight": paper_height,
            "marginTop": float(margins.get("top", 0.0)),
            "marginBottom": float(margins.get("bottom", 0.0)),
            "marginLeft": float(margins.get("left", 0.0)),
            "marginRight": float(margins.get("right", 0.0)),
            "preferCSSPageSize": bool(prefer_css_page_size),
        }
        response = await self._send("Page.printToPDF", params, timeout=timeout)
        data = base64.b64decode(response["data"])
        return self._write_output(data, path)
