---
title: API reference — RWebly Python async CDP API
description: Complete reference for RWebly's public API — launch, connect, Browser, BrowserContext, Page, ElementHandle, Locator, Dialog, CDPConnection, errors, launch options, cookies, screenshots and PDF.
keywords: rwebly API, Python CDP API, launch headless Chrome Python, Python browser automation API reference
---

# API reference

Everything below is exported from the top-level `rwebly` package unless noted. All I/O methods are
`async def`; properties are synchronous. Type stubs ship with the package (`py.typed`).

## Launching and connecting

### `await rwebly.launch(executable_path=None, *, channel=None, headless=True, args=None, user_data_dir=None, viewport=(1280, 720), stealth=True, proxy=None, proxy_bypass=None, user_agent=None, locale=None, timezone=None, extra_headers=None, window_size=None, command_timeout=30.0, startup_timeout=30.0, env=None, extra_browser_paths=None, close_initial_targets=True) -> Browser`

Launches a Chromium-family browser and returns a connected `Browser`. `Browser` is an async context
manager whose `__aexit__` closes the browser.

| Option | Meaning |
|---|---|
| `executable_path` | Explicit browser binary. Takes precedence over `channel`. |
| `channel` | `chrome`, `chromium`, `msedge`, `brave` or `chrome-headless-shell` (aliases normalised). |
| `headless` | `True` adds `--headless=new`; `False` shows a window. |
| `args` | Extra flags. Managed flags (`--enable-automation`, `--remote-debugging-*`, `--user-data-dir`, `--headless*`, `--remote-allow-origins`) are filtered. |
| `user_data_dir` | Persistent profile directory. When `None`, a temporary profile is created and deleted on close. |
| `viewport` | `(width, height)`, `{"width": ..., "height": ..., "device_scale_factor": ..., "is_mobile": ..., "has_touch": ...}`, or `None` to skip emulation. |
| `stealth` | `True` (default) adds `--disable-blink-features=AutomationControlled`; `False` omits it. `--enable-automation` is never passed. |
| `proxy`, `proxy_bypass` | `--proxy-server` and `--proxy-bypass-list`. |
| `user_agent`, `locale`, `timezone`, `extra_headers` | Defaults applied to pages. |
| `window_size` | `(width, height)` for `--window-size`; defaults from `viewport`. |
| `command_timeout`, `startup_timeout` | Seconds. |
| `env` | Extra environment variables for the browser process. |
| `extra_browser_paths` | Extra candidate paths/executables for discovery. |
| `close_initial_targets` | Close the startup `about:blank` target so `browser.pages == []`. |

Raises `BrowserNotFoundError`, `BrowserLaunchError`, or `ValueError`/`TypeError` for invalid options.

### `await rwebly.connect(*, ws_endpoint=None, host="127.0.0.1", port=9222, timeout=15.0, command_timeout=30.0, auto_attach=True) -> Browser`

Connects to a running browser. Without `ws_endpoint`, RWebly fetches `http://host:port/json/version`.
`auto_attach=True` attaches to existing page targets. Closing this browser disconnects only.

### Discovery helpers

* `discover_browsers(extra_paths=None, include_playwright_cache=True, include_headless_shell=False) -> list[BrowserCandidate]`
* `find_browser(channel=None, ...) -> BrowserCandidate | None`
* `resolve_browser_path(executable_path=None, channel=None, extra_paths=None) -> tuple[str, str]`
* `build_launch_args(profile_dir, *, headless=True, stealth=True, args=None, viewport=..., proxy=None, proxy_bypass=None, window_size=None) -> list[str]`
* `engine_version() -> str`

`BrowserCandidate` has `name`, `path`, `source` (`standard`, `playwright-cache`, `extra`).

## `Browser`

