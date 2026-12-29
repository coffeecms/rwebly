---
title: Architecture — how RWebly talks to Chrome over CDP
description: Understand RWebly's layers: Rust PyO3 browser discovery, the asyncio CDP WebSocket transport, browser/context/target lifecycle, and transient element helpers with no script injection.
keywords: rwebly architecture, CDP WebSocket Python, PyO3 browser discovery, DevToolsActivePort, Rust Python extension
---

# Architecture

![RWebly architecture](https://raw.githubusercontent.com/coffeecms/rwebly/main/assets/architecture.svg)

RWebly is intentionally small. It has four layers, each with one job.

## 1. Rust core — `rwebly._core`

`src/lib.rs` is a PyO3 0.30 extension compiled as `abi3-py39`. It exposes five functions:

| Function | Purpose |
|---|---|
| `discover_browsers(extra_paths, include_playwright_cache, include_headless_shell)` | Returns `(name, path, source)` tuples for Chrome, Chromium, Edge, Brave and optionally the Playwright headless shell. |
| `find_browser(channel, ...)` | First matching candidate for a normalised channel. |
| `normalize_browser_channel(channel)` | Maps aliases (`Google-Chrome`, `brave-browser`, `headless-shell`, …) to canonical names. |
| `read_devtools_active_port(profile_dir)` | Parses `<profile>/DevToolsActivePort` into `(port, websocket_path)`. |
| `engine_version()` | Returns the extension version string. |

Discovery covers Windows (`Program Files`, `Program Files (x86)`, `%LOCALAPPDATA%`), macOS
(`/Applications`, `~/Applications`), Linux (`/usr/bin`, `/snap/bin`, `/opt`, …), the
`RWEBLY_BROWSER_PATH` environment override, explicit `extra_paths`, and Playwright browser caches
(`~/.cache/ms-playwright`, `%LOCALAPPDATA%\ms-playwright`, `~/Library/Caches/ms-playwright`).
The Rust layer is pure path probing and parsing: it opens no sockets and spawns no processes.

## 2. CDP transport — `rwebly.cdp`

`CDPConnection` is one WebSocket to `ws://127.0.0.1:<port>/devtools/browser/<id>`, built on
`websockets.asyncio.client` (with a websockets 12 fallback).

* **Commands** — each `send(method, params, session_id=..., timeout=...)` allocates a monotonic id,
  stores a `Future`, and resolves it when the matching response arrives. CDP error responses raise
  `CDPError` carrying method, code, message and data. Timeouts raise `CDPTimeoutError` and clean up
  the pending entry, leaving the connection usable.
* **Events** — pushed messages are wrapped in `CDPEvent(method, params, session_id)`. They are
  dispatched to registered waiters, internal handlers and user listeners, and stored in a bounded
  backlog (512 by default) for `wait_for_event(use_backlog=True)` and diagnostics.
* **`EventContext`** — `connection.expect_event("Page.loadEventFired", ...)` registers a waiter
  **before** the action that triggers it, preventing races. It is both an async context manager and
  awaitable. `Page.expect_navigation()` is built on it.
* **Shutdown** — when the peer closes or the socket fails, every pending command and waiter receives
  `ConnectionClosedError`; malformed JSON closes the connection with a descriptive reason.

## 3. Browser and context lifecycle — `rwebly.browser`

`launch()` resolves an executable, creates a private profile (`rwebly-profile-*`) or uses the given
directory, and builds the argv via `build_launch_args()`:

* `--remote-debugging-port=0`, `--remote-allow-origins=*`, `--user-data-dir=<profile>`
* `--headless=new` (plus `--disable-gpu` unless the caller passes GPU flags)
* `--no-first-run`, `--no-default-browser-check`, `--disable-background-networking`, …
* `--disable-blink-features=AutomationControlled` merged with any caller feature list
* **never** `--enable-automation`

Caller arguments that would override debugging, profile, origin or automation flags are filtered, so
a misconfigured or untrusted argument list cannot widen the debugging surface.

Startup polls `DevToolsActivePort` (after deleting any stale file), connects, reads
`Browser.getVersion`, closes startup page targets (RWebly starts with zero pages) and returns a
`Browser`. `Browser.close()` sends `Browser.close`, waits briefly for the process, terminates the
process tree if needed, closes the socket and removes the temporary profile. `connect()` attaches to
an already running browser over `http://host:port/json/version` or an explicit `ws_endpoint` and
does **not** own the browser process.

`BrowserContext` wraps the implicit default context (`id=None`) or an incognito context created with
`Target.createBrowserContext`. Each context carries its own options (viewport, user agent, locale,
timezone, headers) and its own cookies.

Pages are CDP targets: `Target.createTarget` → `Target.attachToTarget(flatten=True)` → a session id.
All Page commands and events are routed by that session id through the single browser WebSocket.

## 4. Page and element layer — `rwebly.page`, `rwebly.element`

`Page._initialize()` sends only `Page.enable`, `Page.setLifecycleEventsEnabled`, `Runtime.enable`,
`Network.enable`, `Page.getFrameTree`, and optional emulation calls. **No `Runtime.evaluate` and no
script registration.**

Navigation waits are event-driven: `Page.loadEventFired`, `Page.domContentEventFired`,
`Page.lifecycleEvent(name="networkIdle")`, `Page.frameNavigated`. `go_back`/`go_forward` wait for
`frameNavigated` or `navigatedWithinDocument` plus `frameStoppedLoading`, which covers both classic
loads and back/forward-cache restores. Network idle is computed from `Network.requestWillBeSent`,
`responseReceived`, `loadingFinished` and `loadingFailed`.

Element reads/actions use two mechanisms:

* **DOM domain** for locating nodes (`DOM.getDocument`, `querySelector`, `querySelectorAll`,
  `describeNode`, `getAttributes`, `setFileInputFiles`, `scrollIntoViewIfNeeded`) — selectors are
  never interpolated into JavaScript.
* **Transient `Runtime.callFunctionOn` helpers** bound to the node's remote object for geometry,
  visibility, focus, fill preparation, select options and text reads. Each helper is a small
  function declaration executed with the element as `this`, returns by value, and releases the
  object immediately. RWebly wraps helpers with an `isConnected` guard so detached nodes surface as
  `StaleElementError`.

Mouse input uses `Input.dispatchMouseEvent` (`mouseMoved`, `mousePressed`, `mouseReleased`); keyboard
input uses `Input.dispatchKeyEvent`/`Input.insertText`, including modifier state and Unicode text.
These produce real browser events — no synthetic DOM `element.click()` calls.

`Locator` is lazy: every action re-queries the DOM, polls until the requested state is satisfied,
and maps invalid selectors to `SelectorError`. `ElementHandle` is a direct handle: it acts once and
reports `ElementNotVisibleError` or `StaleElementError` honestly.

## Error model

All exceptions derive from `RWeblyError`:

```
RWeblyError
├── BrowserNotFoundError / BrowserLaunchError
├── CDPError / CDPProtocolError / CDPTimeoutError / ConnectionClosedError
├── WaitTimeoutError ── ElementNotFoundError
├── ElementNotVisibleError / StaleElementError
├── SelectorError (also ValueError)
├── NavigationError / JavaScriptError / PageClosedError
```

`CDPTimeoutError` and `WaitTimeoutError` also inherit `TimeoutError`; `SelectorError` inherits
`ValueError`, so generic handlers keep working.
