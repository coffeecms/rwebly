"""Forms, keyboard input, select options, checkboxes and file uploads."""

from __future__ import annotations

import asyncio
from pathlib import Path

import rwebly

HTML = """
<!doctype html>
<html>
  <head><title>Signup</title></head>
  <body>
    <form id="form" onsubmit="event.preventDefault(); document.getElementById('result').textContent =
      document.getElementById('name').value + ' | ' + document.getElementById('country').value + ' | ' + document.getElementById('agree').checked;">
      <input id="name" name="name">
      <select id="country">
        <option value="vn">Vietnam</option>
        <option value="jp">Japan</option>
        <option value="de">Germany</option>
      </select>
      <input id="agree" type="checkbox">
      <input id="files" type="file" multiple>
      <button id="submit" type="submit">Sign up</button>
    </form>
    <div id="result"></div>
    <div id="keys"></div>
  </body>
  <script>
    document.addEventListener('keydown', (event) => {
      document.getElementById('keys').textContent += event.key + (event.ctrlKey ? '+ctrl' : '') + ' ';
    });
  </script>
</html>
"""


async def main() -> None:
    sample = Path(__file__).resolve().parent / "sample-upload.txt"
    sample.write_text("uploaded by the RWebly forms example\n", encoding="utf-8")
    try:
        async with await rwebly.launch() as browser:
            page = await browser.new_page()
            await page.set_content(HTML)
            await page.fill("#name", "Nguyễn Văn A")
            await page.select_option("#country", label="Japan")
            await page.click("#agree")
            await page.set_input_files("#files", sample)
            print("file:", await page.evaluate("document.getElementById('files').files[0].name"))
            await page.press("#name", "Control+A")
            await page.type("#name", "Tran B")
            print("keys:", await page.text_content("#keys"))
            await page.click("#submit")
            print("result:", await page.text_content("#result"))
            assert await page.is_checked("#agree")
    finally:
        sample.unlink(missing_ok=True)


if __name__ == "__main__":
    asyncio.run(main())
