"""DOM queries, ElementHandle reads and lazy Locators on a self-contained page."""

from __future__ import annotations

import asyncio

import rwebly

HTML = """
<!doctype html>
<html>
  <head><title>RWebly DOM example</title></head>
  <body>
    <h1 id="title">Products</h1>
    <ul id="list">
      <li class="item" data-id="1">Keyboard</li>
      <li class="item" data-id="2">Mouse</li>
      <li class="item" data-id="3">Monitor</li>
    </ul>
    <input id="search" value="initial">
    <button id="add" onclick="
      const li = document.createElement('li');
      li.className = 'item';
      li.dataset.id = '4';
      li.textContent = 'Webcam';
      document.getElementById('list').appendChild(li);
    ">Add</button>
  </body>
</html>
"""


async def main() -> None:
    async with await rwebly.launch() as browser:
        page = await browser.new_page()
        await page.set_content(HTML)

        heading = await page.query_selector("#title")
        assert heading is not None
        print("heading:", await heading.text_content(), "| tag:", await heading.evaluate("el => el.tagName"))

        items = await page.query_selector_all("#list .item")
        print("items:", [await item.text_content() for item in items])

        locator = page.locator(".item")
        print("count before:", await locator.count())
        print("first/last:", await locator.first.text_content(), "/", await locator.last.text_content())
        print("second attr:", await page.get_attribute("#list .item:nth-child(2)", "data-id"))

        await page.click("#add")
        await page.wait_for_function("() => document.querySelectorAll('.item').length === 4")
        print("count after:", await locator.count(), "| last:", await locator.last.text_content())

        await page.fill("#search", "webcam")
        print("search value:", await page.input_value("#search"))
        print("box:", await locator.first.bounding_box())


if __name__ == "__main__":
    asyncio.run(main())
