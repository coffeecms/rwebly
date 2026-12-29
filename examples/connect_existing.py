"""Connect to an existing Chrome/Chromium started with --remote-debugging-port=9222.

Start the browser yourself first, for example:

    chrome --remote-debugging-port=9222 --user-data-dir=/tmp/rwebly-attach

Then run this script. Closing the RWebly Browser disconnects without stopping Chrome.
"""

from __future__ import annotations

import asyncio

import rwebly


async def main() -> None:
    browser = await rwebly.connect(port=9222, auto_attach=True)
    try:
        print("connected to:", browser.browser_version)
        print("existing pages:", [page.url for page in browser.pages])
        page = await browser.new_page()
        try:
            await page.goto("https://example.com")
            print("title:", await page.title())
            print("navigator.webdriver:", await page.evaluate("navigator.webdriver"))
        finally:
            await page.close()
    finally:
        await browser.close()  # disconnects; the external browser keeps running


if __name__ == "__main__":
    asyncio.run(main())
