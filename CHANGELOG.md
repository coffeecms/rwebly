# Changelog

All notable changes to RWebly are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [1.0.0] — 2026-12-29

First stable release. Developed and maintained by [MintSource](https://mintsource.dev/?utm_source=github&utm_medium=changelog&utm_campaign=rwebly).

### Added

- **Pure asyncio CDP core** (`rwebly.cdp.CDPConnection`): direct WebSocket JSON-RPC,
  command ids and futures, event backlog, waiter contexts registered before actions,
  raw CDP listeners, wildcard subscriptions, deterministic close semantics.
- **Rust `_core` extension** (PyO3 0.30, abi3-py39): portable discovery of Chrome,
  Chromium, Edge and Brave on Windows/macOS/Linux, Playwright-cache discovery,
  channel normalisation, and `DevToolsActivePort` parsing.
- **Browser lifecycle**: `launch()` and `connect()`, ephemeral loopback debugging port,
  private temporary profile with cleanup, persistent `user_data_dir`, `BrowserContext`
  isolation, page tracking, graceful shutdown of the whole process tree.
- **Launch flag hygiene**: never passes `--enable-automation`; filters user attempts to
  override debugging/profile/automation flags; `stealth=True` adds
  `--disable-blink-features=AutomationControlled` so `navigator.webdriver` is `false`
  without any script injection.
- **Page API**: `goto` (`load`, `domcontentloaded`, `networkidle`, `commit`, `none`),
  `set_content`, `reload`, `go_back`, `go_forward`, history state, `wait_for_url`,
  `wait_for_load_state`, `wait_for_network_idle`, `wait_for_function`,
  `wait_for_selector`, `expect_navigation`, `evaluate` (expressions, arrow/async
  functions, JSON args, promises, `NaN`/`Infinity`/`BigInt`), `title`, `content`.
- **Element API**: `ElementHandle` and lazy `Locator` with `first`, `last`, `nth`,
  `all`, `count`, `element_handle`, `wait_for`; reads (`text_content`, `inner_text`,
  `inner_html`, `outer_html`, `get_attribute`, `input_value`, `bounding_box`), state
  (`is_visible`, `is_enabled`, `is_checked`, `is_editable`), and element `evaluate`.
- **Real input**: CDP mouse events (`click`, `dblclick`, right/middle click, `hover`,
  `force`, `position`, `click_count`, `delay`), text entry (`fill`, `type`, Unicode via
  `Input.insertText`), keyboard combos (`Control+A`, `Shift+Z`, `Enter`, `Tab`, arrows,
  `F1`–`F12`, `+`), `select_option` by label/value/index, multiple selects,
  `set_input_files`, automatic scroll-into-view.
- **Page events**: `dialog` (alert/confirm/prompt/beforeunload with accept/dismiss and
  auto-dismiss fallback), `console` messages, `pageerror` exceptions, and any raw CDP
  method or `"*"`.
- **Cookies**: page and context `cookies`, `set_cookie`, `add_cookies`,
  `delete_cookies`, `clear_cookies`, URL/domain/path/SameSite/HttpOnly/expiry support.
- **Emulation**: viewport/device-scale/mobile/touch, user agent/accept-language/platform,
  locale (keeps `navigator.language` in sync), timezone, extra HTTP headers.
- **Media**: PNG/JPEG/WebP screenshots, full-page, clip, element screenshots via
  `Locator.screenshot`, and PDF printing with paper sizes, margins, scale and landscape.
- **CLI**: `rwebly browsers`, `title`, `eval`, `screenshot`, `pdf` with JSON output and
  consistent exit codes.
- **Quality**: 340+ tests across Rust unit tests, a mock CDP WebSocket server, real
  browser integration, security and packaging checks; GitHub Actions CI for Windows,
  Linux and macOS; trusted-publishing release workflow; MkDocs Material documentation
  with JSON-LD SEO; deterministic asset generator.
- **Benchmarks**: reproducible RWebly vs Playwright harness measuring driver and full
  process-tree RSS, startup, workflow, navigation and DOM-action throughput.
  Measured on Windows 10 / Python 3.11.2 / Chrome 158.0.8127.18: driver-layer RSS
  35.5–36.0 MB vs 115.7–117.7 MB (69.3–69.5% lower), total process tree including
  Chromium 10–11% lower, workflow 161 ms vs 248 ms. `navigator.webdriver` was verified
  as `false` with no script injection.

### Known limitations

- Chromium-family browsers only (Chrome, Chromium, Edge, Brave, headless shell); no
  Firefox or WebKit.
- Network interception/mocking, HAR export, video recording and tracing are not part
  of 1.0.0.
- RWebly does not attempt fingerprint-spoofing stealth; only the `webdriver` flag and
  launch hygiene are handled.
- Headless Chromium reports its real `HeadlessChrome` user agent unless overridden.

[1.0.0]: https://github.com/coffeecms/rwebly/releases/tag/v1.0.0