| Member | Description |
|---|---|
| `browser.pages` | Open `Page` objects (empty right after launch). |
| `browser.contexts` | Open isolated contexts (not the default context). |
| `browser.default_context` | The implicit context (`id is None`). |
| `browser.version` | `BrowserInfo(browser, protocol_version, revision, user_agent, javascript_version, raw)`. |
| `browser.browser_version`, `browser.user_agent` | Convenience strings. |
| `browser.pid` | OS process id when launched by RWebly, else `None`. |
| `browser.ws_endpoint` | WebSocket URL (`ws://127.0.0.1:<port>/devtools/browser/…`). |
| `browser.user_data_dir` | `Path` to the active profile (temporary unless given). |
| `browser.connected`, `browser.closed` | State flags. |
| `await browser.new_page(url="about:blank", *, viewport=UNSET, user_agent=UNSET, locale=UNSET, timezone=UNSET, extra_headers=UNSET)` | Create a page in the default context. `UNSET` inherits context defaults; `viewport=None` disables emulation. |
| `await browser.new_context(*, viewport=UNSET, user_agent=UNSET, locale=UNSET, timezone=UNSET, extra_headers=UNSET)` | Create an isolated incognito context. |
| `await browser.close()` | Close the browser (if owned), terminate the process tree, remove the temporary profile; idempotent. |
| `await browser.disconnect()` | For externally connected browsers, close the socket without stopping Chrome. |

## `BrowserContext`

`pages`, `closed`, `id`, `await new_page(...)`, `await cookies(urls=None)`, `await add_cookies(cookies)`,
`await set_cookie(name, value, *, url=None, domain=None, path=None, secure=False, http_only=False, same_site=None, expires=None)`,
`await clear_cookies()`, `await close()`. Closing the default context closes its pages but not the
browser. Closing an isolated context disposes it.

## `Page`

### Navigation

* `await page.goto(url, *, wait_until="load", timeout=None, referrer=None, referrer_policy=None) -> NavigationResult`
  — `wait_until` is `"load"`, `"domcontentloaded"`, `"networkidle"`, `"commit"` or `"none"`.
  `javascript:` and `vbscript:` URLs raise `NavigationError`; network failures raise `NavigationError`;
  timeouts raise `WaitTimeoutError`.
* `await page.set_content(html, *, wait_until="load", timeout=None)` — replaces the document via
  `Page.setDocumentContent` (no navigation, URL stays unchanged).
* `await page.reload(*, wait_until="load", timeout=None, ignore_cache=False) -> NavigationResult`
* `await page.go_back(*, timeout=None) -> NavigationResult | None`
* `await page.go_forward(*, timeout=None) -> NavigationResult | None`
* `NavigationResult(url, frame_id, loader_id, status, error_text)` with `.ok` (`error_text is None`
  and status `< 400` or `None`).
* `page.url`, `page.main_frame_id`, `page.viewport`, `page.closed`.

### Waiting

* `await page.wait_for_selector(selector, *, state="visible", timeout=None) -> ElementHandle | None`
  — states: `attached`, `visible`, `hidden`, `detached`.
* `await page.wait_for_function(expression, arg=UNSET, *, timeout=None, polling=0.05)`
* `await page.wait_for_url(url, *, timeout=None, wait_until="load")` — `fnmatch` glob.
* `await page.wait_for_load_state(state="load", *, timeout=None)` — `load`, `domcontentloaded`, `networkidle`.
* `await page.wait_for_network_idle(*, timeout=None, idle_ms=500.0)`
* `await page.wait_for_timeout(milliseconds)`
* `page.expect_navigation(*, wait_until="load", timeout=None)` — async context manager/awaitable
  returning the navigation event.

### Evaluation and content

* `await page.evaluate(expression, arg=UNSET, *, await_promise=True, return_by_value=True, timeout=None, user_gesture=False)`
  — expressions (`"document.title"`), function expressions (`"() => ..."`, `"x => ..."`, async),
  optional JSON argument (expressions may not take `arg`). Returns JSON-compatible values, handles
  `NaN`, `±Infinity`, `-0`, `BigInt`. Throws `JavaScriptError` with CDP `details`.
* `await page.title() -> str`, `await page.content() -> str` (full document HTML).

### Queries and element shortcuts

