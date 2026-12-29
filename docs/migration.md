---
title: Migration guide — from Playwright or Selenium to RWebly
description: Translate Playwright (async/sync) and Selenium code to RWebly's direct CDP API, understand naming differences, and see what RWebly 1.0 deliberately does not implement.
keywords: playwright to rwebly, selenium to rwebly, playwright alternative Python, selenium alternative Python, migration browser automation
---

# Migration guide

RWebly's API borrows the ergonomics of Playwright (`browser.new_page()`, `page.locator(...)`,
`page.expect_navigation()`, `Locator.first/last/nth`) while staying explicit about the CDP
primitives underneath. This guide maps common calls and lists the gaps so you can scope a migration
honestly.

## From Playwright (async API)

Most method names and semantics line up:

| Playwright (Python async) | RWebly |
|---|---|
| `async with async_playwright() as p: browser = await p.chromium.launch()` | `browser = await rwebly.launch()` (async context manager supported) |
| `browser.new_page()` | `await browser.new_page()` |
| `browser.new_context(viewport=..., locale=...)` | `await browser.new_context(viewport=..., locale=...)` |
| `page.goto(url, wait_until="networkidle")` | `await page.goto(url, wait_until="networkidle")` |
| `page.set_content(html)` | `await page.set_content(html)` |
| `page.locator(sel).click()` | `await page.locator(sel).click()` |
| `page.locator(sel).fill(value)` | `await page.locator(sel).fill(value)` |
| `page.get_by_role(...)` / `get_by_text(...)` | use CSS selectors (`:has-text()`, `[role=...]`, `:has()`) or evaluate |
| `page.evaluate("() => document.title")` | `await page.evaluate("() => document.title")` |
| `page.on("dialog", handler)` | `page.on("dialog", handler)` — same auto-dismiss-if-unhandled contract |
| `page.on("console", ...)`, `page.on("pageerror", ...)` | same event names |
| `page.expect_navigation()` | same, context manager and awaitable |
| `page.wait_for_selector(sel, state="visible")` | same |
| `page.screenshot(path=..., full_page=True)` | `await page.screenshot(path=..., full_page=True)` |
| `page.pdf(...)` | `await page.pdf(...)` |
| `context.cookies()` / `context.add_cookies([...])` | same, plus `context.set_cookie(...)` |
| `page.set_extra_http_headers({...})` | `await page.set_extra_headers({...})` |
| `page.set_viewport_size({"width": .., "height": ..})` | `await page.set_viewport(w, h)` or mapping |
| `await browser.close()` | same; temporary profile removed |
| `await browser.new_browser_cdp_session()` | `browser.connection` is already a `CDPConnection`; use `await browser.connection.send(...)` or `page._send(...)` |

### Differences to plan for

* **No sync API.** RWebly is asyncio-only; wrap with `asyncio.run` or an existing async framework.
* **No bundled browser download.** RWebly finds installed Chrome/Chromium/Edge/Brave or Playwright's
  cache. Run `rwebly browsers` to confirm what it sees.
* **Chromium only.** No Firefox/WebKit.
* **Function arguments.** `page.evaluate(fn, arg)` passes one JSON-serializable value. Use an
  object/array for multiple values: `page.evaluate("(arg) => arg.a + arg.b", {"a": 1, "b": 2})`.
* **No automatic waiting on every action for handles.** `Locator` actions wait for visibility;
  `ElementHandle` operations act on the node immediately and raise `ElementNotVisibleError` /
  `StaleElementError` rather than waiting.
* **`stealth` default.** RWebly launches with `--disable-blink-features=AutomationControlled`;
  pass `stealth=False` for plain Chromium flags. Playwright's `ignore_default_args=["--enable-automation"]`
  has no direct equivalent because RWebly already omits `--enable-automation`.
* **Explicit waiting after clicks.** Use `expect_navigation()` for full navigations or SPA waits via
  `wait_for_url` / `wait_for_function`.
* **Not implemented in 1.0:** route interception and request mocking, HAR/tracing/video, codegen,
  `add_init_script`, component testing, mobile device presets (set viewport flags manually),
  frame/iframe helpers, multiple pages/popups events, downloads API, `get_by_*` locators,
  `select_option` returning handles, Playwright's accessibility snapshot. Raw CDP remains available
  through `browser.connection` and `page.connection` for anything not wrapped.

### Playwright comparison snippet

Before (Playwright):

```python
from playwright.async_api import async_playwright

async with async_playwright() as pw:
    browser = await pw.chromium.launch(headless=True)
    context = await browser.new_context(viewport={"width": 1280, "height": 720})
    page = await context.new_page()
    await page.goto("https://example.com")
    title = await page.title()
    webdriver = await page.evaluate("navigator.webdriver")
    await browser.close()
```

After (RWebly):

```python
import rwebly

async with await rwebly.launch(headless=True, viewport=(1280, 720)) as browser:
    page = await browser.new_page()
    await page.goto("https://example.com")
    title = await page.title()
    webdriver = await page.evaluate("navigator.webdriver")   # False
```

## From Selenium

| Selenium | RWebly |
|---|---|
| `webdriver.Chrome(options=...)` | `await rwebly.launch(channel="chrome")` |
| `driver.get(url)` | `await page.goto(url)` |
| `driver.find_element(By.CSS_SELECTOR, "x")` | `await page.locator("x")` / `await page.query_selector("x")` |
| `element.click()` | `await locator.click()` — real CDP mouse events, scrolls into view |
| `element.send_keys("text")` | `await locator.fill("text")` or `await locator.type("text")` |
| `WebDriverWait(driver, 10).until(EC…, el)` | `await page.wait_for_selector("x", timeout=10)` |
| `Select(el).select_by_visible_text("Blue")` | `await page.select_option("#el", label="Blue")` |
| `driver.switch_to.alert.accept()` | `page.on("dialog", handler)` with `await dialog.accept()` |
| `driver.get_cookies()` / `add_cookie()` | `await page.cookies()`, `await page.set_cookie(...)` |
| `driver.execute_script("return …")` | `await page.evaluate("…")` |
| `driver.save_screenshot(path)` | `await page.screenshot(path=...)` |
| `driver.quit()` | `await browser.close()` |

With Selenium, `navigator.webdriver` is `true` because WebDriver is present in the page; RWebly does
not inject a WebDriver agent, so the property stays `false` in default launches. Both Selenium
Grid capabilities and WebDriver BiDi features are outside RWebly's scope.

## Choosing RWebly vs staying

RWebly is a good fit when you want a small async dependency, direct CDP access, low driver memory,
real input events and no script injection. Stay on Playwright if you need its full
tooling (codegen, trace viewer, test runner, network mocking, Firefox/WebKit, frames, mobile presets).
If a feature is missing in RWebly, the raw `CDPConnection` is documented in the
[API reference](api.md) so you can send protocol commands directly.
