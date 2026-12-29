<p align="center">
  <a href="https://github.com/coffeecms/rwebly">
    <img src="assets/logo.svg" alt="RWebly logo" width="140" height="140">
  </a>
</p>

<h1 align="center">RWebly</h1>

<p align="center">
  <strong>Lightweight async Chrome DevTools Protocol automation for Python.</strong><br>
  No Node.js driver. No Selenium. No injected scripts. No stealth patches.
</p>

<p align="center">
  <a href="https://github.com/coffeecms/rwebly/actions/workflows/ci.yml"><img src="https://github.com/coffeecms/rwebly/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="https://pypi.org/project/rwebly/"><img src="https://img.shields.io/pypi/v/rwebly.svg" alt="PyPI version"></a>
  <a href="https://pypi.org/project/rwebly/"><img src="https://img.shields.io/pypi/pyversions/rwebly.svg" alt="Python versions"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-teal.svg" alt="MIT License"></a>
  <a href="https://mintsource.dev/?utm_source=github&utm_medium=readme&utm_campaign=rwebly&utm_content=badge"><img src="https://img.shields.io/badge/developed%20by-MintSource-fbbf24.svg" alt="Developed by MintSource"></a>
</p>

<p align="center">
  <img src="assets/social-preview.png" alt="RWebly — lightweight async DevTools Protocol automation for Python. No Node driver, no Selenium, no injected scripts." width="820">
</p>

---

**RWebly** (`rwebly`) is a small, production-grade browser automation library for Python that talks
directly to Chrome, Chromium, Edge and Brave over the **Chrome DevTools Protocol (CDP)** using a pure
`asyncio` WebSocket connection. A tiny Rust extension (`rwebly._core`, built with PyO3) handles
browser discovery and `DevToolsActivePort` parsing, so there is no Node.js runtime, no Playwright
driver, no Selenium grid and no browser extension to install.

```python
import asyncio
import rwebly


async def main() -> None:
    async with await rwebly.launch() as browser:       # starts Chrome directly, no --enable-automation
        page = await browser.new_page()
        await page.goto("https://example.com")
        print(await page.title())                       # 'Example Domain'
        print(await page.evaluate("navigator.webdriver"))  # False — verified, not patched
        await page.screenshot("example.png")


asyncio.run(main())
```

## Why RWebly?

| | RWebly | Playwright (Python) | Selenium |
|---|---|---|---|
| Transport | Direct CDP over one WebSocket | CDP via a Node.js driver process | WebDriver HTTP + driver binary |
| Extra runtime per browser | **None** (Python + Chrome only) | Node.js driver (~74 MB RSS) | chromedriver Java/binary process |
| Scripts injected into pages | **None** | Init scripts + utility world | WebDriver agent in the page |
| `navigator.webdriver` | **`false` by default** (real browser boolean) | `true` by default | `true` |
| Async API | Native `asyncio` | asyncio wrapper over RPC | `seleniumbase`/threads or async WebDriver |
| Browser discovery | Rust PyO3 helper (standard paths + Playwright cache) | Bundled browser downloader | Selenium Manager |
| Dependencies | `websockets>=12` + compiled wheel | `playwright` + `greenlet` + Node driver | `selenium` + driver + browser |
| License | MIT | Apache-2.0 | Apache-2.0 |

### Measured, not promised

We benchmarked RWebly against Playwright 1.57 in separate subprocesses on the **same Chromium
binary**, same headless viewport (1280×720), three runs per cell (median). Full methodology and raw
numbers live in [`benchmarks/results/latest.md`](benchmarks/results/latest.md).

| Metric (median, 3 runs) | RWebly 1.0.0 | Playwright 1.57 | Difference |
|---|---:|---:|---:|
| Python process RSS | 35.5 MB | 42.1 MB | **15% less** |
| Extra driver processes RSS | **0.0 MB** | 75.6 MB | **no Node driver** |
| Driver layer RSS (Python + driver, browser excluded) | **36.0 MB** | 117.7 MB | **69.5% less** |
| Total process tree RSS incl. Chromium (startup) | 479.2 MB | 532.9 MB | **10.1% less** |
| Total process tree RSS incl. Chromium (workflow) | 507.1 MB | 571.3 MB | **11.2% less** |
| Workflow: goto + fill + click + read + title + screenshot | **161 ms** | 248 ms | **35% faster** |
| `goto()` median latency (15 local navigations) | 14.3 ms | 12.5 ms | 1.8 ms slower |
| `text_content` + `fill` + `input_value` | **445 ops/s** | 350 ops/s | **27% faster** |