* `await page.query_selector(selector) -> ElementHandle | None`
* `await page.query_selector_all(selector) -> list[ElementHandle]`
* `page.locator(selector) -> Locator`
* Shortcuts delegating to `Locator`: `click`, `dblclick`, `hover`, `fill`, `type`, `press`,
  `focus`, `text_content`, `inner_text`, `inner_html`, `outer_html`, `get_attribute`, `input_value`,
  `select_option`, `set_input_files`, `is_visible`, `is_enabled`, `is_checked`. Each accepts
  `timeout=...`; click family also accepts `force`, `position`, `button`, `click_count`, `delay`.
* Invalid CSS raises `SelectorError`; `>>` pierce combinators are rejected with `SelectorError`.

### Events

* `page.on(event, handler)`, `page.off(event, handler)` — events: `"dialog"`, `"console"`,
  `"pageerror"`, any raw CDP method (receives params dict), or `"*"`.
* `page.console_messages` — bounded `deque[ConsoleMessage]` (500).
* `page.page_errors` — bounded `deque[PageError]` (200).
* `ConsoleMessage(type, text, args, url, line_number)`; `PageError(message, stack, url, line_number)`.

### Dialogs

`Dialog` has `type` (`alert`, `confirm`, `prompt`, `beforeunload`), `message`, `default_prompt`,
`url`, `frame_id`, `handled`; `await dialog.accept(prompt_text=None)` and `await dialog.dismiss()`.
`prompt_text` is only valid for prompt dialogs. Unhandled dialogs are dismissed automatically after
handlers run.

### Cookies

* `await page.cookies(urls=None) -> list[dict]` — all cookies in the page's context, or cookies for
  the given URLs (`Network.getCookies`).
* `await page.set_cookie(name, value, *, url=None, domain=None, path=None, secure=False, http_only=False, same_site=None, expires=None)`
* `await page.add_cookies(cookies)` — mappings with `name`, `value`, `url` or `domain` (+ optional `path`, `secure`, `httpOnly`/`http_only`, `sameSite`/`same_site`, `expires`).
* `await page.delete_cookies(name=None, *, url=None, domain=None, path=None)` — when neither `url`
  nor `domain` is given, uses the current page's origin (requires an `http(s)` page).
* `await page.clear_cookies()`

### Emulation and options

* `await page.set_viewport(width, height=None, *, device_scale_factor=1.0, mobile=False, has_touch=False)`
  — accepts `(w, h)`, a viewport mapping, or `None` to clear overrides.
* `await page.set_user_agent(user_agent, *, accept_language=None, platform=None)`
* `await page.set_extra_headers(headers)` — mapping; `None` or `{}` clears.
* `await page.set_locale(locale)` — keeps `navigator.language` in sync.
* `await page.set_timezone(timezone_id)`
* `await page.bring_to_front()`

### Media

* `await page.screenshot(path=None, *, full_page=False, format="png", quality=None, clip=None, timeout=None) -> bytes`
  — `format` in `png`, `jpeg`/`jpg`, `webp`; `quality` 0–100 for jpeg/webp; `clip` is a mapping or
  `(x, y, width, height)`; writes `path` when given.
* `await page.pdf(path=None, *, format="A4", landscape=False, print_background=True, scale=1.0, margin=None, prefer_css_page_size=False, timeout=None) -> bytes`
  — formats: `A3`, `A4`, `A5`, `Letter`, `Legal`, `Tabloid`; `margin` keys `top`, `bottom`, `left`,
  `right` in inches; `scale` 0.1–2.0.

## `ElementHandle`

Returned by `query_selector`, `query_selector_all`, `locator(...).element_handle()` and
`wait_for_selector` (visible/attached). Has `page`, `backend_node_id`, `node_id`, `disposed`.

* Geometry/state: `await bounding_box(timeout=None) -> dict | None`, `await is_visible()`,
  `await is_enabled()`, `await is_checked()`, `await is_editable()`,
  `await scroll_into_view_if_needed(timeout=None)`, `await focus(timeout=None)`.
* Mouse: `await hover(*, position=None, timeout=None, force=False)`,
  `await click(*, button="left", click_count=1, timeout=None, force=False, position=None, delay=0.0)`,
  `await dblclick(...)`.
