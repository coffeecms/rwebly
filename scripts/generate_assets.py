#!/usr/bin/env python3
"""Generate RWebly brand assets (SVG + PNG) and asset manifests.

Usage::

    python scripts/generate_assets.py

Everything is deterministic: rerunning the script produces identical files.
Requires Pillow (``python -m pip install Pillow``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
TESTS_ASSETS = ROOT / "tests" / "assets"

NAVY = (11, 18, 32)
NAVY_LIGHT = (19, 30, 52)
TEAL = (45, 212, 191)
TEAL_DARK = (13, 148, 136)
AMBER = (251, 191, 36)
WHITE = (248, 250, 252)
SLATE = (148, 163, 184)
INK = (15, 23, 42)


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = []
    if bold:
        candidates += [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
    else:
        candidates += [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _mono(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/System/Library/Fonts/Supplemental/Courier New.ttf",
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    box = draw.textbbox((0, 0), text, font=font)
    return int(box[2] - box[0])


LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-labelledby="title desc">
  <title id="title">RWebly logo</title>
  <desc id="desc">A rounded dark tile with a teal R monogram and amber cursor arrow, the lightweight Chrome DevTools Protocol automation library by MintSource.</desc>
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="512" y2="512" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#0f172a"/>
      <stop offset="1" stop-color="#134e4a"/>
    </linearGradient>
    <linearGradient id="accent" x1="120" y1="110" x2="400" y2="420" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#5eead4"/>
      <stop offset="1" stop-color="#14b8a6"/>
    </linearGradient>
    <filter id="shadow" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="0" dy="10" stdDeviation="10" flood-color="#020617" flood-opacity="0.45"/>
    </filter>
  </defs>
  <rect width="512" height="512" rx="112" fill="url(#bg)"/>
  <path d="M96 408c52-36 88-88 112-156 22-62 60-104 128-122" fill="none" stroke="#2dd4bf" stroke-opacity="0.28" stroke-width="10" stroke-linecap="round"/>
  <g filter="url(#shadow)">
    <path d="M138 392V120h126c68 0 112 38 112 98 0 44-24 76-64 90l82 84-74 0-68-76h-42v76h-72zm72-136h50c32 0 52-16 52-42 0-26-20-40-52-40h-50v82z" fill="url(#accent)"/>
    <path d="M330 318l70 28-32 18-18 34-20-80z" fill="#fbbf24" stroke="#0f172a" stroke-width="10" stroke-linejoin="round"/>
  </g>
  <circle cx="404" cy="112" r="22" fill="#2dd4bf" opacity="0.9"/>
  <circle cx="440" cy="160" r="10" fill="#fbbf24" opacity="0.9"/>
</svg>
"""

