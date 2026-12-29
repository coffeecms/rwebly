"""Exception hierarchy for RWebly."""

from __future__ import annotations

from typing import Any

__all__ = [
    "BrowserLaunchError",
    "BrowserNotFoundError",
    "CDPError",
    "CDPProtocolError",
    "CDPTimeoutError",
    "ConnectionClosedError",
    "ElementNotVisibleError",
    "ElementNotFoundError",
    "JavaScriptError",
    "NavigationError",
    "PageClosedError",
    "RWeblyError",
    "SelectorError",
    "StaleElementError",
    "WaitTimeoutError",
]


class RWeblyError(Exception):
    """Base class for all RWebly errors."""


class BrowserNotFoundError(RWeblyError):
    """No Chrome/Chromium/Edge/Brave executable could be located."""


class BrowserLaunchError(RWeblyError):
    """The browser process failed to start or expose a DevTools endpoint."""


class CDPError(RWeblyError):
    """A Chrome DevTools Protocol command returned an error response."""

    def __init__(
        self,
        method: str,
        code: int | None,
        message: str,
        data: str | None = None,
    ) -> None:
        self.method = method
        self.code = code
        self.message = message
        self.data = data
        detail = f"CDP error in {method}"
        if code is not None:
            detail += f" ({code})"
        detail += f": {message}"
        if data:
            detail += f" [{data}]"
        super().__init__(detail)


class CDPTimeoutError(RWeblyError, TimeoutError):
    """A CDP command or event wait exceeded its timeout."""


class CDPProtocolError(RWeblyError):
    """The peer sent malformed JSON or an unexpected protocol message."""


class ConnectionClosedError(RWeblyError):
    """The WebSocket/CDP connection is closed or was closed by the browser."""


class WaitTimeoutError(RWeblyError, TimeoutError):
    """A page-level wait (selector, load state, function) timed out."""


class ElementNotFoundError(WaitTimeoutError):
    """No element matched a selector within the timeout."""


class ElementNotVisibleError(RWeblyError):
    """An element exists but cannot be clicked because it is not visible."""


class StaleElementError(RWeblyError):
    """An element handle refers to a node that is no longer in the document."""


class SelectorError(RWeblyError, ValueError):
    """A CSS selector is syntactically invalid."""


class NavigationError(RWeblyError):
    """Navigation failed (invalid URL, network error, blocked scheme…)."""


class JavaScriptError(RWeblyError):
    """A JavaScript expression evaluated by the page threw an exception."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        self.message = message
        self.details = details or {}
        super().__init__(message)


class PageClosedError(RWeblyError):
    """The page or its browser/context has been closed."""
