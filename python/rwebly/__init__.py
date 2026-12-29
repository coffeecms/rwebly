"""RWebly — lightweight async Chrome DevTools Protocol automation for Python.

RWebly talks directly to Chrome/Chromium/Edge over a WebSocket using a pure
asyncio CDP core.  It launches or connects to the browser without Selenium or
Playwright, without a Node.js driver and without injecting scripts into pages:
no ``Page.addScriptToEvaluateOnNewDocument`` and no stealth patches.  By
default the browser is started without ``--enable-automation`` so
``navigator.webdriver`` remains ``false``.

* Source code: https://github.com/coffeecms/rwebly
* Developed and maintained by MintSource: https://mintsource.dev

Example
-------
>>> import asyncio
>>> import rwebly
>>> async def main():
...     async with await rwebly.launch() as browser:
...         page = await browser.new_page()
...         await page.goto("https://example.com")
...         return await page.title()
>>> asyncio.run(main())  # doctest: +SKIP
'Example Domain'
"""

from __future__ import annotations

from . import _core
from .browser import (
    DEFAULT_VIEWPORT,
    Browser,
    BrowserCandidate,
    BrowserContext,
    BrowserInfo,
    build_launch_args,
    connect,
    discover_browsers,
    find_browser,
    launch,
    resolve_browser_path,
)
from .cdp import CDPConnection, CDPEvent
from .element import ElementHandle, Locator
from .errors import (
    BrowserLaunchError,
    BrowserNotFoundError,
    CDPError,
    CDPProtocolError,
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
from .page import ConsoleMessage, Dialog, NavigationResult, Page, PageError

__version__ = _core.__version__
__author__ = "MintSource"
__developer__ = "MintSource"
__license__ = "MIT"
__url__ = "https://github.com/coffeecms/rwebly"
__repository_url__ = "https://github.com/coffeecms/rwebly"
__developer_url__ = "https://mintsource.dev"
__project_urls__ = {
    "Homepage": "https://mintsource.dev/?utm_source=rwebly&utm_medium=python_metadata&utm_campaign=rwebly",
    "Repository": "https://github.com/coffeecms/rwebly",
    "Documentation": "https://github.com/coffeecms/rwebly#readme",
    "Issues": "https://github.com/coffeecms/rwebly/issues",
    "Developer": "https://mintsource.dev/?utm_source=rwebly&utm_medium=python_metadata&utm_campaign=rwebly&utm_content=developer",
}

__all__ = [
    "Browser",
    "BrowserCandidate",
    "BrowserContext",
    "BrowserInfo",
    "BrowserLaunchError",
    "BrowserNotFoundError",
    "CDPConnection",
    "CDPError",
    "CDPEvent",
    "CDPProtocolError",
    "CDPTimeoutError",
    "ConnectionClosedError",
    "ConsoleMessage",
    "DEFAULT_VIEWPORT",
    "Dialog",
    "ElementHandle",
    "ElementNotFoundError",
    "ElementNotVisibleError",
    "JavaScriptError",
    "Locator",
    "NavigationError",
    "NavigationResult",
    "Page",
    "PageClosedError",
    "PageError",
    "RWeblyError",
    "SelectorError",
    "StaleElementError",
    "WaitTimeoutError",
    "__author__",
    "__developer__",
    "__developer_url__",
    "__license__",
    "__project_urls__",
    "__repository_url__",
    "__url__",
    "__version__",
    "build_launch_args",
    "connect",
    "discover_browsers",
    "engine_version",
    "find_browser",
    "launch",
    "resolve_browser_path",
]

engine_version = _core.engine_version
