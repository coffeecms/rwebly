"""API surface, errors, utilities, launch-argument building and native helpers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import rwebly
from rwebly import _core
from rwebly._utils import UNSET, compact_json, ensure_timeout, headers_to_dict, normalize_viewport, require_nonempty_str
from rwebly.browser import (
    BrowserCandidate,
    _cookie_matches_urls,
    _normalize_cookie,
    build_launch_args,
    discover_browsers,
    find_browser,
    resolve_browser_path,
)
from rwebly.element import _key_definition, is_function_expression, parse_key_combo
from rwebly.errors import (
    BrowserLaunchError,
    BrowserNotFoundError,
    CDPError,
    CDPProtocolError,
    CDPTimeoutError,
    ConnectionClosedError,
    ElementNotFoundError,
    ElementNotVisibleError,
    JavaScriptError,
    NavigationError,
    PageClosedError,
    RWeblyError,
    SelectorError,
    StaleElementError,
    WaitTimeoutError,
)


# ---------------------------------------------------------------------------
# Public surface & metadata
# ---------------------------------------------------------------------------


def test_version_and_metadata_constants() -> None:
    assert rwebly.__version__ == "1.0.0"
    assert rwebly.engine_version() == "1.0.0"
    assert _core.__version__ == "1.0.0"
    assert rwebly.__author__ == "MintSource"
    assert rwebly.__developer__ == "MintSource"
    assert rwebly.__license__ == "MIT"
    assert rwebly.__url__ == "https://github.com/coffeecms/rwebly"
    assert rwebly.__repository_url__ == "https://github.com/coffeecms/rwebly"
    assert rwebly.__developer_url__ == "https://mintsource.dev"
    assert rwebly.__project_urls__["Repository"] == "https://github.com/coffeecms/rwebly"
    assert "utm_source=rwebly" in rwebly.__project_urls__["Homepage"]


def test_all_exports_resolve() -> None:
    missing = [name for name in rwebly.__all__ if not hasattr(rwebly, name)]
    assert missing == []
    assert len(rwebly.__all__) >= 40


def test_docstring_mentions_developer_and_cdp() -> None:
    doc = rwebly.__doc__ or ""
    assert "https://github.com/coffeecms/rwebly" in doc
    assert "https://mintsource.dev" in doc
    assert "DevTools Protocol" in doc
    assert "addScriptToEvaluateOnNewDocument" in doc


def test_default_viewport_constant() -> None:
    assert rwebly.DEFAULT_VIEWPORT == (1280, 720)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cls",
    [
        BrowserLaunchError,
        BrowserNotFoundError,
        CDPError,
        CDPProtocolError,
        CDPTimeoutError,
        ConnectionClosedError,
        ElementNotFoundError,
        ElementNotVisibleError,
        JavaScriptError,
        NavigationError,
        PageClosedError,
        SelectorError,
        StaleElementError,
        WaitTimeoutError,
    ],
)
def test_errors_inherit_from_rwebly_error(cls) -> None:
    assert issubclass(cls, RWeblyError)
    assert issubclass(cls, Exception)


def test_error_hierarchy_specials() -> None:
    assert issubclass(CDPTimeoutError, TimeoutError)
    assert issubclass(WaitTimeoutError, TimeoutError)
    assert issubclass(ElementNotFoundError, WaitTimeoutError)
    assert issubclass(SelectorError, ValueError)


def test_cdp_error_formatting() -> None:
    err = CDPError("Page.navigate", -32000, "Cannot navigate", "data-x")
    assert err.method == "Page.navigate"
    assert err.code == -32000
    assert err.message == "Cannot navigate"
    assert err.data == "data-x"
    text = str(err)
    assert "Page.navigate" in text and "-32000" in text and "Cannot navigate" in text and "data-x" in text
    err2 = CDPError("Runtime.evaluate", None, "boom")
    assert "-" not in str(err2) or "boom" in str(err2)


def test_javascript_error_details() -> None:
    err = JavaScriptError("ReferenceError: x is not defined", {"text": "Uncaught"})
    assert err.message.startswith("ReferenceError")
    assert err.details == {"text": "Uncaught"}


# ---------------------------------------------------------------------------
# Internal utilities
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "expected"), [(None, 30.0), (5, 5.0), (0.25, 0.25)])
def test_ensure_timeout_valid(value, expected: float) -> None:
    assert ensure_timeout(value) == expected


@pytest.mark.parametrize("bad", [0, -1, -0.1, "abc"])
def test_ensure_timeout_invalid(bad) -> None:
    with pytest.raises((ValueError, TypeError)):
        ensure_timeout(bad)


def test_compact_json_has_no_whitespace_and_keeps_unicode() -> None:
    text = compact_json({"a": 1, "b": [True, None], "c": "Tiếng Việt"})
    assert '": ' not in text and ", " not in text and ", [" not in text
    assert "Tiếng Việt" in text
    assert json.loads(text) == {"a": 1, "b": [True, None], "c": "Tiếng Việt"}


@pytest.mark.parametrize(
    ("viewport", "expected"),
    [
        (None, None),
        ((800, 600), {"width": 800, "height": 600, "device_scale_factor": 1.0, "mobile": False, "has_touch": False}),
        ([1024, 768], {"width": 1024, "height": 768, "device_scale_factor": 1.0, "mobile": False, "has_touch": False}),
        (
            {"width": 390, "height": 844, "device_scale_factor": 2, "is_mobile": True, "has_touch": True},
            {"width": 390, "height": 844, "device_scale_factor": 2.0, "mobile": True, "has_touch": True},
        ),
        (UNSET, {"width": 1280, "height": 720, "device_scale_factor": 1.0, "mobile": False, "has_touch": False}),
    ],
)
def test_normalize_viewport(viewport, expected) -> None:
    assert normalize_viewport(viewport) == expected


@pytest.mark.parametrize(
    "bad",
    [
        (0, 100),
        (100, -1),
        (True, 100),
        (100, False),
        {"width": 100},
        {"height": 100},
        {"width": 100, "height": 100, "device_scale_factor": 0},
        "large",
        (1, 2, 3),
    ],
)
def test_normalize_viewport_rejects_invalid(bad) -> None:
    with pytest.raises((ValueError, TypeError)):
        normalize_viewport(bad)


def test_headers_to_dict() -> None:
    assert headers_to_dict(None) == {}
    assert headers_to_dict({"X-One": 1, "X-Two": True}) == {"X-One": "1", "X-Two": "True"}
    with pytest.raises(TypeError):
        headers_to_dict([("a", "b")])
    with pytest.raises(ValueError):
        headers_to_dict({"": "x"})
    with pytest.raises(ValueError):
        headers_to_dict({1: "x"})


def test_require_nonempty_str() -> None:
    assert require_nonempty_str("ok", "name") == "ok"
    with pytest.raises(ValueError):
        require_nonempty_str("", "name")
    with pytest.raises(ValueError):
        require_nonempty_str(123, "name")


# ---------------------------------------------------------------------------
# Keyboard definitions / function detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("combo", "modifiers", "main"),
    [
        ("Enter", [], "Enter"),
        ("a", [], "a"),
        ("Control+A", ["control"], "A"),
        ("ctrl+shift+z", ["ctrl", "shift"], "z"),
        ("Alt+Tab", ["alt"], "Tab"),
        ("Meta+ArrowLeft", ["meta"], "ArrowLeft"),
        ("Control++", ["control"], "+"),
        ("+", [], "+"),
    ],
)
def test_parse_key_combo(combo: str, modifiers: list[str], main: str) -> None:
    assert parse_key_combo(combo) == (modifiers, main)


@pytest.mark.parametrize("bad", ["", "Hyper+A", "Control+", "Control+Hyper+A"])
def test_parse_key_combo_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_key_combo(bad)


@pytest.mark.parametrize(
    ("token", "key", "code", "vk", "text"),
    [
        ("a", "a", "KeyA", 65, "a"),
        ("A", "A", "KeyA", 65, "A"),
        ("7", "7", "Digit7", 55, "7"),
        ("Space", " ", "Space", 32, " "),
        ("Enter", "Enter", "Enter", 13, "\r"),
        ("Backspace", "Backspace", "Backspace", 8, None),
        ("F12", "F12", "F12", 123, None),
        ("ArrowLeft", "ArrowLeft", "ArrowLeft", 37, None),
        ("/", "/", "Slash", 191, "/"),
    ],
)
def test_key_definitions(token, key, code, vk, text) -> None:
    definition = _key_definition(token)
    assert definition["key"] == key
    assert definition["code"] == code
    assert definition["windowsVirtualKeyCode"] == vk
    assert definition.get("text") == text


def test_unknown_named_key_rejected() -> None:
    with pytest.raises(ValueError):
        _key_definition("NotARealKey")


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("() => document.title", True),
        ("async () => 1", True),
        ("function() { return 1; }", True),
        ("async function () { return 1; }", True),
        ("x => x + 1", True),
        ("(a, b) => a + b", True),
        ("document.title", False),
        ("(function(){ return 1; })()", False),
        ("1 + 2", False),
        ("  ", False),
    ],
)
def test_is_function_expression(expression: str, expected: bool) -> None:
    assert is_function_expression(expression) is expected


# ---------------------------------------------------------------------------
# Launch arguments
# ---------------------------------------------------------------------------


def test_build_launch_args_defaults(tmp_path: Path) -> None:
    args = build_launch_args(tmp_path / "profile")
    assert "--remote-debugging-port=0" in args
    assert f"--user-data-dir={(tmp_path / 'profile').resolve()}" in args
    assert "--remote-allow-origins=*" in args
    assert "--headless=new" in args
    assert "--no-first-run" in args
    assert "--no-default-browser-check" in args
    assert "--disable-blink-features=AutomationControlled" in args
    assert any(arg.startswith("--window-size=1280,720") for arg in args)
    assert "--disable-gpu" in args
    assert not any("--enable-automation" in arg for arg in args)
    assert sum(arg.startswith("--disable-blink-features=") for arg in args) == 1


def test_build_launch_args_stealth_false_headless_false(tmp_path: Path) -> None:
    args = build_launch_args(tmp_path, headless=False, stealth=False, viewport=None, window_size=(900, 700))
    assert "--headless=new" not in args
    assert not any("--disable-blink-features" in arg for arg in args)
    assert "--disable-gpu" not in args
    assert "--window-size=900,700" in args
    assert "--remote-debugging-port=0" in args


def test_build_launch_args_filters_automation_and_managed_flags(tmp_path: Path) -> None:
    user_args = [
        "--enable-automation",
        "--headless=old",
        "--remote-debugging-port=9222",
        "--remote-debugging-pipe",
        "--user-data-dir=/tmp/evil",
        "--remote-allow-origins=https://evil.example",
        "--lang=vi-VN",
        "--disable-extensions",
        "--window-size=800,600",
    ]
    args = build_launch_args(tmp_path, args=user_args)
    assert "--enable-automation" not in args
    assert "--headless=old" not in args
    assert "--headless=new" in args
    assert "--remote-debugging-port=9222" not in args
    assert "--remote-debugging-port=0" in args
    assert "--remote-debugging-pipe" not in args
    assert "--user-data-dir=/tmp/evil" not in args
    assert not any(arg.startswith("--remote-allow-origins=") and arg != "--remote-allow-origins=*" for arg in args)
    assert "--lang=vi-VN" in args
    assert "--disable-extensions" in args
    assert "--window-size=800,600" in args
    assert not any(arg == "--window-size=1280,720" for arg in args)


def test_build_launch_args_merges_blink_features(tmp_path: Path) -> None:
    args = build_launch_args(tmp_path, args=["--disable-blink-features=SomeFeature,OtherFeature"])
    blink = [arg for arg in args if arg.startswith("--disable-blink-features=")]
    assert len(blink) == 1
    assert set(blink[0].split("=", 1)[1].split(",")) == {"SomeFeature", "OtherFeature", "AutomationControlled"}
    no_stealth = build_launch_args(tmp_path, stealth=False, args=["--disable-blink-features=SomeFeature"])
    assert "--disable-blink-features=SomeFeature" in no_stealth
    assert "AutomationControlled" not in " ".join(no_stealth)


def test_build_launch_args_duplicate_automation_controlled(tmp_path: Path) -> None:
    args = build_launch_args(tmp_path, args=["--disable-blink-features=AutomationControlled,Other"])
    blink = [arg for arg in args if arg.startswith("--disable-blink-features=")]
    assert len(blink) == 1
    assert blink[0].count("AutomationControlled") == 1
    assert "Other" in blink[0]


def test_build_launch_args_proxy(tmp_path: Path) -> None:
    args = build_launch_args(
        tmp_path,
        proxy="http://127.0.0.1:8080",
        proxy_bypass="localhost,127.0.0.1",
        args=["--proxy-server=http://old:1", "--proxy-bypass-list=old"],
    )
    proxy_args = [arg for arg in args if arg.startswith("--proxy-server")]
    bypass_args = [arg for arg in args if arg.startswith("--proxy-bypass-list")]
    assert proxy_args == ["--proxy-server=http://127.0.0.1:8080"]
    assert bypass_args == ["--proxy-bypass-list=localhost,127.0.0.1"]


def test_build_launch_args_gpu_override_keeps_gpu_flag(tmp_path: Path) -> None:
    args = build_launch_args(tmp_path, args=["--use-angle=gl"])
    assert "--use-angle=gl" in args
    assert "--disable-gpu" not in args


def test_build_launch_args_no_sandbox_environment(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("RWEBLY_NO_SANDBOX", raising=False)
    assert "--no-sandbox" not in build_launch_args(tmp_path)
    for value in ("1", "true", "YES", "on"):
        monkeypatch.setenv("RWEBLY_NO_SANDBOX", value)
        args = build_launch_args(tmp_path)
        assert args.count("--no-sandbox") == 1
        # An explicit user flag is not duplicated.
        explicit = build_launch_args(tmp_path, args=["--no-sandbox"])
        assert explicit.count("--no-sandbox") == 1
    monkeypatch.setenv("RWEBLY_NO_SANDBOX", "0")
    assert "--no-sandbox" not in build_launch_args(tmp_path)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"headless": "yes"},
        {"args": "--lang=vi"},
        {"args": [123]},
        {"args": [""]},
        {"stealth": 1},
        {"proxy": ""},
        {"proxy_bypass": ""},
        {"window_size": (0, 100)},
    ],
)
def test_build_launch_args_validation(tmp_path: Path, kwargs: dict) -> None:
    with pytest.raises((ValueError, TypeError)):
        build_launch_args(tmp_path, **kwargs)


# ---------------------------------------------------------------------------
# Native Rust helpers & browser discovery
# ---------------------------------------------------------------------------


def test_native_normalize_browser_channel() -> None:
    assert _core.normalize_browser_channel("chrome") == "chrome"
    assert _core.normalize_browser_channel("Google-Chrome") == "chrome"
    assert _core.normalize_browser_channel("msedge") == "msedge"
    assert _core.normalize_browser_channel("brave-browser") == "brave"
    assert _core.normalize_browser_channel("headless-shell") == "chrome-headless-shell"
    assert _core.normalize_browser_channel("firefox") is None


def test_native_read_devtools_active_port(tmp_path: Path) -> None:
    assert _core.read_devtools_active_port(str(tmp_path)) is None
    (tmp_path / "DevToolsActivePort").write_text("9222\n/devtools/browser/abc\n", encoding="utf-8")
    assert _core.read_devtools_active_port(str(tmp_path)) == (9222, "/devtools/browser/abc")
    (tmp_path / "DevToolsActivePort").write_text("9222\n", encoding="utf-8")
    assert _core.read_devtools_active_port(str(tmp_path)) is None


def test_discover_browsers_returns_candidates() -> None:
    candidates = discover_browsers(include_playwright_cache=True)
    assert isinstance(candidates, list)
    assert all(isinstance(item, BrowserCandidate) for item in candidates)
    for item in candidates:
        assert Path(item.path).is_file()
        assert item.source in ("standard", "playwright-cache", "extra")
        assert str(item) == f"{item.name} ({item.source}): {item.path}"


def test_find_browser_channel_validation() -> None:
    with pytest.raises(ValueError, match="channel must be one of"):
        find_browser("firefox")
    with pytest.raises(ValueError):
        find_browser("")
    # Edge or Chromium is installed in this test environment / CI image.
    assert find_browser("chromium") is not None or find_browser("chrome") is not None or find_browser("msedge") is not None


def test_discover_extra_path_prioritises_real_file(tmp_path: Path) -> None:
    fake = tmp_path / "chrome.exe"
    fake.write_bytes(b"MZ")
    candidates = discover_browsers(extra_paths=[fake, tmp_path / "missing.exe"], include_playwright_cache=False)
    assert any(item.source == "extra" and Path(item.path) == fake.resolve() for item in candidates)
    bad = tmp_path / "custom-browser"
    bad.write_bytes(b"x")
    names = [item.name for item in discover_browsers(extra_paths=[bad], include_playwright_cache=False) if item.source == "extra"]
    assert names == ["custom"]


def test_resolve_browser_path_explicit_and_missing(tmp_path: Path) -> None:
    path, name = resolve_browser_path(sys.executable)
    assert name == "custom"
    assert Path(path) == Path(sys.executable).resolve()
    with pytest.raises(BrowserNotFoundError):
        resolve_browser_path(tmp_path / "definitely-missing-browser")
    with pytest.raises(ValueError):
        resolve_browser_path(channel="firefox")


def test_resolve_browser_path_env_override(monkeypatch, tmp_path: Path) -> None:
    fake = tmp_path / "mybrowser"
    fake.write_bytes(b"x")
    monkeypatch.setenv("RWEBLY_BROWSER_PATH", str(fake))
    path, name = resolve_browser_path()
    assert name == "custom" and Path(path) == fake.resolve()
    monkeypatch.setenv("RWEBLY_BROWSER_PATH", str(tmp_path / "missing"))
    with pytest.raises(BrowserNotFoundError):
        resolve_browser_path()


def test_resolve_browser_path_no_browser(monkeypatch) -> None:
    monkeypatch.delenv("RWEBLY_BROWSER_PATH", raising=False)
    monkeypatch.setattr("rwebly.browser.find_browser", lambda *args, **kwargs: None)
    with pytest.raises(BrowserNotFoundError, match="no Chrome"):
        resolve_browser_path()
    with pytest.raises(BrowserNotFoundError, match="no 'chrome'"):
        resolve_browser_path(channel="chrome")


# ---------------------------------------------------------------------------
# Cookie helpers
# ---------------------------------------------------------------------------


def test_normalize_cookie_variants() -> None:
    assert _normalize_cookie({"name": "a", "value": "1", "url": "http://x.test/"}) == {
        "name": "a",
        "value": "1",
        "url": "http://x.test/",
    }
    assert _normalize_cookie({"name": "a", "value": "1", "domain": ".x.test", "http_only": True, "same_site": "lax", "expires": 10}) == {
        "name": "a",
        "value": "1",
        "domain": ".x.test",
        "path": "/",
        "httpOnly": True,
        "sameSite": "Lax",
        "expires": 10.0,
    }
    assert _normalize_cookie({"name": "a", "value": "1", "url": "http://x.test/p", "path": "/p", "secure": True})["path"] == "/p"


@pytest.mark.parametrize(
    "cookie",
    [
        {"name": "", "value": "1", "url": "http://x.test/"},
        {"name": "a", "value": 1, "url": "http://x.test/"},
        {"name": "a", "value": "1"},
        {"name": "a", "value": "1", "url": "http://x.test/", "domain": "x.test"},
        {"name": "a", "value": "1", "domain": "x.test", "same_site": "weird"},
    ],
)
def test_normalize_cookie_invalid(cookie: dict) -> None:
    with pytest.raises((ValueError, TypeError)):
        _normalize_cookie(cookie)


def test_cookie_matches_urls() -> None:
    cookie = {"domain": ".example.com", "path": "/app", "secure": True}
    assert _cookie_matches_urls(cookie, ["https://api.example.com/app/page"]) is True
    assert _cookie_matches_urls(cookie, ["http://api.example.com/app/page"]) is False
    assert _cookie_matches_urls(cookie, ["https://api.example.com/other"]) is False
    assert _cookie_matches_urls(cookie, ["https://notexample.com/app"]) is False
    assert _cookie_matches_urls({"domain": "example.com", "path": "/"}, ["https://example.com/"]) is True
    assert _cookie_matches_urls(cookie, ["not-a-url"]) is False