ARCHITECTURE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1040 420" role="img" aria-labelledby="title desc">
  <title id="title">RWebly architecture</title>
  <desc id="desc">Async Python code talks to the asyncio CDP WebSocket transport, which streams JSON-RPC to Chrome over the DevTools Protocol. A Rust PyO3 helper discovers browsers and reads DevToolsActivePort.</desc>
  <defs>
    <linearGradient id="panel" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#111c2e"/>
      <stop offset="1" stop-color="#0b1220"/>
    </linearGradient>
    <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0 0L10 5L0 10z" fill="#2dd4bf"/>
    </marker>
    <style>
      .box { fill: url(#panel); stroke: #1f3b4d; stroke-width: 2; rx: 18; }
      .title { font: 700 22px 'Segoe UI', Arial, sans-serif; fill: #f8fafc; }
      .body { font: 15px 'Segoe UI', Arial, sans-serif; fill: #94a3b8; }
      .code { font: 14px Consolas, 'DejaVu Sans Mono', monospace; fill: #5eead4; }
      .tag { font: 700 13px 'Segoe UI', Arial, sans-serif; fill: #0f172a; }
    </style>
  </defs>
  <rect width="1040" height="420" rx="28" fill="#0b1220"/>
  <text x="40" y="56" class="title">RWebly architecture — pure async CDP, zero page injection</text>
  <rect x="40" y="100" width="220" height="180" class="box"/>
  <text x="62" y="140" class="title">Your Python app</text>
  <text x="62" y="172" class="body">async / await API</text>
  <text x="62" y="198" class="code">launch() · Page · Locator</text>
  <text x="62" y="224" class="body">BrowserContext isolation</text>
  <text x="62" y="250" class="body">Playwright-style DX</text>
  <rect x="320" y="100" width="220" height="180" class="box"/>
  <text x="342" y="140" class="title">CDPConnection</text>
  <text x="342" y="172" class="body">asyncio WebSocket</text>
  <text x="342" y="198" class="code">websockets ≥ 12</text>
  <text x="342" y="224" class="body">JSON-RPC ids, events,</text>
  <text x="342" y="250" class="body">waiter contexts, backlog</text>
  <rect x="600" y="100" width="400" height="180" class="box"/>
  <text x="622" y="140" class="title">Chrome / Chromium / Edge</text>
  <text x="622" y="172" class="code">ws://127.0.0.1:&lt;ephemeral&gt;/devtools/browser/…</text>
  <text x="622" y="200" class="body">Page · Runtime · DOM · Network · Input · Emulation</text>
  <text x="622" y="226" class="body">Real mouse &amp; keyboard events, no stealth patches,</text>
  <text x="622" y="252" class="body">no Page.addScriptToEvaluateOnNewDocument</text>
  <line x1="260" y1="190" x2="316" y2="190" stroke="#2dd4bf" stroke-width="3" marker-end="url(#arrow)"/>
  <line x1="540" y1="190" x2="596" y2="190" stroke="#2dd4bf" stroke-width="3" marker-end="url(#arrow)"/>
  <rect x="40" y="314" width="490" height="70" class="box"/>
  <text x="62" y="344" class="title">Rust _core (PyO3, abi3-py39)</text>
  <text x="62" y="368" class="body">portable browser discovery · Playwright cache scan · DevToolsActivePort parser</text>
  <rect x="560" y="314" width="440" height="70" class="box"/>
  <text x="582" y="344" class="title">No Selenium · no Node driver</text>
  <text x="582" y="368" class="body">No --enable-automation by default → navigator.webdriver stays false</text>
</svg>
"""


def draw_logo_png(size: int = 512) -> Image.Image:
    scale = size / 512.0

    def s(value: float) -> float:
        return value * scale

    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    # Rounded gradient tile, painted scanline by scanline.
    for y in range(size):
        ratio = y / max(1, size - 1)
        color = tuple(int(NAVY[i] * (1 - ratio) + TEAL_DARK[i] * ratio * 0.55) for i in range(3))
        draw.line([(0, y), (size, y)], fill=(*color, 255))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(s(112)), fill=255)
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    tile.paste(image, (0, 0), mask)
    draw = ImageDraw.Draw(tile)
    # Decorative arc dots.
    draw.ellipse([s(382), s(90), s(426), s(134)], fill=(45, 212, 191, 230))
    draw.ellipse([s(430), s(150), s(450), s(170)], fill=(251, 191, 36, 230))
    # R letterform built from block shapes.
    left, top, right, bottom = s(138), s(120), s(376), s(392)
    thickness = s(72)
    teal = (45, 212, 191, 255)
    teal_soft = (94, 234, 212, 255)
    draw.rounded_rectangle([left, top, left + thickness, bottom], radius=int(s(8)), fill=teal_soft)
    # Bowl of the R.
    bowl_top, bowl_bottom = top, s(266)
    bowl_right = s(352)
    draw.rounded_rectangle([left, bowl_top, bowl_right, bowl_bottom], radius=int(s(64)), fill=teal)
    draw.rectangle([left + thickness, bowl_top + s(8), bowl_right - s(60), bowl_bottom - s(8)], fill=teal)
    inner_left, inner_top, inner_right, inner_bottom = left + thickness, bowl_top + thickness, bowl_right - thickness, bowl_bottom - thickness
    inner_fill = (16, 74, 78, 255)
    draw.rounded_rectangle([inner_left, inner_top, inner_right + s(30), inner_bottom + s(0)], radius=int(s(34)), fill=inner_fill)
    draw.rectangle([left + thickness, inner_top, inner_left + s(40), inner_bottom], fill=teal)
    # Leg of the R.
    draw.polygon(
        [(s(238), bowl_bottom - s(10)), (s(310), bowl_bottom - s(22)), (s(374), bottom), (s(292), bottom)],
        fill=teal,
    )
    # Amber cursor arrow.
    draw.polygon(
        [(s(330), s(318)), (s(400), s(346)), (s(368), s(364)), (s(350), s(398))],
        fill=(251, 191, 36, 255),
    )
    draw.line(
        [(s(330), s(318)), (s(400), s(346)), (s(368), s(364)), (s(350), s(398)), (s(330), s(318))],
        fill=(15, 23, 42, 255),
        width=int(s(8)),
        joint="curve",
    )
    return tile


def _write_social_preview() -> None:
    width, height = 1280, 640
    image = Image.new("RGB", (width, height), NAVY)
    draw = ImageDraw.Draw(image)
    # Soft diagonal bands.
    for offset in range(-height, width, 90):
        draw.polygon(
            [(offset, height), (offset + 42, height), (offset + 42 + height, 0), (offset + height, 0)],
            fill=(14, 25, 43),
        )
    # Right-hand glow circles.
    draw.ellipse([860, -220, 1560, 480], fill=(17, 54, 66))
    draw.ellipse([980, 250, 1460, 730], fill=(24, 45, 62))
    logo = draw_logo_png(176)
    image.paste(logo, (76, 72), logo)
    draw = ImageDraw.Draw(image)

    draw.text((276, 86), "RWebly", font=_font(64, bold=True), fill=WHITE)
    draw.text((280, 166), "Async DevTools Protocol automation for Python", font=_font(21), fill=TEAL)
    draw.text((76, 282), "No Node driver. No Selenium. No injected scripts.", font=_font(28, bold=True), fill=WHITE)
    draw.text(
        (76, 332),
        "Pure asyncio WebSocket talking directly to Chrome, Chromium and Edge.",
        font=_font(19),
        fill=SLATE,
    )
    bullets = [
        "Rust PyO3 core for browser discovery and DevToolsActivePort parsing",
        "Real CDP input, contexts, cookies, dialogs, PDF and screenshots",
        "navigator.webdriver stays false by default — no stealth patches",
        "Playwright-style async API with a small dependency footprint",
    ]
    y = 392
    for bullet in bullets:
        draw.ellipse([78, y + 9, 92, y + 23], fill=TEAL)
        draw.text((106, y), bullet, font=_font(18), fill=WHITE)
        y += 38
    # Right-side code card.
    card = [860, 76, 1230, 566]
    draw.rounded_rectangle(card, radius=22, fill=(7, 13, 25), outline=(31, 59, 77), width=2)
    draw.ellipse([884, 100, 900, 116], fill=(248, 113, 113))
    draw.ellipse([910, 100, 926, 116], fill=(251, 191, 36))
    draw.ellipse([936, 100, 952, 116], fill=(45, 212, 191))
    code_lines = [
        ("import asyncio", TEAL),
        ("import rwebly", TEAL),
        ("", SLATE),
        ("async def main():", WHITE),
        ("    async with await rwebly.launch() as b:", WHITE),
        ("        page = await b.new_page()", WHITE),
        ("        await page.goto(URL)", WHITE),
        ("        await page.screenshot('shot.png')", WHITE),
        ("        assert await page.evaluate(", WHITE),
        ("            'navigator.webdriver') is False", WHITE),
        ("        print(await page.title())", WHITE),
        ("", SLATE),
        ("asyncio.run(main())", WHITE),
    ]
    y = 150
    font = _mono(13)
    for line, color in code_lines:
        draw.text((884, y), line, font=font, fill=color)
        y += 28
    footer_font = _font(20)
    draw.text((76, 586), "github.com/coffeecms/rwebly  ·  MIT License", font=footer_font, fill=SLATE)
    credit = "Developed by MintSource — mintsource.dev"
    credit_width = _text_width(draw, credit, footer_font)
    draw.text((width - 76 - credit_width, 586), credit, font=footer_font, fill=AMBER)
    image.save(ASSETS / "social-preview.png", optimize=True)


def _write_manifest(path: Path, base: Path, files: Iterable[Path]) -> None:
    entries = []
    for file in sorted(files):
        data = file.read_bytes()
        entries.append(
            {
                "path": file.relative_to(ROOT).as_posix(),
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    payload = {
        "project": "rwebly",
        "version": "1.0.0",
        "developer": "MintSource",
        "base": base.relative_to(ROOT).as_posix(),
        "files": entries,
    }
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _write_text(path: Path, text: str) -> None:
    """Write UTF-8 text with LF line endings so hashes are identical on every OS."""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    TESTS_ASSETS.mkdir(parents=True, exist_ok=True)

    _write_text(ASSETS / "logo.svg", LOGO_SVG)
    _write_text(ASSETS / "architecture.svg", ARCHITECTURE_SVG)
    logo = draw_logo_png(512)
    logo.save(ASSETS / "logo.png", optimize=True)
    logo.resize((64, 64), Image.LANCZOS).save(ASSETS / "favicon.png", optimize=True)
    _write_social_preview()

    test_logo = logo.resize((96, 64), Image.LANCZOS).convert("RGB")
    test_logo.save(TESTS_ASSETS / "logo.png", optimize=True)

    _write_manifest(
        ASSETS / "manifest.json",
        ASSETS,
        [path for path in ASSETS.glob("*") if path.is_file() and path.name != "manifest.json"],
    )
    test_files = [path for path in TESTS_ASSETS.rglob("*") if path.is_file() and path.name != "manifest.json"]
    _write_manifest(TESTS_ASSETS / "manifest.json", TESTS_ASSETS, test_files)
    print("Assets generated:")
    for path in sorted(ASSETS.iterdir()):
        print(f"  {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