**About the “60% less RAM” goal:** the claim holds for the **automation/driver layer** — RWebly uses
~36 MB where Playwright uses ~118 MB (−69%), because there is no Node driver. Chromium itself still
accounts for ~420–480 MB of the process tree; including the browser, RWebly measured 10–11% lower
total RSS in this suite. We report both numbers instead of hiding the browser. Results depend on OS,
browser build and page content — run `python benchmarks/benchmark.py` on your hardware.

## No script injection — what that means

RWebly never registers `Page.addScriptToEvaluateOnNewDocument` or
`Page.addScriptToEvaluateOnLoad`, never creates isolated utility worlds for stealth patches, and
never evaluates JavaScript during page creation or navigation. The test-suite spies on every CDP
command sent during `new_page`, `goto`, `reload` and back/forward navigation and asserts that
`Runtime.evaluate` / `Runtime.callFunctionOn` / script registration are absent.

* **`navigator.webdriver`** — RWebly launches Chromium **without** `--enable-automation` and passes
  `--disable-blink-features=AutomationControlled` by default (`stealth=True`). Verified in real
  browsers: `navigator.webdriver === false` and `typeof navigator.webdriver === "boolean"`. This is a
  browser launch flag, not a JavaScript property override. Set `stealth=False` to remove the flag.
* **User agent** — RWebly does not spoof or rewrite `navigator.userAgent`. Headless Chromium reports
  its genuine `HeadlessChrome/…` token; pass `user_agent="…"` if you want a custom UA.
* **Page JavaScript** — `page.evaluate(...)` runs only when *you* call it. Element actions use
  transient `Runtime.callFunctionOn` helpers on demand (to measure a rect, check visibility, focus a
  field) and read attributes through the DOM domain. These helpers do not define globals, patch
  built-ins, or persist across navigations.
* **`goto()` refuses `javascript:` and `vbscript:` URLs** so a navigation string cannot silently run
  script.

## Installation

```bash
pip install rwebly
```

Requires **Python 3.9+** and an installed Chromium-based browser (Chrome, Chromium, Microsoft Edge
or Brave). RWebly locates it automatically, including browsers downloaded by Playwright
(`~/.cache/ms-playwright`, `%LOCALAPPDATA%\ms-playwright`). Builds are abi3 wheels for
Windows, Linux and macOS.

> **Containers / CI on Linux:** if Chromium's sandbox is unavailable (for example AppArmor-restricted
> Ubuntu 24.04 runners or Docker running as root), set `RWEBLY_NO_SANDBOX=1` (or pass `--no-sandbox`
> in `args`) to let RWebly add `--no-sandbox`. The default keeps Chromium's sandbox enabled.

<details>
<summary>Build from source</summary>

```bash
python -m pip install "maturin>=1.8,<2" websockets
python -m pip install -e . --no-build-isolation   # or: maturin build --release
```

You need a Rust toolchain (stable) for the small PyO3 helper crate.
</details>

## Quick start

### Launching browsers

```python
import rwebly

# First browser found (Chrome → Chromium → Edge → Brave)
browser = await rwebly.launch()

# Pick a family, an explicit executable, or a custom profile
browser = await rwebly.launch(channel="chromium", headless=True)
browser = await rwebly.launch(channel="msedge", headless=False, viewport=(1440, 900))
browser = await rwebly.launch("/path/to/chrome", args=["--lang=vi-VN"], user_data_dir="./profile")

# Page/context defaults
browser = await rwebly.launch(
    viewport={"width": 1280, "height": 720, "device_scale_factor": 2},
    locale="en-US",
    timezone="Asia/Ho_Chi_Minh",
    user_agent="MyBot/1.0",
    extra_headers={"X-Automation": "rwebly"},
    proxy="http://127.0.0.1:8080",
)
```

List what RWebly can find without launching anything:

