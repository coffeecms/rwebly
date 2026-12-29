"""Capture viewport, full-page, clipped and element screenshots plus a PDF."""

from __future__ import annotations

import asyncio
from pathlib import Path

import rwebly

HTML = """
<!doctype html>
<html>
  <head>
    <title>Report</title>
    <style>
      body { font-family: sans-serif; margin: 0; color: #0f172a; }
      header { background: #0f766e; color: white; padding: 48px; }
      section { padding: 48px; height: 520px; border-bottom: 1px solid #cbd5e1; }
      #chart { width: 360px; height: 180px; background: linear-gradient(90deg, #2dd4bf, #fbbf24); border-radius: 16px; }
    </style>
  </head>
  <body>
    <header><h1>Quarterly report</h1></header>
    <section><h2>Revenue</h2><div id="chart"></div></section>
    <section><h2>Notes</h2><p>Generated with RWebly — direct CDP, no Node driver.</p></section>
  </body>
</html>
"""


async def main() -> None:
    out = Path(__file__).resolve().parent / "output"
    out.mkdir(exist_ok=True)
    async with await rwebly.launch(viewport=(1024, 700)) as browser:
        page = await browser.new_page()
        await page.set_content(HTML)
        await page.screenshot(out / "viewport.png")
        await page.screenshot(out / "full-page.png", full_page=True)
        await page.screenshot(out / "clip.png", clip=(0, 0, 420, 200))
        await page.locator("#chart").screenshot(out / "chart.png")
        pdf = await page.pdf(out / "report.pdf", format="A4", landscape=False, print_background=True)
        print("PDF bytes:", len(pdf))
        print("Screenshots written to:", out)
        for file in sorted(out.iterdir()):
            print(f"  {file.name}: {file.stat().st_size} bytes")


if __name__ == "__main__":
    asyncio.run(main())
