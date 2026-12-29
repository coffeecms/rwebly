"""Browser discovery, launch/connect lifecycle, contexts and pages for RWebly."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import _core
from ._utils import UNSET, ensure_timeout, headers_to_dict, normalize_viewport
from .cdp import CDPConnection, CDPEvent
from .errors import (
    BrowserLaunchError,
    BrowserNotFoundError,
    CDPError,
    CDPTimeoutError,
    ConnectionClosedError,
    PageClosedError,
    RWeblyError,
)
from .page import Page

__all__ = [
    "Browser",
    "BrowserCandidate",
    "BrowserContext",
    "BrowserInfo",
    "DEFAULT_VIEWPORT",
    "build_launch_args",
    "connect",
    "discover_browsers",
    "find_browser",
    "launch",
    "resolve_browser_path",
]

logger = logging.getLogger("rwebly.browser")

DEFAULT_VIEWPORT = (1280, 720)

# Flags that are managed by RWebly.  ``--enable-automation`` is always dropped:
# it is the switch that makes Chromium expose navigator.webdriver = true.
_MANAGED_FLAG_PREFIXES = (
    "--remote-debugging-port",
    "--remote-debugging-pipe",
    "--remote-allow-origins",
    "--user-data-dir",
    "--headless",
    "--enable-automation",
)
_GPU_OVERRIDE_PREFIXES = ("--use-gl", "--use-angle", "--ignore-gpu-blocklist")
_BASE_FLAGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-breakpad",
    "--disable-client-side-phishing-detection",
    "--disable-component-extensions-with-background-pages",
    "--disable-component-update",
    "--disable-default-apps",
    "--disable-hang-monitor",
    "--disable-popup-blocking",
    "--disable-prompt-on-repost",
    "--disable-sync",
    "--metrics-recording-only",
    "--mute-audio",
    "--no-service-autorun",
    "--password-store=basic",
    "--use-mock-keychain",
    "--disable-features=Translate,OptimizationHints,MediaRouter",
]


@dataclass(frozen=True)
class BrowserCandidate:
    """A discovered Chromium-based browser executable."""

    name: str
    path: str
    source: str

    def __str__(self) -> str:
        return f"{self.name} ({self.source}): {self.path}"


@dataclass(frozen=True)
class BrowserInfo:
    """Result of the CDP ``Browser.getVersion`` command."""

    browser: str
    protocol_version: str
    revision: str
    user_agent: str
    javascript_version: str = ""
    raw: Mapping[str, Any] | None = None


def _normalize_extra_paths(extra_paths: Any) -> list[str] | None:
    if extra_paths is None:
        return None
    if isinstance(extra_paths, (str, os.PathLike)):
        extra_paths = [extra_paths]
    if not isinstance(extra_paths, Sequence):
        raise TypeError("extra_paths must be a path or a sequence of paths")
    result: list[str] = []
    for item in extra_paths:
        if not isinstance(item, (str, os.PathLike)):
            raise TypeError("each extra browser path must be path-like")
        result.append(os.fspath(item))
    return result


def discover_browsers(
    extra_paths: Any = None,
    *,
    include_playwright_cache: bool = True,
    include_headless_shell: bool = False,
) -> list[BrowserCandidate]:
    """Return installed Chrome/Chromium/Edge/Brave executables in discovery order."""
    raw = _core.discover_browsers(
        _normalize_extra_paths(extra_paths),
        bool(include_playwright_cache),
        bool(include_headless_shell),
    )
    return [BrowserCandidate(name=name, path=path, source=source) for name, path, source in raw]


def find_browser(
    channel: str | None = None,
    *,
    extra_paths: Any = None,
    include_playwright_cache: bool = True,
    include_headless_shell: bool = False,
) -> BrowserCandidate | None:
    """Find the best browser for ``channel`` (``chrome``, ``chromium``, ``msedge``, ``brave``)."""
    if channel is not None:
        if not isinstance(channel, str) or _core.normalize_browser_channel(channel) is None:
            raise ValueError(
                "channel must be one of chrome, chromium, msedge, brave, chrome-headless-shell"
            )
    raw = _core.find_browser(
        channel,
        _normalize_extra_paths(extra_paths),
        bool(include_playwright_cache),
        bool(include_headless_shell),
    )
    if raw is None:
        return None
    name, path, source = raw
    return BrowserCandidate(name=name, path=path, source=source)


def resolve_browser_path(
    executable_path: str | os.PathLike[str] | None = None,
    channel: str | None = None,
    *,
    extra_paths: Any = None,
    include_playwright_cache: bool = True,
) -> tuple[str, str]:
    """Resolve the browser executable path and family name."""
    if executable_path is not None:
        path = Path(os.fspath(executable_path)).expanduser()
        if not path.is_file():
            raise BrowserNotFoundError(f"browser executable not found: {path}")
        return str(path.resolve()), "custom"
    env_path = os.environ.get("RWEBLY_BROWSER_PATH")
    if env_path:
        path = Path(env_path).expanduser()
        if not path.is_file():
            raise BrowserNotFoundError(f"RWEBLY_BROWSER_PATH does not point to a file: {path}")
        return str(path.resolve()), "custom"
    candidate = find_browser(
        channel,
        extra_paths=extra_paths,
        include_playwright_cache=include_playwright_cache,
    )
    if candidate is None:
        if channel:
            raise BrowserNotFoundError(
                f"no {channel!r} browser found; install Chrome/Chromium/Edge or pass executable_path"
            )
        raise BrowserNotFoundError(
            "no Chrome, Chromium, Edge or Brave executable found; install one, "
            "set RWEBLY_BROWSER_PATH, or pass executable_path="
        )
    return candidate.path, candidate.name


def build_launch_args(
    profile_dir: str | os.PathLike[str],
    *,
    headless: bool = True,
    stealth: bool = True,
    args: Sequence[str] | None = None,
    viewport: Any = DEFAULT_VIEWPORT,
    proxy: str | None = None,
    proxy_bypass: str | None = None,
    window_size: tuple[int, int] | None = None,
) -> list[str]:
    """Build a clean Chromium command line without automation markers.

    * always removes ``--enable-automation`` and any user supplied
      ``--remote-debugging-*`` / ``--user-data-dir`` / ``--headless`` flags;
    * uses ``--remote-debugging-port=0`` and a per-launch profile directory so
      Chrome writes its ephemeral endpoint to ``DevToolsActivePort``;
    * when ``stealth=True`` (default), adds
      ``--disable-blink-features=AutomationControlled`` so the browser does not
      flag itself as automated, without injecting any JavaScript into pages.
    """
    if not isinstance(headless, bool):
        raise TypeError("headless must be a bool")
    if not isinstance(stealth, bool):
        raise TypeError("stealth must be a bool")
    profile_path = str(Path(os.fspath(profile_dir)).expanduser().resolve())
    normalized_viewport = normalize_viewport(viewport)
    user_args: list[str] = []
    if args is not None:
        if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
            raise TypeError("args must be a sequence of strings")
        for item in args:
            if not isinstance(item, str) or not item:
                raise ValueError("each browser arg must be a non-empty string")
            user_args.append(item)

    filtered: list[str] = []
    user_window_size = False
    user_gpu_override = False
    user_blink_features: str | None = None
    for arg in user_args:
        if any(arg == prefix or arg.startswith(prefix + "=") for prefix in _MANAGED_FLAG_PREFIXES):
            continue
        if proxy is not None and (arg == "--proxy-server" or arg.startswith("--proxy-server=")):
            continue
        if proxy_bypass is not None and (
            arg == "--proxy-bypass-list" or arg.startswith("--proxy-bypass-list=")
        ):
            continue
        if arg == "--window-size" or arg.startswith("--window-size="):
            user_window_size = True
        if any(arg == prefix or arg.startswith(prefix + "=") for prefix in _GPU_OVERRIDE_PREFIXES):
            user_gpu_override = True
        if arg.startswith("--disable-blink-features="):
            user_blink_features = arg.split("=", 1)[1]
            continue
        filtered.append(arg)

    flags: list[str] = [
        "--remote-debugging-port=0",
        f"--user-data-dir={profile_path}",
        "--remote-allow-origins=*",
    ]
    if headless:
        flags.append("--headless=new")
    flags.extend(_BASE_FLAGS)
    if os.name != "nt":
        flags.append("--disable-dev-shm-usage")
    no_sandbox_env = os.environ.get("RWEBLY_NO_SANDBOX", "").strip().lower() in ("1", "true", "yes", "on")
    is_root = hasattr(os, "geteuid") and os.geteuid() == 0
    if (no_sandbox_env or is_root) and "--no-sandbox" not in filtered:
        flags.append("--no-sandbox")
    if headless and not user_gpu_override:
        flags.append("--disable-gpu")
    if not user_window_size:
        if window_size is not None:
            width, height = window_size
        elif normalized_viewport is not None:
            width, height = normalized_viewport["width"], normalized_viewport["height"]
        else:
            width, height = DEFAULT_VIEWPORT
        if int(width) <= 0 or int(height) <= 0:
            raise ValueError("window_size must be positive")
        flags.append(f"--window-size={int(width)},{int(height)}")
    if proxy is not None:
        if not isinstance(proxy, str) or not proxy:
            raise ValueError("proxy must be a non-empty string such as 'http://127.0.0.1:8080'")
        flags.append(f"--proxy-server={proxy}")
    if proxy_bypass is not None:
        if not isinstance(proxy_bypass, str) or not proxy_bypass:
            raise ValueError("proxy_bypass must be a non-empty string")
        flags.append(f"--proxy-bypass-list={proxy_bypass}")
    blink_tokens: list[str] = []
    if user_blink_features:
        blink_tokens.extend(token for token in user_blink_features.split(",") if token)
    if stealth and "AutomationControlled" not in blink_tokens:
        blink_tokens.append("AutomationControlled")
    if blink_tokens:
        flags.append("--disable-blink-features=" + ",".join(blink_tokens))
    flags.extend(filtered)
    return flags


def _http_get_json(url: str, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "rwebly/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - local CDP endpoint
        payload = response.read().decode("utf-8", errors="replace")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("endpoint did not return a JSON object")
    return data


def _format_host(host: str) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


def _cookie_matches_urls(cookie: Mapping[str, Any], urls: Sequence[str]) -> bool:
    domain = str(cookie.get("domain", "")).lstrip(".").lower()
    path = str(cookie.get("path", "/"))
    secure = bool(cookie.get("secure", False))
    for raw in urls:
        parsed = urllib.parse.urlsplit(raw)
        host = (parsed.hostname or "").lower()
        if not host:
            continue
        if secure and parsed.scheme not in ("https", "wss"):
            continue
        if host == domain or host.endswith("." + domain):
            cookie_path = parsed.path or "/"
            if cookie_path.startswith(path):
                return True
    return False


class BrowserContext:
    """An isolated browser context (incognito profile) or the browser's default context."""

    def __init__(self, browser: "Browser", context_id: str | None, options: Mapping[str, Any]) -> None:
        self.browser = browser
        self.id = context_id
        self._options = dict(options)
        self._pages: list[Page] = []
        self._closed = False

    @property
    def pages(self) -> list[Page]:
        return [page for page in self._pages if not page.closed]

    @property
    def closed(self) -> bool:
        return self._closed

    def _merged_options(
        self,
        *,
        viewport: Any = UNSET,
        user_agent: Any = UNSET,
        locale: Any = UNSET,
        timezone: Any = UNSET,
        extra_headers: Any = UNSET,
    ) -> dict[str, Any]:
        options = dict(self._options)
        if viewport is not UNSET:
            options["viewport"] = None if viewport is None else normalize_viewport(viewport)
        if user_agent is not UNSET:
            if user_agent is not None and (not isinstance(user_agent, str) or not user_agent):
                raise ValueError("user_agent must be a non-empty string or None")
            options["user_agent"] = user_agent
        if locale is not UNSET:
            if locale is not None and (not isinstance(locale, str) or not locale):
                raise ValueError("locale must be a non-empty string or None")
            options["locale"] = locale
        if timezone is not UNSET:
            if timezone is not None and (not isinstance(timezone, str) or not timezone):
                raise ValueError("timezone must be a non-empty IANA name or None")
            options["timezone"] = timezone
        if extra_headers is not UNSET:
            options["extra_headers"] = headers_to_dict(extra_headers) if extra_headers else {}
        return options

    async def new_page(
        self,
        url: str = "about:blank",
        *,
        viewport: Any = UNSET,
        user_agent: Any = UNSET,
        locale: Any = UNSET,
        timezone: Any = UNSET,
        extra_headers: Any = UNSET,
    ) -> Page:
        if self._closed:
            raise RWeblyError("browser context is closed")
        options = self._merged_options(
            viewport=viewport,
            user_agent=user_agent,
            locale=locale,
            timezone=timezone,
            extra_headers=extra_headers,
        )
        return await self.browser._create_page(self, url, options)

    async def cookies(self, urls: Sequence[str] | None = None) -> list[dict[str, Any]]:
        if self._closed:
            raise RWeblyError("browser context is closed")
        params: dict[str, Any] = {}
        if self.id is not None:
            params["browserContextId"] = self.id
        result = await self.browser._send("Storage.getCookies", params)
        cookies = list(result.get("cookies", []))
        if urls is not None:
            if isinstance(urls, str) or not isinstance(urls, Sequence):
                raise TypeError("urls must be a sequence of URL strings or None")
            cookies = [cookie for cookie in cookies if _cookie_matches_urls(cookie, list(urls))]
        return cookies

    async def add_cookies(self, cookies: Sequence[Mapping[str, Any]]) -> None:
        if self._closed:
            raise RWeblyError("browser context is closed")
        if isinstance(cookies, Mapping) or not isinstance(cookies, Sequence):
            raise TypeError("cookies must be a sequence of mappings")
        normalized: list[dict[str, Any]] = []
        for cookie in cookies:
            if not isinstance(cookie, Mapping):
                raise TypeError("each cookie must be a mapping")
            normalized.append(_normalize_cookie(cookie))
        params: dict[str, Any] = {"cookies": normalized}
        if self.id is not None:
            params["browserContextId"] = self.id
        try:
            await self.browser._send("Storage.setCookies", params)
        except CDPError as exc:
            raise RWeblyError(f"could not set cookies: {exc.message}") from exc

    async def set_cookie(
        self,
        name: str,
        value: str,
        *,
        url: str | None = None,
        domain: str | None = None,
        path: str | None = None,
        secure: bool = False,
        http_only: bool = False,
        same_site: str | None = None,
        expires: float | None = None,
    ) -> None:
        cookie: dict[str, Any] = {"name": name, "value": value}
        if url is not None:
            cookie["url"] = url
        if domain is not None:
            cookie["domain"] = domain
        if path is not None:
            cookie["path"] = path
        if secure:
            cookie["secure"] = True
        if http_only:
            cookie["httpOnly"] = True
        if same_site is not None:
            cookie["sameSite"] = same_site
        if expires is not None:
            cookie["expires"] = expires
        await self.add_cookies([cookie])

    async def clear_cookies(self) -> None:
        if self._closed:
            raise RWeblyError("browser context is closed")
        params: dict[str, Any] = {}
        if self.id is not None:
            params["browserContextId"] = self.id
        await self.browser._send("Storage.clearCookies", params)

    async def close(self) -> None:
        if self._closed:
            return
        if self.id is None:
            # The default context cannot be disposed; close its pages only.
            for page in list(self._pages):
                await page.close()
            self._pages.clear()
            return
        self._closed = True
        for page in list(self._pages):
            page._mark_closed()
        self._pages.clear()
        self.browser._pages = {
            target: page for target, page in self.browser._pages.items() if page.context is not self
        }
        if self in self.browser._contexts:
            self.browser._contexts.remove(self)
        try:
            if not self.browser.closed:
                await self.browser._send(
                    "Target.disposeBrowserContext", {"browserContextId": self.id}, timeout=5.0
                )
        except (CDPError, ConnectionClosedError, CDPTimeoutError, RWeblyError):
            pass

    async def __aenter__(self) -> "BrowserContext":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    def __repr__(self) -> str:
        return f"<BrowserContext id={self.id!r} pages={len(self.pages)} closed={self._closed}>"


