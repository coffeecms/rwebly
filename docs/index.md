---
title: RWebly — lightweight async CDP browser automation for Python (Playwright alternative)
description: RWebly is a lightweight async Chrome DevTools Protocol browser automation library for Python — no Node driver, no Selenium, no injected scripts, with a Rust PyO3 core. A memory-efficient Playwright alternative by MintSource (mintsource.dev); source at github.com/coffeecms/rwebly.
keywords: rwebly, Chrome DevTools Protocol, CDP, Python browser automation, Playwright alternative, Selenium alternative, async headless Chrome, Rust PyO3, navigator.webdriver, MintSource
---

# RWebly documentation

**RWebly** is a lightweight, async browser automation library for Python that speaks the **Chrome
DevTools Protocol (CDP)** directly over a WebSocket. There is no Node.js driver, no Selenium
WebDriver, no browser extension and **no script injection** into the pages you visit.

**Developed and maintained by [MintSource](https://mintsource.dev/?utm_source=docs&utm_medium=home&utm_campaign=rwebly&utm_content=intro)** ·
source code at [github.com/coffeecms/rwebly](https://github.com/coffeecms/rwebly).

![RWebly social preview](https://raw.githubusercontent.com/coffeecms/rwebly/main/assets/social-preview.png)

## Install

```bash
pip install rwebly
```

Requires Python 3.9+ and any installed Chrome, Chromium, Microsoft Edge or Brave. RWebly finds it
automatically, including Playwright's downloaded Chromium.

## Five-minute tour

```python
import asyncio
import rwebly


async def main() -> None:
    async with await rwebly.launch() as browser:
        page = await browser.new_page()
        await page.goto("https://example.com")

        print(await page.title())                         # 'Example Domain'
        assert await page.evaluate("navigator.webdriver") is False

        await page.set_content("<h1 id='h'>Hi</h1><input id='name'><button id='go' onclick=\"document.getElementById('h').textContent='Clicked'\">Go</button>")
        await page.fill("#name", "RWebly")
        await page.click("#go")
        print(await page.text_content("#h"))              # 'Clicked'

        await page.screenshot("example.png")
        await page.pdf("example.pdf")


asyncio.run(main())
```

## Why teams pick RWebly

| | RWebly | Playwright | Selenium |
|---|---|---|---|
| Runtime architecture | Direct CDP WebSocket | Node.js driver + CDP | WebDriver + driver binary |
| Extra driver process | None | ~75 MB RSS | driver process |
| Scripts injected into pages | None | Init scripts | WebDriver agent |
| `navigator.webdriver` | `false` by default | `true` by default | `true` |
| Runtime dependency | `websockets>=12` | `playwright`, driver | `selenium`, driver |

### Measured results (median of 3 runs, same Chromium binary)

| Metric | RWebly | Playwright | Difference |
|---|---:|---:|---:|
| Driver layer RSS (Python + driver, browser excluded) | **36.0 MB** | 117.7 MB | **−69.5%** |
| Total process tree RSS incl. Chromium (workflow) | 507.1 MB | 571.3 MB | −11.2% |
| Workflow: goto + fill + click + read + title + screenshot | **161 ms** | 248 ms | **35% faster** |
| `goto()` median latency | 14.3 ms | 12.5 ms | 1.8 ms slower |
| `text_content` + `fill` + `input_value` | **445 ops/s** | 350 ops/s | **27% faster** |

Read the full methodology, caveats and raw tables in [Performance & benchmarks](performance.md).

## No script injection

RWebly never registers `Page.addScriptToEvaluateOnNewDocument`, never creates stealth utility
worlds, and never evaluates JavaScript while opening or navigating a page. `navigator.webdriver` is
`false` because Chromium is launched without `--enable-automation` and with
`--disable-blink-features=AutomationControlled` — a real browser boolean, not a JavaScript override.
RWebly is **not** a fingerprint-spoofing stealth suite: it does not patch navigator, Canvas or
WebGL, and headless Chromium keeps its genuine `HeadlessChrome` user agent unless you set one.

## Where to go next

* [Migration guide](migration.md) — Playwright and Selenium equivalents, differences and limits.
* [Architecture](architecture.md) — how the Rust core, CDP transport and Page/Element layers fit together.
* [API reference](api.md) — `launch`, `connect`, `Browser`, `BrowserContext`, `Page`, `ElementHandle`, `Locator`, `Dialog`, `CDPConnection`.
* [Performance & benchmarks](performance.md) — measured memory and latency, and how to reproduce them.
* [Development & MintSource](development.md) — testing, release process, and the studio behind RWebly.
* [Tiếng Việt](vi/README.md) — hướng dẫn nhanh bằng tiếng Việt.

## Quick command line

```bash
rwebly browsers
rwebly title https://example.com
rwebly eval https://example.com "document.title"
rwebly screenshot https://example.com shot.png --full-page
rwebly pdf https://example.com page.pdf
```

## License

MIT © 2026 [MintSource](https://mintsource.dev/?utm_source=docs&utm_medium=home&utm_campaign=rwebly&utm_content=license).
