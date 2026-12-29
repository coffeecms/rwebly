"""Type stubs for the compiled Rust helper module."""

from __future__ import annotations

from typing import Sequence

__version__: str

def engine_version() -> str: ...
def normalize_browser_channel(channel: str) -> str | None: ...
def discover_browsers(
    extra_paths: Sequence[str] | None = None,
    include_playwright_cache: bool = True,
    include_headless_shell: bool = False,
) -> list[tuple[str, str, str]]: ...
def find_browser(
    channel: str | None = None,
    extra_paths: Sequence[str] | None = None,
    include_playwright_cache: bool = True,
    include_headless_shell: bool = False,
) -> tuple[str, str, str] | None: ...
def read_devtools_active_port(profile_dir: str) -> tuple[int, str] | None: ...