```bash
rwebly browsers
rwebly browsers --json --all
python -m rwebly browsers
```

### Pages, navigation and evaluation

```python
async with await rwebly.launch() as browser:
    page = await browser.new_page()
    result = await page.goto("https://example.com", wait_until="load")  # load | domcontentloaded | networkidle | commit | none
    print(result.status, result.ok, page.url)

    await page.set_content("<h1 id='h'>Hello</h1>")
    assert await page.title() == ""
    assert await page.evaluate("1 + 2") == 3
    assert await page.evaluate("({sum: 1 + 1})") == {"sum": 2}
    assert await page.evaluate("(arg) => arg.x * 2", {"x": 21}) == 42
    assert await page.evaluate("async () => await Promise.resolve('ok')") == "ok"

    await page.wait_for_load_state("networkidle")
    await page.wait_for_url("**/dashboard")
    await page.wait_for_timeout(200)
    await page.go_back()
    await page.go_forward()
    await page.reload(ignore_cache=True)
```

Evaluate supports expressions (`"document.title"`), function expressions (`"() => ..."`, `"x => x * 2"`,
`async (ms) => ...`), JSON-serializable arguments, promises, `NaN`/`Infinity`/`BigInt`, and raises
`JavaScriptError` with CDP exception details when the page throws.

### DOM, ElementHandle and Locator

```python
heading = await page.query_selector("h1")            # ElementHandle | None
items = await page.query_selector_all(".item")       # list[ElementHandle]
locator = page.locator(".item").first               # lazy: re-queries on every action

assert await page.locator(".item").count() == 5
assert await page.locator(".item").nth(2).text_content() == "Item 2"
assert await page.locator(".item").last.inner_text() == "Item 4"

await page.click("#submit")
await page.dblclick("#row")
await page.hover("#menu")
await page.fill("#email", "dev@example.com")
await page.type("#search", "rwebly", delay=0.02)
await page.press("#search", "Control+A")
await page.press("#search", "Backspace")
await page.select_option("#country", label="Vietnam")   # or value=... / index=...
await page.set_input_files("#avatar", ["a.png", "b.png"])

assert await page.is_visible("#result")
assert await page.is_enabled("#submit")
assert await page.is_checked("#agree")
assert await page.get_attribute("#link", "href") == "https://example.com"
assert await page.input_value("#email") == "dev@example.com"
```

`Locator` waits for the element to reach the requested state (default `attached`; actions such as
`click`/`hover` wait for visibility). `ElementHandle` acts immediately and raises
`ElementNotVisibleError` or `StaleElementError` when the node is hidden or detached.

### Dialogs, console, page errors and raw CDP events

```python
async def on_dialog(dialog: rwebly.Dialog) -> None:
    print(dialog.type, dialog.message, dialog.default_prompt)
    if dialog.type == "prompt":
        await dialog.accept("RWebly")
    else:
        await dialog.accept()          # or await dialog.dismiss()

page.on("dialog", on_dialog)
page.on("console", lambda msg: print(f"[{msg.type}] {msg.text}", msg.args))
page.on("pageerror", lambda err: print("uncaught:", err.message))

# Any raw CDP event (and "*") reaches handlers with the params dict
page.on("Network.requestWillBeSent", lambda params: print(params["request"]["url"]))
page.off("console", handler)
```

If no dialog handler is registered (or the handler does not accept/dismiss), the dialog is dismissed
automatically so the page never hangs. `page.console_messages` and `page.page_errors` keep bounded
histories (500 / 200 entries).

### Browser contexts, cookies and emulation

```python
context = await browser.new_context(locale="vi-VN", timezone="Asia/Ho_Chi_Minh")
page = await context.new_page(viewport=(390, 844), user_agent="Mobile/1.0")

await page.set_cookie("session", "abc", url="https://example.com/", http_only=True, same_site="lax")
await context.add_cookies([{"name": "theme", "value": "dark", "url": "https://example.com/"}])
print(await page.cookies(), await context.cookies())

await page.set_viewport(1024, 768)
await page.set_extra_headers({"X-Trace": "123"})
await page.set_locale("ja-JP")
await page.set_timezone("Asia/Tokyo")
await page.delete_cookies("session")      # defaults to the current origin's scope
await page.clear_cookies()
await context.close()                     # disposes the incognito context
```

