"""Minimal RWebly quickstart: launch, navigate, read, verify and screenshot."""

from __future__ import annotations

import asyncio
from pathlib import Path

import rwebly


async def main() -> None:
    out = Path(__file__).resolve().parent / "quickstart.png"
    async with await rwebly.launch(headless=True, viewport=(1280, 720)) as browser:
        page = await browser.new_page()
        result = await page.goto("https://example.com", wait_until="load")
        print(f"status={result.status} ok={result.ok} url={page.url}")
        print("title:", await page.title())
        print("heading:", await page.text_content("h1"))
        print("navigator.webdriver:", await page.evaluate("navigator.webdriver"))
        await page.screenshot(out)
        print("screenshot:", out, "browser:", browser.browser_version)


if __name__ == "__main__":
    asyncio.run(main())
