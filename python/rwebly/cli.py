"""Command line interface for RWebly.

Commands::

    rwebly browsers [--json] [--all]
    rwebly title URL [--channel chromium] [--headed]
    rwebly screenshot URL OUTPUT.png [--full-page]
    rwebly pdf URL OUTPUT.pdf
    rwebly eval URL "document.title"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from . import __version__, _core
from .browser import DEFAULT_VIEWPORT, discover_browsers, launch
from .errors import RWeblyError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rwebly",
        description="RWebly — lightweight async Chrome DevTools Protocol automation.",
    )
    parser.add_argument("--version", action="version", version=f"rwebly {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    browsers = sub.add_parser("browsers", help="list installed Chrome/Chromium/Edge/Brave browsers")
    browsers.add_argument("--json", action="store_true", help="emit JSON")
    browsers.add_argument("--channel", default=None, help="only show this browser family")
    browsers.add_argument("--all", action="store_true", help="include Playwright's headless shell")
    browsers.add_argument(
        "--no-playwright-cache",
        action="store_true",
        help="skip browsers stored in the Playwright cache",
    )

    title = sub.add_parser("title", help="open a URL and print the page title")
    title.add_argument("url")
    _add_browser_options(title)

    screenshot = sub.add_parser("screenshot", help="open a URL and capture a screenshot")
    screenshot.add_argument("url")
    screenshot.add_argument("output")
    screenshot.add_argument("--full-page", action="store_true")
    screenshot.add_argument("--format", default="png", choices=["png", "jpeg", "webp"])
    _add_browser_options(screenshot)

    pdf = sub.add_parser("pdf", help="open a URL and print it to PDF")
    pdf.add_argument("url")
    pdf.add_argument("output")
    _add_browser_options(pdf)

    evaluate = sub.add_parser("eval", help="open a URL and evaluate a JavaScript expression")
    evaluate.add_argument("url")
    evaluate.add_argument("expression")
    _add_browser_options(evaluate)
    return parser


def _add_browser_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--channel", default=None, help="chrome, chromium, msedge or brave (default: first found)")
    parser.add_argument("--executable", default=None, help="path to a Chrome/Chromium executable")
    parser.add_argument("--headed", action="store_true", help="launch a visible browser window")
    parser.add_argument("--width", type=int, default=DEFAULT_VIEWPORT[0])
    parser.add_argument("--height", type=int, default=DEFAULT_VIEWPORT[1])
    parser.add_argument("--timeout", type=float, default=30.0, help="navigation timeout in seconds")


async def _with_page(args: argparse.Namespace, callback: Any) -> Any:
    browser = await launch(
        args.executable,
        channel=None if args.executable else args.channel,
        headless=not args.headed,
        viewport=(args.width, args.height),
        command_timeout=max(args.timeout, 5.0),
    )
    try:
        page = await browser.new_page()
        await page.goto(args.url, timeout=args.timeout)
        return await callback(page)
    finally:
        await browser.close()


def _print_browsers(args: argparse.Namespace) -> int:
    channel = None
    if args.channel:
        channel = _core.normalize_browser_channel(args.channel)
        if channel is None:
            raise ValueError(f"unknown browser channel: {args.channel!r}")
    candidates = [
        item
        for item in discover_browsers(
            include_playwright_cache=not args.no_playwright_cache,
            include_headless_shell=args.all,
        )
        if channel is None or item.name == channel
    ]
    if args.json:
        print(json.dumps([{"name": c.name, "path": c.path, "source": c.source} for c in candidates], indent=2))
        return 0
    if not candidates:
        print("No matching browser found.")
        return 1
    for candidate in candidates:
        print(f"{candidate.name:22s} {candidate.source:18s} {candidate.path}")
    return 0


async def _run_async(args: argparse.Namespace) -> int:
    if args.command == "title":
        async def _title(page: Any) -> str:
            return await page.title()

        print(await _with_page(args, _title))
        return 0
    if args.command == "screenshot":
        async def _shot(page: Any) -> bytes:
            return await page.screenshot(path=args.output, full_page=args.full_page, format=args.format)

        data = await _with_page(args, _shot)
        print(f"Saved {len(data)} bytes to {args.output}")
        return 0
    if args.command == "pdf":
        async def _pdf(page: Any) -> bytes:
            return await page.pdf(path=args.output)

        data = await _with_page(args, _pdf)
        print(f"Saved {len(data)} bytes to {args.output}")
        return 0
    if args.command == "eval":
        async def _eval(page: Any) -> Any:
            return await page.evaluate(args.expression)

        result = await _with_page(args, _eval)
        if isinstance(result, (dict, list, bool)) or result is None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(result)
        return 0
    raise ValueError(f"unknown command: {args.command}")


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):  # pragma: no cover
                pass
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "browsers":
            return _print_browsers(args)
        return asyncio.run(_run_async(args))
    except (RWeblyError, OSError, ValueError, TimeoutError, TypeError) as exc:
        print(f"rwebly: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