### Screenshots and PDF

```python
png = await page.screenshot(path="page.png")                    # PNG bytes + file
await page.screenshot(format="jpeg", quality=80)                # jpeg / webp
await page.screenshot(full_page=True)                           # full scrollable page
await page.screenshot(clip={"x": 0, "y": 0, "width": 640, "height": 360})
await page.locator("#chart").screenshot("chart.png")            # element clip
pdf = await page.pdf(path="report.pdf", format="A4", landscape=True,
                     margin={"top": 0.4, "bottom": 0.4, "left": 0.4, "right": 0.4})
```

### Waiting

```python
await page.wait_for_selector(".result", state="visible", timeout=10)
await page.wait_for_function("() => document.querySelectorAll('.row').length > 10")
await page.wait_for_url("**/done")
await page.wait_for_load_state("networkidle")
await page.wait_for_timeout(250)

async with page.expect_navigation(wait_until="load", timeout=15) as navigation:
    await page.click("#submit")
    await navigation
```

### Connect to an already running browser

```python
browser = await rwebly.connect(port=9222)                 # GET http://127.0.0.1:9222/json/version then attach
browser = await rwebly.connect(ws_endpoint="ws://127.0.0.1:9222/devtools/browser/<id>")
browser = await rwebly.connect(port=9222, auto_attach=False)
await browser.close()                                     # disconnects; does NOT kill the external browser
```

### Command line interface

```bash
rwebly browsers --json
rwebly title https://example.com --channel chromium
rwebly eval https://example.com "document.title"
rwebly screenshot https://example.com shot.png --full-page
rwebly pdf https://example.com page.pdf
```

Add `--headed`, `--executable PATH`, `--width`, `--height`, `--timeout` to any browser command.
Errors print `rwebly: error: …` and exit with status `2`.

## Architecture

<p align="center">
  <img src="assets/architecture.svg" alt="RWebly architecture: Python async API → CDPConnection over WebSocket → Chrome. Rust PyO3 helper for discovery." width="860">
</p>

* **`rwebly._core` (Rust, PyO3 abi3-py39)** — browser discovery across Windows/macOS/Linux (registry-free
  standard paths, environment variables, Playwright cache, optional extra paths), channel
  normalisation, and `DevToolsActivePort` parsing.
* **`rwebly.cdp`** — `CDPConnection`: one WebSocket, JSON-RPC command ids with futures, event backlog,
  waiter contexts registered before the triggering action, handlers, timeouts, clean close.
* **`rwebly.browser`** — process lifecycle with ephemeral `--remote-debugging-port=0`, unique profile
  directory, launch-flag hygiene, contexts, targets, graceful shutdown and profile cleanup.
* **`rwebly.page` / `rwebly.element`** — page/context/session logic, navigation, DOM, input, cookies,
  emulation, dialogs, media, `ElementHandle` and `Locator`.

More detail: [`docs/architecture.md`](docs/architecture.md).

## Installation and packaging facts

* Package name: `rwebly` · import name: `rwebly` · version `1.0.0`
* Runtime dependency: `websockets>=12` only
* Type hints: fully typed Python with `py.typed` and `_core.pyi` stubs
* Build backend: `maturin` (wheel + sdist)
* License: MIT

## Development and testing

```bash
python -m pip install -e . --no-build-isolation
python -m pip install pytest pytest-asyncio hypothesis playwright psutil Pillow PyYAML pytest-cov
python -m pytest -q                       # 340+ tests, real browser integration included
python benchmarks/benchmark.py --runs 3   # RWebly vs Playwright, writes benchmarks/results/
python scripts/generate_assets.py         # deterministic SVG/PNG assets + manifests
python scripts/check_release.py           # release readiness gate
```

