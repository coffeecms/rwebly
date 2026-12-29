"""Asyncio Chrome DevTools Protocol connection over a direct WebSocket.

This module is framework-free: it depends only on the standard library and
the lightweight ``websockets`` package.  Every CDP command is a JSON object
with a monotonically increasing ``id``; responses resolve the matching future
while events are buffered and dispatched to waiters and callbacks.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from ._utils import compact_json, ensure_timeout
from .errors import CDPError, CDPTimeoutError, ConnectionClosedError

try:  # websockets >= 13
    from websockets.asyncio.client import connect as _ws_connect
except ImportError:  # pragma: no cover - websockets 12 fallback
    from websockets import connect as _ws_connect  # type: ignore[no-redef]

from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

__all__ = ["CDPConnection", "CDPEvent"]

logger = logging.getLogger("rwebly.cdp")


@dataclass(frozen=True)
class CDPEvent:
    """An event pushed by the browser (``method`` + ``params``)."""

    method: str
    params: dict[str, Any] = field(default_factory=dict)
    session_id: str | None = None


class _EventWaiter:
    __slots__ = ("method", "session_id", "predicate", "future")

    def __init__(
        self,
        method: str | None,
        session_id: str | None,
        predicate: Callable[[CDPEvent], bool] | None,
        future: asyncio.Future[CDPEvent],
    ) -> None:
        self.method = method
        self.session_id = session_id
        self.predicate = predicate
        self.future = future

    def matches(self, event: CDPEvent) -> bool:
        if self.method is not None and self.method != event.method:
            return False
        if self.session_id is not None and self.session_id != event.session_id:
            return False
        if self.predicate is not None:
            try:
                return bool(self.predicate(event))
            except Exception:  # pragma: no cover - defensive against user predicates
                logger.exception("event predicate raised")
                return False
        return True


class EventContext:
    """Async context manager that registers an event waiter *before* an action."""

    __slots__ = ("_connection", "_waiter", "_timeout", "future", "_spec")

    def __init__(
        self,
        connection: "CDPConnection",
        method: str | None,
        session_id: str | None,
        predicate: Callable[[CDPEvent], bool] | None,
        timeout: float,
    ) -> None:
        self._connection = connection
        self._waiter: _EventWaiter | None = None
        self._timeout = timeout
        self.future: asyncio.Future[CDPEvent] | None = None
        self._spec = (method, session_id, predicate)

    async def __aenter__(self) -> "EventContext":
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[CDPEvent] = loop.create_future()
        method, session_id, predicate = self._spec
        waiter = _EventWaiter(method, session_id, predicate, fut)
        self._connection._add_waiter(waiter)
        self._waiter = waiter
        self.future = fut
        return self

    def __await__(self) -> Any:
        return self.wait().__await__()

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._waiter is not None:
            self._connection._remove_waiter(self._waiter)
        if self.future is not None and not self.future.done():
            self.future.cancel()

    async def wait(self) -> CDPEvent:
        """Await the event with the configured timeout."""
        if self.future is None:
            raise RuntimeError("event context has not been entered")
        try:
            return await asyncio.wait_for(self.future, timeout=self._timeout)
        except asyncio.TimeoutError as exc:
            method = self._spec[0] or "*"
            raise CDPTimeoutError(
                f"timed out after {self._timeout}s waiting for CDP event {method!r}"
            ) from exc


class CDPConnection:
    """A direct, full-duplex Chrome DevTools Protocol WebSocket connection."""

    def __init__(
        self,
        websocket: Any,
        url: str,
        *,
        default_timeout: float = 30.0,
        event_backlog_size: int = 512,
    ) -> None:
        self._ws = websocket
        self.url = url
        self.default_timeout = float(default_timeout)
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._waiters: list[_EventWaiter] = []
        self._handlers: list[Callable[[CDPEvent], Any]] = []
        self._listeners: dict[str, list[Callable[..., Any]]] = {}
        self._backlog: deque[CDPEvent] = deque(maxlen=event_backlog_size)
        self._send_lock = asyncio.Lock()
        self._closed = False
        self._close_reason: str | None = None
        self._recv_task: asyncio.Task[None] | None = None
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self.commands_sent = 0
        self.events_received = 0

    # ------------------------------------------------------------------
    # Construction / lifecycle
    # ------------------------------------------------------------------

    @classmethod
    async def connect(
        cls,
        url: str,
        *,
        timeout: float = 15.0,
        default_timeout: float = 30.0,
        max_size: int | None = None,
        ping_interval: float | None = 20.0,
        ping_timeout: float | None = 20.0,
        event_backlog_size: int = 512,
    ) -> "CDPConnection":
        """Open a WebSocket connection to a CDP endpoint."""
        if not isinstance(url, str) or not url.startswith(("ws://", "wss://")):
            raise ValueError("CDP WebSocket URL must start with ws:// or wss://")
        try:
            ws = await _ws_connect(
                url,
                open_timeout=ensure_timeout(timeout, 15.0),
                close_timeout=2.0,
                max_size=max_size,
                ping_interval=ping_interval,
                ping_timeout=ping_timeout,
            )
        except (OSError, asyncio.TimeoutError, InvalidURI, InvalidHandshake, ConnectionClosed) as exc:
            raise ConnectionClosedError(f"failed to connect to CDP endpoint {url}: {exc}") from exc
        connection = cls(ws, url, default_timeout=default_timeout, event_backlog_size=event_backlog_size)
        connection._recv_task = asyncio.create_task(connection._recv_loop(), name="rwebly-cdp-recv")
        return connection

    @property
    def connected(self) -> bool:
        return not self._closed

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def close_reason(self) -> str | None:
        return self._close_reason

    async def __aenter__(self) -> "CDPConnection":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the WebSocket and fail every pending command or waiter."""
        if self._closed:
            return
        try:
            await asyncio.wait_for(self._ws.close(), timeout=2.0)
        except Exception:  # pragma: no cover - best effort on shutdown
            pass
        task = self._recv_task
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._finish_close("connection closed locally")

    # ------------------------------------------------------------------
    # Sending commands
    # ------------------------------------------------------------------

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send a CDP command and return its ``result`` dictionary."""
        if not isinstance(method, str) or not method:
            raise ValueError("method must be a non-empty string")
        if self._closed:
            raise ConnectionClosedError(self._close_reason or "connection is closed")
        loop = asyncio.get_running_loop()
        self._next_id += 1
        command_id = self._next_id
        payload: dict[str, Any] = {"id": command_id, "method": method}
        if params:
            payload["params"] = params
        if session_id is not None:
            payload["sessionId"] = session_id
        data = compact_json(payload)
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[command_id] = future
        try:
            async with self._send_lock:
                if self._closed:
                    raise ConnectionClosedError(self._close_reason or "connection is closed")
                await self._ws.send(data)
                self.commands_sent += 1
        except ConnectionClosed as exc:
            self._pending.pop(command_id, None)
            raise ConnectionClosedError(f"connection closed while sending {method}: {exc}") from exc
        except Exception:
            self._pending.pop(command_id, None)
            raise

        wait_for = ensure_timeout(timeout, self.default_timeout)
        try:
            response = await asyncio.wait_for(future, timeout=wait_for)
        except asyncio.TimeoutError as exc:
            raise CDPTimeoutError(
                f"CDP command {method!r} timed out after {wait_for}s"
            ) from exc
        finally:
            self._pending.pop(command_id, None)

        error = response.get("error")
        if error is not None:
            raise CDPError(
                method,
                error.get("code"),
                error.get("message", "unknown CDP error"),
                error.get("data"),
            )
        result = response.get("result")
        return result if isinstance(result, dict) else {}

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def expect_event(
        self,
        method: str | None = None,
        *,
        session_id: str | None = None,
        predicate: Callable[[CDPEvent], bool] | None = None,
        timeout: float | None = None,
    ) -> EventContext:
        """Register an event waiter before triggering the action that emits it."""
        return EventContext(self, method, session_id, predicate, ensure_timeout(timeout, self.default_timeout))

    async def wait_for_event(
        self,
        method: str | None = None,
        *,
        session_id: str | None = None,
        predicate: Callable[[CDPEvent], bool] | None = None,
        timeout: float | None = None,
        use_backlog: bool = True,
    ) -> CDPEvent:
        """Wait for the next matching event, optionally consuming buffered events."""
        wait_for = ensure_timeout(timeout, self.default_timeout)
        if use_backlog:
            for event in list(self._backlog):
                if (method is None or event.method == method) and (
                    session_id is None or event.session_id == session_id
                ):
                    if predicate is None or predicate(event):
                        self._backlog.remove(event)
                        return event
        if self._closed:
            raise ConnectionClosedError(self._close_reason or "connection is closed")
        loop = asyncio.get_running_loop()
        future: asyncio.Future[CDPEvent] = loop.create_future()
        waiter = _EventWaiter(method, session_id, predicate, future)
        self._add_waiter(waiter)
        try:
            return await asyncio.wait_for(future, timeout=wait_for)
        except asyncio.TimeoutError as exc:
            raise CDPTimeoutError(
                f"timed out after {wait_for}s waiting for CDP event {method or '*'!r}"
            ) from exc
        finally:
            self._remove_waiter(waiter)

    def add_handler(self, handler: Callable[[CDPEvent], Any]) -> None:
        """Register an internal synchronous event handler (used by Page)."""
        if handler not in self._handlers:
            self._handlers.append(handler)

    def remove_handler(self, handler: Callable[[CDPEvent], Any]) -> None:
        try:
            self._handlers.remove(handler)
        except ValueError:
            pass

    def on(self, method: str, callback: Callable[..., Any]) -> None:
        """Subscribe a callback to a raw CDP method name (or ``\"*\"``)."""
        if not callable(callback):
            raise TypeError("callback must be callable")
        self._listeners.setdefault(method, []).append(callback)

    def off(self, method: str, callback: Callable[..., Any]) -> None:
        listeners = self._listeners.get(method)
        if not listeners:
            return
        try:
            listeners.remove(callback)
        except ValueError:
            return
        if not listeners:
            self._listeners.pop(method, None)

    def buffered_events(self, method: str | None = None) -> list[CDPEvent]:
        """Return a snapshot of recently received events (diagnostics/tests)."""
        if method is None:
            return list(self._backlog)
        return [event for event in self._backlog if event.method == method]

    def _add_waiter(self, waiter: _EventWaiter) -> None:
        self._waiters.append(waiter)

    def _remove_waiter(self, waiter: _EventWaiter) -> None:
        try:
            self._waiters.remove(waiter)
        except ValueError:
            pass

    # ------------------------------------------------------------------
    # Receive loop
    # ------------------------------------------------------------------

    async def _recv_loop(self) -> None:
        reason = "connection closed"
        try:
            async for raw in self._ws:
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8", errors="replace")
                try:
                    message = json.loads(raw)
                except (json.JSONDecodeError, TypeError) as exc:
                    reason = f"malformed JSON from browser: {exc}"
                    logger.debug("protocol error: %s", reason)
                    break
                if not isinstance(message, dict):
                    continue
                if "id" in message:
                    try:
                        command_id = int(message["id"])
                    except (TypeError, ValueError):
                        continue
                    future = self._pending.pop(command_id, None)
                    if future is not None and not future.done():
                        future.set_result(message)
                    continue
                method = message.get("method")
                if not isinstance(method, str):
                    continue
                params = message.get("params")
                if not isinstance(params, dict):
                    params = {}
                session_id = message.get("sessionId")
                if session_id is not None and not isinstance(session_id, str):
                    session_id = None
                event = CDPEvent(method=method, params=params, session_id=session_id)
                self.events_received += 1
                self._backlog.append(event)
                self._dispatch_event(event)
        except asyncio.CancelledError:
            raise
        except ConnectionClosed as exc:
            reason = f"browser closed the connection: {exc}"
        except Exception as exc:  # pragma: no cover - unexpected transport error
            reason = f"receive loop failed: {type(exc).__name__}: {exc}"
        finally:
            self._finish_close(reason)

    def _dispatch_event(self, event: CDPEvent) -> None:
        for waiter in list(self._waiters):
            if waiter.future.done():
                self._remove_waiter(waiter)
                continue
            if waiter.matches(event):
                self._remove_waiter(waiter)
                waiter.future.set_result(event)
        if self._handlers:
            for handler in list(self._handlers):
                try:
                    result = handler(event)
                    if inspect.isawaitable(result):
                        self._spawn(result)
                except Exception:  # pragma: no cover - handler defects must not kill recv loop
                    logger.exception("internal CDP event handler failed for %s", event.method)
        callbacks: list[Callable[..., Any]] = []
        callbacks.extend(self._listeners.get(event.method, ()))
        callbacks.extend(self._listeners.get("*", ()))
        for callback in callbacks:
            try:
                result = self._invoke_listener(callback, event)
                if inspect.isawaitable(result):
                    self._spawn(result)
            except Exception:  # pragma: no cover - user callback errors are logged
                logger.exception("CDP listener for %s failed", event.method)

    @staticmethod
    def _invoke_listener(callback: Callable[..., Any], event: CDPEvent) -> Any:
        try:
            signature = inspect.signature(callback)
        except (TypeError, ValueError):
            return callback(event)
        positional = [
            parameter
            for parameter in signature.parameters.values()
            if parameter.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(
            parameter.kind == inspect.Parameter.VAR_POSITIONAL
            for parameter in signature.parameters.values()
        )
        if has_varargs or len(positional) >= 2:
            return callback(event.method, event.params)
        return callback(event)

    def _spawn(self, awaitable: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(awaitable)
        self._background_tasks.add(task)

        def _done(done: asyncio.Task[Any]) -> None:
            self._background_tasks.discard(done)
            if done.cancelled():
                return
            try:
                exc = done.exception()
            except asyncio.CancelledError:
                return
            if exc is not None:  # pragma: no cover - logged user callback failure
                logger.debug("background CDP callback failed", exc_info=exc)

        task.add_done_callback(_done)

    def _finish_close(self, reason: str) -> None:
        if self._closed:
            return
        self._closed = True
        self._close_reason = reason
        error = ConnectionClosedError(reason)
        pending = list(self._pending.values())
        self._pending.clear()
        for future in pending:
            if not future.done():
                future.set_exception(error)
        waiters = list(self._waiters)
        self._waiters.clear()
        for waiter in waiters:
            if not waiter.future.done():
                waiter.future.set_exception(error)
        for task in list(self._background_tasks):
            task.cancel()
        self._background_tasks.clear()
