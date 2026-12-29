# Contributing to RWebly

Thanks for helping improve RWebly! RWebly is a small library with a strict philosophy:

1. **Direct CDP only** — no Node.js driver, no Selenium, no hidden helper process.
2. **No script injection** — never call `Page.addScriptToEvaluateOnNewDocument`, never patch page
   globals, and never call `Runtime.evaluate` implicitly during page lifecycle operations.
3. **Honest claims** — benchmarks and documentation must report measured numbers with scope and
   caveats. Do not claim stealth beyond the `webdriver` launch flag.
4. **Small dependency footprint** — runtime dependency is `websockets>=12`; do not add heavy
   runtime dependencies.
5. **Stable, typed public API** — every public function carries type hints and clear docstrings.

## Development setup

Requirements: Python 3.9+, Rust stable (with `rustfmt` and `clippy`), a Chromium-family browser
(Chrome, Chromium, Edge or Brave). Playwright's Chromium is discovered automatically if installed
with `playwright install chromium`.

```bash
git clone https://github.com/coffeecms/rwebly
cd rwebly
python -m pip install "maturin>=1.8,<2" websockets
python -m pip install -e . --no-build-isolation
python -m pip install pytest pytest-asyncio pytest-cov hypothesis playwright psutil Pillow PyYAML
```

## Running checks

```bash
# Rust
cargo fmt --all -- --check
cargo clippy --all-targets -- -D warnings
cargo test --all-targets

# Python
python -m pytest -q
python -m pytest -q --cov=rwebly --cov-branch --cov-report=term-missing:skip-covered

# CLI smoke tests
python -m rwebly --version
python -m rwebly browsers

# Benchmark (optional, writes benchmarks/results/latest.{json,md})
python benchmarks/benchmark.py --runs 3

# Release readiness
python scripts/check_release.py
```

The browser test-suite uses `tests/assets/web` through a local threaded HTTP server and a single
shared headless browser fixture per test session. Tests run in a few dozen seconds.

## What to test

* **CDP transport changes** — add or extend tests in `tests/test_02_cdp_connection.py` using the
  mock WebSocket server (no real browser needed).
* **Launch/flag changes** — extend `tests/test_03_browser_launch.py` and unit tests in
  `tests/test_01_api_utils.py`; spy on CDP commands if lifecycle behaviour changes.
* **Page/DOM/input changes** — add real-browser tests using the fixtures in `tests/conftest.py`
  and pages in `tests/assets/web/`.
* **Security properties** — keep `tests/test_10_security_robustness.py` green; it enforces
  loopback binding, no hidden evaluation and injection-safe selectors.

## Adding a public API

1. Implement it in the appropriate module (`page.py`, `element.py`, `browser.py`, `cdp.py`).
2. Export it from `python/rwebly/__init__.py` and add it to `__all__` if it is public.
3. Add docstrings, validation, and tests (positive, negative, and closed/stale object cases).
4. Document behaviour in `README.md` and `docs/api.md`.

## Code style

* Python: follow the existing style (future annotations, `slots` dataclasses where useful, explicit
  validation, no implicit `Runtime.evaluate`). Keep lines reasonable and avoid noisy dependencies.
* Rust: `cargo fmt` and `cargo clippy -- -D warnings` must pass. The extension only exposes small,
  well-tested helpers; keep it free of unsafe code.
* Do not add unfinished-work markers or placeholder URLs. `scripts/check_release.py` rejects them.

## Pull requests

* Branch from `main`, keep changes focused, and add tests.
* Update `CHANGELOG.md` under an `Unreleased` heading for user-visible changes.
* Make sure CI passes on Windows, Linux and macOS (as applicable).
* Describe the motivation, the API change and the tests you ran.

## Developer attribution

RWebly is developed and maintained by [MintSource](https://mintsource.dev/?utm_source=github&utm_medium=contributing&utm_campaign=rwebly).
By contributing you agree your contributions are licensed under the MIT License.

## Code of Conduct

Participation is governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