def _normalize_cookie(cookie: Mapping[str, Any]) -> dict[str, Any]:
    name = cookie.get("name")
    value = cookie.get("value")
    if not isinstance(name, str) or not name:
        raise ValueError("cookie name must be a non-empty string")
    if not isinstance(value, str):
        raise TypeError("cookie value must be a string")
    result: dict[str, Any] = {"name": name, "value": value}
    url = cookie.get("url")
    domain = cookie.get("domain")
    path = cookie.get("path")
    if url is not None and domain is not None:
        raise ValueError("provide either url or domain for a cookie, not both")
    if url is None and domain is None:
        raise ValueError("cookie requires either url or domain")
    if url is not None:
        result["url"] = str(url)
    else:
        result["domain"] = str(domain)
        result["path"] = str(path or "/")
    if path is not None and url is not None:
        result["path"] = str(path)
    if cookie.get("secure", False):
        result["secure"] = True
    if cookie.get("httpOnly", cookie.get("http_only", False)):
        result["httpOnly"] = True
    same_site = cookie.get("sameSite", cookie.get("same_site"))
    if same_site is not None:
        normalized = {"strict": "Strict", "lax": "Lax", "none": "None"}.get(str(same_site).lower())
        if normalized is None:
            raise ValueError("same_site must be 'Strict', 'Lax' or 'None'")
        result["sameSite"] = normalized
    if cookie.get("expires") is not None:
        result["expires"] = float(cookie["expires"])
    return result