The test-suite covers the Rust helpers, a mock CDP WebSocket server, real browser navigation,
DOM/input/cookies/contexts/dialogs/console/screenshots/PDF, the CLI, security properties (loopback
binding, no hidden evaluation, injection-safe selectors), stress cycles and packaging metadata.
See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/development.md`](docs/development.md).

## Frequently asked questions (FAQ)

**Is RWebly a Playwright or Selenium replacement?**
Yes for common automation — navigation, DOM queries, clicks/typing, forms, cookies, contexts,
dialogs, console/errors, screenshots, PDF and network-idle waits. It does not implement Playwright's
full feature surface (for example codegen/tracing, request interception mocks, WebKit/Firefox,
multi-tab frame APIs or component testing). See [`docs/migration.md`](docs/migration.md).

**Does RWebly hide automation from websites?**
RWebly avoids the obvious automation signal without touching page JavaScript: it never passes
`--enable-automation` and disables `AutomationControlled` via a launch flag, so
`navigator.webdriver` is `false`. It does **not** ship a fingerprint-spoofing stealth suite, and it
does not patch `navigator`, Canvas, WebGL or plugins. For stronger evasion you would need a
dedicated stealth layer; RWebly will not pretend one is built in.

**Why is `navigator.userAgent` showing `HeadlessChrome`?**
Because that is the real user agent of headless Chromium and RWebly does not rewrite it. Pass
`user_agent="…"` to `launch()`, `new_page()` or call `page.set_user_agent(...)` to override it.

**Does RWebly inject scripts into the pages I visit?**
No. Page creation and navigation emit no `Page.addScriptToEvaluateOnNewDocument` and no
`Runtime.evaluate`. `evaluate()` runs JavaScript only when you call it. Element helpers are
transient `Runtime.callFunctionOn` calls created on demand and released immediately.

**How can it use less RAM than Playwright if both run Chromium?**
Chromium is the same size in both. RWebly removes the Node.js driver process (~74–77 MB RSS) and
keeps the Python process smaller, cutting automation-layer memory by ~69% in our benchmark. The
whole process tree, including Chromium, measured 10–11% lower. Raw data:
[`benchmarks/results/latest.md`](benchmarks/results/latest.md).

**Which Python versions and platforms are supported?**
CPython 3.9–3.13 on Windows, Linux and macOS. The extension uses PyO3 abi3-py39 so one wheel per
platform serves all supported Python versions.

**How do I use a specific browser or a Playwright-downloaded Chromium?**
`await rwebly.launch(channel="chromium")` searches the Playwright cache automatically. Use
`channel="msedge"`, `"chrome"` or `"brave"`, or pass `executable_path=` explicitly. Run
`rwebly browsers` to see what was found.

**Can I attach to Chrome that is already running?**
Yes: start Chrome with `--remote-debugging-port=9222` and call `await rwebly.connect(port=9222)`.
Closing that `Browser` disconnects without stopping Chrome.

**Does it work on pages with strict Content Security Policy?**
Yes. `Runtime.evaluate` and `Runtime.callFunctionOn` are CDP debugger operations and are not subject
to page CSP; RWebly does not add inline scripts to the page.

**Why Rust?**
Discovery and `DevToolsActivePort` polling are tiny, frequently executed native operations; the
Rust `_core` keeps them fast and dependency-free while Python owns the readable async protocol and
ergonomics. Everything else is pure Python you can audit.

**License?**
MIT — free for commercial and open-source use.

## Developed by MintSource

RWebly is designed, built and maintained by **[MintSource](https://mintsource.dev/?utm_source=github&utm_medium=readme&utm_campaign=rwebly&utm_content=developer)**,
an independent software studio that ships focused developer tools and Rust-accelerated Python
libraries.

* Website: [mintsource.dev](https://mintsource.dev/?utm_source=github&utm_medium=readme&utm_campaign=rwebly&utm_content=website)
* Rust project catalogue: [mintsource.dev/categories/rust-projects-libraries](https://mintsource.dev/categories/rust-projects-libraries?utm_source=github&utm_medium=readme&utm_campaign=rwebly&utm_content=catalogue)
* Hire MintSource: [mintsource.dev/jobs](https://mintsource.dev/jobs?utm_source=github&utm_medium=readme&utm_campaign=rwebly&utm_content=services)
* GitHub: [coffeecms](https://github.com/coffeecms)

Sibling project: [`ropenpyxl`](https://github.com/coffeecms/ropenpyxl) — ultra-fast Rust Excel reader
and writer for Python.

If RWebly saves you memory or a Node dependency, star the repository and share the benchmark with
your team.

## License

[MIT](LICENSE) © 2026 MintSource.
