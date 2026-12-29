"""Isolated BrowserContexts, cookies, emulation options and a dialog example."""

from __future__ import annotations

import asyncio

import rwebly

HTML = """
<!doctype html>
<html>
  <head><title>Cookies & Dialog</title></head>
  <body>
    <p id="ua"></p>
    <button id="ask" onclick="document.getElementById('answer').textContent = prompt('Your name?', 'Guest') || 'cancelled'">Ask</button>
    <p id="answer"></p>
    <script>
      document.getElementById('ua').textContent = navigator.userAgent + ' | ' + navigator.language;
    </script>
  </body>
</html>
"""


async def main() -> None:
    async with await rwebly.launch(locale="vi-VN", timezone="Asia/Ho_Chi_Minh") as browser:
        tenant_a = await browser.new_context(user_agent="TenantA/1.0")
        tenant_b = await browser.new_context(user_agent="TenantB/1.0")
        try:
            page_a = await tenant_a.new_page()
            page_b = await tenant_b.new_page()

            # Cookies are scoped to a context. Set one through the context API with a URL
            # that is reachable without network access (localhost path).
            await tenant_a.add_cookies([{"name": "tenant", "value": "A", "url": "http://127.0.0.1/"}])
            print("tenant A cookies:", [(c["name"], c["value"]) for c in await tenant_a.cookies()])
            print("tenant B cookies:", await tenant_b.cookies())

            await page_a.set_content(HTML)
            print("A identity:", await page_a.text_content("#ua"))
            await page_b.set_content(HTML)
            print("B identity:", await page_b.text_content("#ua"))

            async def on_dialog(dialog: rwebly.Dialog) -> None:
                print("dialog:", dialog.type, dialog.message, "default:", dialog.default_prompt)
                await dialog.accept("Lan")

            page_a.on("dialog", on_dialog)
            await page_a.click("#ask")
            await page_a.wait_for_timeout(150)
            print("prompt returned:", await page_a.text_content("#answer"))

            await page_b.set_viewport(390, 844, mobile=True, has_touch=True, device_scale_factor=2)
            print("B viewport:", page_b.viewport, "| inner:", await page_b.evaluate("[innerWidth, innerHeight]"))
        finally:
            await tenant_a.close()
            await tenant_b.close()


if __name__ == "__main__":
    asyncio.run(main())