class Browser:
    """A running Chromium-based browser connected through the DevTools Protocol."""

    def __init__(
        self,
        connection: CDPConnection,
        ws_endpoint: str,
        *,
        process: asyncio.subprocess.Process | None,
        user_data_dir: str | os.PathLike[str] | None,
        owns_browser: bool,
        owns_profile: bool,
        headless: bool,
        executable_path: str | None,
        default_options: Mapping[str, Any],
        command_timeout: float = 30.0,
    ) -> None:
        self.connection = connection
        self.ws_endpoint = ws_endpoint
        self.process = process
        self.user_data_dir = Path(user_data_dir) if user_data_dir is not None else None
        self._owns_browser = owns_browser
        self._owns_profile = owns_profile
        self.headless = headless
        self.executable_path = executable_path
        self._command_timeout = float(command_timeout)
        self._closed = False
        self._close_lock = asyncio.Lock()
        self._pages: dict[str, Page] = {}
        self._contexts: list[BrowserContext] = []
        self._default_context = BrowserContext(self, None, default_options)
        self.version: BrowserInfo | None = None
        self.connection.add_handler(self._on_browser_event)

    # ------------------------------------------------------------------
    # Convenience constructors
    # ------------------------------------------------------------------

    @classmethod
    async def launch(
        cls,
        executable_path: str | os.PathLike[str] | None = None,
        *,
        channel: str | None = None,
        headless: bool = True,
        args: Sequence[str] | None = None,
        user_data_dir: str | os.PathLike[str] | None = None,
        viewport: Any = DEFAULT_VIEWPORT,
        stealth: bool = True,
        proxy: str | None = None,
        proxy_bypass: str | None = None,
        user_agent: str | None = None,
        locale: str | None = None,
        timezone: str | None = None,
        extra_headers: Mapping[str, Any] | None = None,
        window_size: tuple[int, int] | None = None,
        command_timeout: float = 30.0,
        startup_timeout: float = 30.0,
        env: Mapping[str, str] | None = None,
        extra_browser_paths: Any = None,
        close_initial_targets: bool = True,
    ) -> "Browser":
        """Launch Chrome/Chromium/Edge and connect to its ephemeral CDP endpoint."""
        if not isinstance(headless, bool):
            raise TypeError("headless must be a bool")
        if not isinstance(stealth, bool):
            raise TypeError("stealth must be a bool")
        if channel is not None and _core.normalize_browser_channel(channel) is None:
            raise ValueError(
                "channel must be one of chrome, chromium, msedge, brave, chrome-headless-shell"
            )
        startup_timeout_s = ensure_timeout(startup_timeout, 30.0)
        command_timeout_s = ensure_timeout(command_timeout, 30.0)
        normalized_viewport = normalize_viewport(viewport)
        if user_agent is not None and (not isinstance(user_agent, str) or not user_agent):
            raise ValueError("user_agent must be a non-empty string or None")
        for value, name in ((locale, "locale"), (timezone, "timezone")):
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError(f"{name} must be a non-empty string or None")
        normalized_headers = headers_to_dict(extra_headers) if extra_headers else {}
        resolved_path, _family = resolve_browser_path(
            executable_path, channel, extra_paths=extra_browser_paths
        )
        if user_data_dir is None:
            profile_dir = Path(tempfile.mkdtemp(prefix="rwebly-profile-"))
            owns_profile = True
        else:
            profile_dir = Path(os.fspath(user_data_dir)).expanduser().resolve()
            profile_dir.mkdir(parents=True, exist_ok=True)
            owns_profile = False
            existing_port = profile_dir / "DevToolsActivePort"
            if existing_port.exists():
                # A stale file from an earlier crashed browser must not be
                # mistaken for this launch's endpoint.
                try:
                    existing_port.unlink()
                except OSError:
                    pass
        flags = build_launch_args(
            profile_dir,
            headless=headless,
            stealth=stealth,
            args=args,
            viewport=normalized_viewport,
            proxy=proxy,
            proxy_bypass=proxy_bypass,
            window_size=window_size,
        )
        command = [resolved_path, *flags, "about:blank"]
        proc_env = os.environ.copy()
        if env:
            if not isinstance(env, Mapping):
                raise TypeError("env must be a mapping of strings")
            proc_env.update({str(key): str(value) for key, value in env.items()})
        stderr_path = profile_dir / ".rwebly-stderr.log"
        stderr_file = open(stderr_path, "wb")
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            if creationflags:
                kwargs["creationflags"] = creationflags
        else:
            kwargs["start_new_session"] = True
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=stderr_file,
                env=proc_env,
                **kwargs,
            )
        except Exception as exc:
            stderr_file.close()
            if owns_profile:
                shutil.rmtree(profile_dir, ignore_errors=True)
            raise BrowserLaunchError(f"failed to start browser {resolved_path!r}: {exc}") from exc
        finally:
            try:
                stderr_file.close()
            except Exception:
                pass

        loop = asyncio.get_running_loop()
        deadline = loop.time() + startup_timeout_s
        endpoint: tuple[int, str] | None = None
        last_error = ""
        while True:
            if process.returncode is not None:
                # Drain the transport so the event loop does not warn about an
                # unclosed subprocess after an early browser exit.
                try:
                    await process.wait()
                except Exception:
                    pass
                last_error = _read_stderr(stderr_path)
                if owns_profile:
                    shutil.rmtree(profile_dir, ignore_errors=True)
                raise BrowserLaunchError(
                    f"browser exited during startup with code {process.returncode}"
                    + (f": {last_error}" if last_error else "")
                )
            endpoint = _core.read_devtools_active_port(str(profile_dir))
            if endpoint is not None:
                break
            if loop.time() >= deadline:
                await _terminate_process_tree(process)
                last_error = _read_stderr(stderr_path)
                if owns_profile:
                    shutil.rmtree(profile_dir, ignore_errors=True)
                raise BrowserLaunchError(
                    f"browser did not expose DevToolsActivePort within {startup_timeout_s}s"
                    + (f": {last_error}" if last_error else "")
                )
            await asyncio.sleep(0.04)

        port, ws_path = endpoint
        ws_endpoint = f"ws://127.0.0.1:{port}{ws_path}"
        try:
            connection = await CDPConnection.connect(
                ws_endpoint,
                timeout=command_timeout_s,
                default_timeout=command_timeout_s,
            )
        except Exception as exc:
            await _terminate_process_tree(process)
            if owns_profile:
                shutil.rmtree(profile_dir, ignore_errors=True)
            raise BrowserLaunchError(f"failed to connect to browser DevTools endpoint: {exc}") from exc

        options = {
            "viewport": normalized_viewport,
            "user_agent": user_agent,
            "locale": locale,
            "timezone": timezone,
            "extra_headers": normalized_headers,
        }
        browser = cls(
            connection,
            ws_endpoint,
            process=process,
            user_data_dir=profile_dir,
            owns_browser=True,
            owns_profile=owns_profile,
            headless=headless,
            executable_path=resolved_path,
            default_options=options,
            command_timeout=command_timeout_s,
        )
        try:
            await browser._post_connect(attach_existing=False)
            if close_initial_targets:
                await browser._close_startup_targets()
        except Exception as exc:
            await browser.close()
            raise BrowserLaunchError(f"failed to initialise browser session: {exc}") from exc
        return browser

    @classmethod
    async def connect(
        cls,
        *,
        ws_endpoint: str | None = None,
        host: str = "127.0.0.1",
        port: int = 9222,
        timeout: float = 15.0,
        command_timeout: float = 30.0,
        auto_attach: bool = True,
    ) -> "Browser":
        """Connect to an already running Chrome/Chromium with remote debugging enabled."""
        if ws_endpoint is None:
            if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
                raise ValueError("port must be an integer between 1 and 65535")
            version_url = f"http://{_format_host(host)}:{port}/json/version"
            try:
                info = await asyncio.to_thread(_http_get_json, version_url, ensure_timeout(timeout, 15.0))
            except Exception as exc:
                raise ConnectionClosedError(f"could not reach Chrome at {version_url}: {exc}") from exc
            ws_endpoint = info.get("webSocketDebuggerUrl")
            if not isinstance(ws_endpoint, str) or not ws_endpoint:
                raise ConnectionClosedError(f"{version_url} did not return a webSocketDebuggerUrl")
        connection = await CDPConnection.connect(
            ws_endpoint,
            timeout=ensure_timeout(timeout, 15.0),
            default_timeout=ensure_timeout(command_timeout, 30.0),
        )
        browser = cls(
            connection,
            ws_endpoint,
            process=None,
            user_data_dir=None,
            owns_browser=False,
            owns_profile=False,
            headless=False,
            executable_path=None,
            default_options={"viewport": None, "user_agent": None, "locale": None, "timezone": None, "extra_headers": {}},
            command_timeout=command_timeout,
        )
        try:
            await browser._post_connect(attach_existing=auto_attach)
        except Exception:
            await browser.close()
            raise
        return browser

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def connected(self) -> bool:
        return not self._closed and self.connection.connected

    @property
    def pages(self) -> list[Page]:
        return [page for page in self._pages.values() if not page.closed]

    @property
    def contexts(self) -> list[BrowserContext]:
        return [context for context in self._contexts if not context.closed]

    @property
    def default_context(self) -> BrowserContext:
        return self._default_context

    @property
    def pid(self) -> int | None:
        return self.process.pid if self.process is not None else None

    @property
    def browser_version(self) -> str:
        return self.version.browser if self.version is not None else ""

    @property
    def user_agent(self) -> str:
        return self.version.user_agent if self.version is not None else ""

    def __repr__(self) -> str:
        state = "closed" if self._closed else "open"
        return f"<Browser {self.browser_version or 'unknown'} state={state} pages={len(self.pages)}>"

    # ------------------------------------------------------------------
    # Internal setup / shutdown
    # ------------------------------------------------------------------

    async def _send(self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        if self._closed:
            raise RWeblyError("browser is closed")
        effective = self._command_timeout if timeout is None else float(timeout)
        return await self.connection.send(method, params, timeout=effective)

    async def _post_connect(self, *, attach_existing: bool) -> None:
        self.connection.add_handler(self._on_browser_event)
        try:
            await self._send("Target.setDiscoverTargets", {"discover": True})
        except CDPError:  # pragma: no cover - older Chromium
            pass
        raw = await self._send("Browser.getVersion")
        self.version = BrowserInfo(
            browser=str(raw.get("product", "")),
            protocol_version=str(raw.get("protocolVersion", "")),
            revision=str(raw.get("revision", "")),
            user_agent=str(raw.get("userAgent", "")),
            javascript_version=str(raw.get("jsVersion", "")),
            raw=raw,
        )
        if attach_existing:
            await self._attach_existing_pages()

    async def _close_startup_targets(self) -> None:
        targets = await self._send("Target.getTargets")
        for target in targets.get("targetInfos", []):
            if target.get("type") == "page":
                try:
                    await self._send("Target.closeTarget", {"targetId": target["targetId"]}, timeout=5.0)
                except CDPError:
                    pass

    async def _attach_existing_pages(self) -> None:
        targets = await self._send("Target.getTargets")
        for target in targets.get("targetInfos", []):
            target_id = target.get("targetId")
            if target.get("type") != "page" or not target_id or target_id in self._pages:
                continue
            try:
                await self._attach_target(target_id, url=None)
            except CDPError:
                continue

    async def _attach_target(self, target_id: str, *, url: str | None) -> Page:
        attached = await self._send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
        session_id = attached.get("sessionId")
        if not session_id:
            raise RWeblyError("Target.attachToTarget did not return a sessionId")
        page = Page(
            self,
            self.connection,
            target_id,
            str(session_id),
            self._default_context,
            options={},
            command_timeout=self._command_timeout,
            default_timeout=self._command_timeout,
        )
        self._pages[target_id] = page
        self._default_context._pages.append(page)
        try:
            await page._initialize()
            if url and url != "about:blank":
                await page.goto(url)
        except Exception:
            await page.close()
            raise
        return page

    async def _create_page(self, context: BrowserContext, url: str, options: dict[str, Any]) -> Page:
        if self._closed:
            raise RWeblyError("browser is closed")
        if not isinstance(url, str) or not url:
            raise ValueError("url must be a non-empty string")
        params: dict[str, Any] = {"url": "about:blank"}
        if context.id is not None:
            params["browserContextId"] = context.id
        created = await self._send("Target.createTarget", params)
        target_id = created.get("targetId")
        if not target_id:
            raise RWeblyError("Target.createTarget did not return a targetId")
        try:
            attached = await self._send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
            session_id = attached.get("sessionId")
            if not session_id:
                raise RWeblyError("Target.attachToTarget did not return a sessionId")
            page = Page(
                self,
                self.connection,
                target_id,
                str(session_id),
                context,
                options=options,
                command_timeout=self._command_timeout,
                default_timeout=self._command_timeout,
            )
            self._pages[target_id] = page
            context._pages.append(page)
            await page._initialize()
            if url != "about:blank":
                await page.goto(url)
            return page
        except Exception:
            try:
                await self._send("Target.closeTarget", {"targetId": target_id}, timeout=5.0)
            except Exception:
                pass
            page_obj = self._pages.get(target_id)
            if page_obj is not None:
                page_obj._mark_closed()
                self._page_closed(page_obj)
            raise

    def _on_browser_event(self, event: CDPEvent) -> None:
        if event.method == "Target.targetDestroyed":
            target_id = event.params.get("targetId")
            page = self._pages.get(target_id) if isinstance(target_id, str) else None
            if page is not None:
                page._mark_closed()
                self._page_closed(page)
        elif event.method == "Target.detachedFromTarget":
            session_id = event.params.get("sessionId")
            if session_id:
                for page in list(self._pages.values()):
                    if page.session_id == session_id:
                        page._mark_closed()
                        self._page_closed(page)
                        break

    def _page_closed(self, page: Page) -> None:
        if self._pages.get(page.target_id) is page:
            self._pages.pop(page.target_id, None)
        try:
            page.context._pages.remove(page)
        except ValueError:
            pass

    async def new_page(
        self,
        url: str = "about:blank",
        *,
        viewport: Any = UNSET,
        user_agent: Any = UNSET,
        locale: Any = UNSET,
        timezone: Any = UNSET,
        extra_headers: Any = UNSET,
    ) -> Page:
        """Create a new page in the default browser context."""
        return await self._default_context.new_page(
            url,
            viewport=viewport,
            user_agent=user_agent,
            locale=locale,
            timezone=timezone,
            extra_headers=extra_headers,
        )

    async def new_context(
        self,
        *,
        viewport: Any = UNSET,
        user_agent: Any = UNSET,
        locale: Any = UNSET,
        timezone: Any = UNSET,
        extra_headers: Any = UNSET,
    ) -> BrowserContext:
        """Create an isolated incognito context with its own cookies and storage."""
        if self._closed:
            raise RWeblyError("browser is closed")
        options = dict(self._default_context._options)
        merged = self._default_context._merged_options(
            viewport=viewport,
            user_agent=user_agent,
            locale=locale,
            timezone=timezone,
            extra_headers=extra_headers,
        )
        # _merged_options starts from the same base options; use its result.
        options = merged
        created = await self._send("Target.createBrowserContext", {"disposeOnDetach": False})
        context_id = created.get("browserContextId")
        if not context_id:
            raise RWeblyError("Target.createBrowserContext did not return a browserContextId")
        context = BrowserContext(self, str(context_id), options)
        self._contexts.append(context)
        return context

    async def disconnect(self) -> None:
        """Close the WebSocket without shutting down the browser when connected externally."""
        if self._owns_browser:
            await self.close()
            return
        async with self._close_lock:
            if self._closed:
                return
            for page in list(self._pages.values()):
                page._mark_closed()
            self._pages.clear()
            self._default_context._pages.clear()
            self._closed = True
            await self.connection.close()

    async def close(self) -> None:
        """Close the browser (if launched by RWebly) and release all resources."""
        async with self._close_lock:
            if self._closed:
                return
            pages = list(self._pages.values())
            if self._owns_browser:
                try:
                    await self._send("Browser.close", timeout=5.0)
                except Exception:
                    pass
                for page in pages:
                    page._mark_closed()
                self._pages.clear()
                self._default_context._pages.clear()
                for context in self._contexts:
                    context._pages.clear()
                    context._closed = True
                self._contexts.clear()
                await self.connection.close()
                self._closed = True
                proc = self.process
                if proc is not None:
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=5.0)
                    except asyncio.TimeoutError:
                        await _terminate_process_tree(proc)
                if self._owns_profile and self.user_data_dir is not None:
                    _remove_tree(self.user_data_dir)
            else:
                for page in pages:
                    page._mark_closed()
                self._pages.clear()
                self._default_context._pages.clear()
                for context in self._contexts:
                    context._pages.clear()
                    context._closed = True
                self._contexts.clear()
                self._closed = True
                await self.connection.close()

    async def __aenter__(self) -> "Browser":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()