* Keyboard/text: `await press(key, *, timeout=None, delay=0.0)` (combos like `"Control+A"`,
  `"Shift+Z"`, `"Enter"`, `"F12"`, `"+"`), `await type(text, *, delay=0.0, timeout=None)` (appends
  char-by-char, uses `Input.insertText` for non-ASCII), `await fill(value, *, timeout=None)`
  (replaces value; text inputs, textarea, contenteditable), `await select_option(*, value=None, label=None, index=None, timeout=None) -> list[str]`,
  `await set_input_files(files, *, timeout=None)`.
* Reads: `await text_content()`, `inner_text()`, `inner_html()`, `outer_html()`,
  `get_attribute(name)`, `input_value()`, `evaluate(expression, arg=UNSET, timeout=None)`.
* `await dispose()` marks the handle stale. Acting on a detached node raises `StaleElementError`;
  hidden nodes raise `ElementNotVisibleError` for actions unless `force=True`.

## `Locator`

`page.locator(selector)` with `.first`, `.last`, `.nth(index)`, `.selector`, `repr`.

* `await count() -> int`, `await all() -> list[Locator]`, `await element_handle(*, timeout=None)`
* Actions/reads mirror `ElementHandle` and wait for the element: `click` (visible unless `force`),
  `dblclick`, `hover`, `fill`, `type`, `press`, `focus`, `scroll_into_view_if_needed`,
  `text_content`, `inner_text`, `inner_html`, `outer_html`, `get_attribute`, `input_value`,
  `select_option`, `set_input_files`, `evaluate`, `bounding_box`, `screenshot(path=None, timeout=None)`.
* `await wait_for(*, state="visible", timeout=None)` — `attached` or `visible`.
* `await is_visible()`, `is_enabled()`, `is_checked()`, `is_editable()` — return `False` when no
  element matches.

## `CDPConnection` (`rwebly.cdp`)

* `await CDPConnection.connect(url, *, timeout=15.0, default_timeout=30.0, max_size=None, ping_interval=20.0, ping_timeout=20.0, event_backlog_size=512)`
* `await conn.send(method, params=None, *, session_id=None, timeout=None) -> dict`
* `conn.expect_event(method=None, *, session_id=None, predicate=None, timeout=None) -> EventContext`
* `await conn.wait_for_event(method=None, *, session_id=None, predicate=None, timeout=None, use_backlog=True) -> CDPEvent`
* `conn.on(method, callback)`, `conn.off(method, callback)` — callback receives `(event)` or
  `(method, params)` depending on arity; `"*"` subscribes to everything.
* `conn.add_handler(fn)`, `conn.remove_handler(fn)` — internal synchronous handlers.
* `conn.buffered_events(method=None)`, `conn.connected`, `conn.closed`, `conn.close_reason`,
  `conn.commands_sent`, `conn.events_received`, `await conn.close()`.
* `CDPEvent(method, params, session_id)`.

## Errors (`rwebly.errors`)

`RWeblyError` is the base for all of:
`BrowserNotFoundError`, `BrowserLaunchError`, `CDPError` (`.method`, `.code`, `.message`, `.data`),
`CDPProtocolError`, `CDPTimeoutError` (also `TimeoutError`), `ConnectionClosedError`,
`WaitTimeoutError` (also `TimeoutError`), `ElementNotFoundError` (subclass of `WaitTimeoutError`),
`ElementNotVisibleError`, `StaleElementError`, `SelectorError` (also `ValueError`),
`NavigationError`, `JavaScriptError` (`.message`, `.details`), `PageClosedError`.

## Command line

`rwebly [--version] <command>` / `python -m rwebly`:

| Command | Description |
|---|---|
| `browsers [--json] [--channel NAME] [--all] [--no-playwright-cache]` | List discovered browsers (`--all` includes the Playwright headless shell). |
| `title URL [--channel C] [--executable P] [--headed] [--width W] [--height H] [--timeout S]` | Print the page title. |
| `eval URL EXPRESSION [...]` | Evaluate an expression; JSON for objects/lists/booleans/None. |
| `screenshot URL OUTPUT [--full-page] [--format png\|jpeg\|webp] [...]` | Capture a screenshot. |
| `pdf URL OUTPUT [...]` | Print the page to PDF. |

Errors print `rwebly: error: <message>` to stderr and exit with status `2`.
