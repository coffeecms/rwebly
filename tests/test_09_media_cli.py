"""Screenshots, PDF export and the ``rwebly`` command line interface."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from rwebly import RWeblyError
from rwebly.errors import ElementNotFoundError, ElementNotVisibleError


def run(runner, coro):
    return runner.run(coro)


# ---------------------------------------------------------------------------
# Screenshots
# ---------------------------------------------------------------------------


def test_screenshot_png_default(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    data = run(runner, page.screenshot())
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    image = Image.open(io.BytesIO(data))
    assert image.format == "PNG"
    assert image.size == (1280, 720)


@pytest.mark.parametrize(
    ("fmt", "expected_format"),
    [("jpeg", "JPEG"), ("jpg", "JPEG"), ("webp", "WEBP")],
)
def test_screenshot_other_formats_and_quality(runner, page, web_server, fmt: str, expected_format: str) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    data = run(runner, page.screenshot(format=fmt, quality=60))
    image = Image.open(io.BytesIO(data))
    assert image.format == expected_format


def test_screenshot_writes_file(runner, page, web_server, tmp_path: Path) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    target = tmp_path / "shots" / "home.png"
    target.parent.mkdir()
    data = run(runner, page.screenshot(path=target))
    assert target.read_bytes() == data


def test_screenshot_full_page(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/scroll.html")))
    data = run(runner, page.screenshot(full_page=True))
    image = Image.open(io.BytesIO(data))
    assert 1240 <= image.size[0] <= 1280  # a classic scrollbar may narrow the content area
    assert image.size[1] >= 3500
    # Viewport-only screenshot stays at viewport height.
    viewport = Image.open(io.BytesIO(run(runner, page.screenshot())))
    assert viewport.size == (1280, 720)


def test_screenshot_clip_tuple_and_mapping(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    clipped = run(runner, page.screenshot(clip=(10, 20, 200, 100)))
    assert Image.open(io.BytesIO(clipped)).size == (200, 100)
    mapped = run(runner, page.screenshot(clip={"x": 0, "y": 0, "width": 64, "height": 48, "scale": 2}))
    assert Image.open(io.BytesIO(mapped)).size == (128, 96)


def test_screenshot_validation(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    with pytest.raises(ValueError):
        run(runner, page.screenshot(format="bmp"))
    with pytest.raises(ValueError):
        run(runner, page.screenshot(format="png", quality=80))
    with pytest.raises(ValueError):
        run(runner, page.screenshot(format="jpeg", quality=101))
    with pytest.raises(ValueError):
        run(runner, page.screenshot(format="jpeg", quality=True))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run(runner, page.screenshot(clip=(0, 0, 0, 10)))
    with pytest.raises(ValueError):
        run(runner, page.screenshot(clip=(0, 0, 10, -5)))
    with pytest.raises(ValueError):
        run(runner, page.screenshot(clip={"x": 0, "y": 0}))
    with pytest.raises(TypeError):
        run(runner, page.screenshot(clip="nope"))  # type: ignore[arg-type]


def test_element_and_locator_screenshot(runner, dom_page, tmp_path: Path) -> None:
    locator_data = run(runner, dom_page.locator("#heading").screenshot())
    assert locator_data[:8] == b"\x89PNG\r\n\x1a\n"
    image = Image.open(io.BytesIO(locator_data))
    box = run(runner, dom_page.locator("#heading").bounding_box())
    assert box is not None
    assert abs(image.size[0] - round(box["width"])) <= 1
    assert abs(image.size[1] - round(box["height"])) <= 1
    target = tmp_path / "heading.png"
    assert run(runner, dom_page.locator("#heading").screenshot(path=target)) == target.read_bytes()
    # Hidden or missing elements cannot be captured.
    with pytest.raises(ElementNotFoundError):
        run(runner, dom_page.locator("#hidden-box").screenshot(timeout=0.3))
    with pytest.raises(ElementNotFoundError):
        run(runner, dom_page.locator("#nope").screenshot(timeout=0.3))


def test_locator_screenshot_scrolls_deep_element(runner, dom_page) -> None:
    data = run(runner, dom_page.locator("#deep").screenshot(timeout=3))
    image = Image.open(io.BytesIO(data))
    assert image.size[0] > 0 and image.size[1] > 0


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def test_pdf_default_a4(runner, page, web_server, tmp_path: Path) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    data = run(runner, page.pdf())
    assert data[:5] == b"%PDF-"
    assert b"%%EOF" in data[-2048:]
    target = tmp_path / "page.pdf"
    assert run(runner, page.pdf(path=target)) == target.read_bytes()


@pytest.mark.parametrize("paper", ["A3", "A4", "A5", "Letter", "Legal", "Tabloid"])
def test_pdf_paper_formats(runner, page, web_server, paper: str) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    data = run(runner, page.pdf(format=paper, landscape=True, print_background=False, scale=0.8))
    assert data[:5] == b"%PDF-"
    assert len(data) > 500


def test_pdf_margins_and_css_page_size(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    data = run(
        runner,
        page.pdf(
            margin={"top": 0.5, "bottom": 0.5, "left": 0.25, "right": 0.25},
            prefer_css_page_size=True,
        ),
    )
    assert data[:5] == b"%PDF-"


def test_pdf_validation(runner, page, web_server) -> None:
    run(runner, page.goto(web_server.url("/index.html")))
    with pytest.raises(ValueError):
        run(runner, page.pdf(format="A99"))
    with pytest.raises(ValueError):
        run(runner, page.pdf(scale=0.01))
    with pytest.raises(ValueError):
        run(runner, page.pdf(scale=2.5))
    with pytest.raises(ValueError):
        run(runner, page.pdf(margin={"top": 1, "weird": 2}))
    with pytest.raises((TypeError, ValueError)):
        run(runner, page.pdf(margin={"top": "big"}))  # type: ignore[dict-item]


def test_clip_normalization_helper() -> None:
    from rwebly.page import Page

    assert Page._normalize_clip((1, 2, 3, 4)) == {"x": 1.0, "y": 2.0, "width": 3.0, "height": 4.0, "scale": 1.0}
    assert Page._normalize_clip({"x": 0, "y": 0, "width": 10, "height": 20, "scale": 2})["scale"] == 2.0
    with pytest.raises(ValueError):
        Page._normalize_clip({"x": 0, "y": 0, "width": 10})
    with pytest.raises(TypeError):
        Page._normalize_clip((1, 2, 3))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _cli(*args: str, timeout: float = 90.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "rwebly", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def test_cli_version() -> None:
    result = _cli("--version")
    assert result.returncode == 0
    assert "rwebly 1.0.0" in result.stdout


def test_cli_browsers_table_and_json() -> None:
    result = _cli("browsers")
    assert result.returncode in (0, 1)
    assert "chromium" in result.stdout or "No matching browser found" in result.stdout
    js = _cli("browsers", "--json")
    assert js.returncode in (0, 1)
    data = json.loads(js.stdout)
    assert isinstance(data, list)
    for item in data:
        assert set(item) == {"name", "path", "source"}
    unknown = _cli("browsers", "--channel", "netscape")
    assert unknown.returncode == 2
    assert "unknown browser channel" in unknown.stderr
    no_cache = _cli("browsers", "--no-playwright-cache", "--json")
    if no_cache.returncode == 0:
        assert all(item["source"] != "playwright-cache" for item in json.loads(no_cache.stdout))


def test_cli_title_and_eval(base_url: str) -> None:
    title = _cli("title", base_url + "/index.html", "--timeout", "20")
    assert title.returncode == 0, title.stderr
    assert title.stdout.strip() == "RWebly Test Home"
    evaluated = _cli("eval", base_url + "/index.html", "document.title", "--timeout", "20")
    assert evaluated.returncode == 0, evaluated.stderr
    assert "RWebly Test Home" in evaluated.stdout
    evaluated_obj = _cli("eval", base_url + "/index.html", "() => ({n: 1, ok: true})", "--timeout", "20")
    assert json.loads(evaluated_obj.stdout) == {"n": 1, "ok": True}
    number = _cli("eval", base_url + "/index.html", "6 * 7", "--timeout", "20")
    assert number.stdout.strip() == "42"


def test_cli_screenshot_and_pdf(base_url: str, tmp_path: Path) -> None:
    png = tmp_path / "cli.png"
    shot = _cli("screenshot", base_url + "/index.html", str(png), "--timeout", "20")
    assert shot.returncode == 0, shot.stderr
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert "Saved" in shot.stdout
    jpg = tmp_path / "cli.jpg"
    jpeg = _cli("screenshot", base_url + "/scroll.html", str(jpg), "--full-page", "--format", "jpeg", "--timeout", "20")
    assert jpeg.returncode == 0, jpeg.stderr
    assert Image.open(io.BytesIO(jpg.read_bytes())).format == "JPEG"
    pdf = tmp_path / "cli.pdf"
    printed = _cli("pdf", base_url + "/index.html", str(pdf), "--timeout", "20")
    assert printed.returncode == 0, printed.stderr
    assert pdf.read_bytes()[:5] == b"%PDF-"


def test_cli_errors_return_exit_code_2(base_url: str, tmp_path: Path) -> None:
    bad_url = _cli("title", "not a url", "--timeout", "5")
    assert bad_url.returncode == 2
    assert "rwebly: error:" in bad_url.stderr
    unreachable = _cli("title", "http://127.0.0.1:9/", "--timeout", "5")
    assert unreachable.returncode == 2
    unknown_flag = _cli("title")
    assert unknown_flag.returncode == 2
    bad_exe = _cli("title", base_url, "--executable", str(tmp_path / "nope.exe"))
    assert bad_exe.returncode == 2
    unknown_command = _cli("frobnicate")
    assert unknown_command.returncode == 2


def test_cli_module_main_importable() -> None:
    import rwebly.cli as cli

    assert callable(cli.main)
    parser = cli._build_parser()
    args = parser.parse_args(["title", "http://example.test"])
    assert args.url == "http://example.test" and args.channel is None and args.headed is False