def _read_stderr(path: Path) -> str:
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = [line.strip() for line in data.splitlines() if line.strip()]
    markers = ("FATAL", "ERROR:", "No usable sandbox", "sandbox", "Missing X server", "cannot open display")
    important = [line for line in lines if any(marker in line for marker in markers)]
    if important:
        return " | ".join(important[:6])[:1200]
    return " | ".join(lines[-8:])[:1200]


def _remove_tree(path: Path) -> None:
    for _ in range(5):
        if not path.exists():
            return
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        # Chrome child processes can hold profile files for a short moment on Windows.
        import time as _time

        _time.sleep(0.1)


async def _terminate_process_tree(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    if os.name == "nt":
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/PID",
                str(process.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=10.0)
        except Exception:
            pass
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except Exception:
            pass
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(process.wait(), timeout=5.0)
    except Exception:  # pragma: no cover
        pass


async def launch(
    executable_path: str | os.PathLike[str] | None = None,
    **kwargs: Any,
) -> Browser:
    """Launch a Chromium-based browser and return a connected :class:`Browser`."""
    return await Browser.launch(executable_path, **kwargs)


async def connect(
    *,
    ws_endpoint: str | None = None,
    host: str = "127.0.0.1",
    port: int = 9222,
    timeout: float = 15.0,
    command_timeout: float = 30.0,
    auto_attach: bool = True,
) -> Browser:
    """Connect to an existing browser over CDP (HTTP ``/json/version`` discovery by default)."""
    return await Browser.connect(
        ws_endpoint=ws_endpoint,
        host=host,
        port=port,
        timeout=timeout,
        command_timeout=command_timeout,
        auto_attach=auto_attach,
    )
