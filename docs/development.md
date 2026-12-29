---
title: Development & MintSource — building, testing and releasing RWebly
description: How RWebly is built and maintained by MintSource — repository layout, Rust and Python test commands, benchmark and release processes, and ways to work with the studio.
keywords: rwebly development, MintSource, contribute rwebly, PyO3 maturin project, Rust Python library studio
---

# Development & MintSource

RWebly is designed, built and maintained by **[MintSource](https://mintsource.dev/?utm_source=docs&utm_medium=development&utm_campaign=rwebly&utm_content=intro)**,
an independent software studio that builds production-ready developer tools on Rust, Python, Go and
PostgreSQL. This page explains how the project is organised and how to contribute.

## Repository layout

```
rwebly/
├── src/lib.rs                 Rust PyO3 helper: browser discovery, DevToolsActivePort, channels
├── python/rwebly/
│   ├── __init__.py            public exports, metadata, __version__
│   ├── cdp.py                 asyncio WebSocket CDP transport
│   ├── browser.py             launch/connect, flags, Browser, BrowserContext
│   ├── page.py                navigation, waits, evaluate, DOM, events, cookies, media
│   ├── element.py             ElementHandle, Locator, keyboard map, transient helpers
│   ├── errors.py              exception hierarchy
│   ├── _utils.py              option parsing and validation helpers
│   ├── cli.py / __main__.py   `rwebly` command line
│   ├── _core.pyi / py.typed   typing artefacts
├── tests/                     pytest suite + web assets + local HTTP server
├── benchmarks/                RWebly vs Playwright harness + results
├── assets/                    generated logo, social preview, architecture, manifest
├── scripts/                   generate_assets.py, check_release.py
├── docs/                      MkDocs Material site (English + Vietnamese guide)
├── examples/                  runnable examples
└── .github/workflows/         ci.yml, release.yml, docs.yml
```

## Local workflow

```bash
python -m pip install "maturin>=1.8,<2" websockets
python -m pip install -e . --no-build-isolation
python -m pip install pytest pytest-asyncio pytest-cov hypothesis playwright psutil Pillow PyYAML
python -m playwright install chromium      # optional if you have Chrome/Edge already
```

### Rust checks

```bash
cargo fmt --all -- --check
cargo clippy --all-targets -- -D warnings
cargo test --all-targets
cargo doc --no-deps
```

`src/lib.rs` contains unit tests for channel normalisation, `DevToolsActivePort` parsing and
discovery tolerance. The crate has no `unsafe` code and no network or process APIs.

### Python checks

```bash
python -m pytest -q
python -m pytest -q --cov=rwebly --cov-branch --cov-report=term-missing:skip-covered
```

The suite has 340+ tests:

| File | Focus |
|---|---|
| `tests/test_01_api_utils.py` | metadata, errors, utilities, keyboard map, launch-arg builder, Rust helpers, cookie helpers |
| `tests/test_02_cdp_connection.py` | mock WebSocket server: ids, timeouts, errors, events, backlog, waiters, listeners, malformed frames |
| `tests/test_03_browser_launch.py` | real browser launch flags, `navigator.webdriver`, temp/persistent profiles, contexts, `connect()` |
| `tests/test_04_page_navigation.py` | `set_content`, `goto`, redirects, status codes, history, reload, waits, evaluate |
| `tests/test_05_events_dialogs.py` | console, pageerror, dialogs, raw CDP events |
| `tests/test_06_dom_elements.py` | ElementHandle, Locator, attributes, visibility, stale nodes, evaluate |
| `tests/test_07_actions_input.py` | clicks, hover, fill, type, keyboard, select, files, waiting |
| `tests/test_08_contexts_cookies.py` | isolated contexts, cookie APIs, emulation options |
| `tests/test_09_media_cli.py` | screenshots, PDF, CLI commands |
| `tests/test_10_security_robustness.py` | loopback binding, no hidden evaluation, injection-safe selectors, cleanup, concurrency, large payloads |
| `tests/test_11_packaging.py` | metadata, docs, assets, stubs, examples, workflows, packaging contract |

Browser tests use a session-scoped headless browser on a background asyncio thread and a local
threaded HTTP server serving `tests/assets/web/`. No test touches the public internet.

### Assets

```bash
python scripts/generate_assets.py
```

Regenerates `assets/logo.svg`, `logo.png`, `favicon.png`, `social-preview.png`,
`architecture.svg`, manifests with SHA-256 hashes, and `tests/assets/logo.png`. Output is
deterministic.

### Benchmarks

```bash
python benchmarks/benchmark.py --runs 3
```

Runs RWebly and Playwright in separate subprocesses against the same Chromium binary and updates
`benchmarks/results/latest.json` and `latest.md`. See [Performance & benchmarks](performance.md).

### Release readiness

```bash
python scripts/check_release.py --build --allow-dirty
```

Verifies required files, version consistency across `pyproject.toml`/`Cargo.toml`/`Cargo.lock` and
the compiled extension, assets, documentation/SEO tokens, source hygiene, workflow contents, test
collection (>= 200) and benchmark population, then optionally builds wheel + sdist. See
[`PUBLISHING.md`](https://github.com/coffeecms/rwebly/blob/main/PUBLISHING.md) for the release process.

## Continuous integration

* `ci.yml` — Rust formatting/clippy/tests/docs, then a Python matrix on Ubuntu (22.04 for 3.9,
  latest for 3.11/3.13), Windows and macOS with Playwright Chromium installed for real browser
  tests; plus a wheel/sdist build job checked with `twine check`.
* `docs.yml` — `mkdocs build --strict` and GitHub Pages deployment.
* `release.yml` — tag-triggered tests, abi3 wheels (Linux x86_64/aarch64, Windows x64, macOS
  universal2 for Intel and Apple Silicon), sdist, PyPI trusted publishing and GitHub Release.

## How this project was built

RWebly follows MintSource's “small, honest, production-grade” pattern used in
[`ropenpyxl`](https://github.com/coffeecms/ropenpyxl):

1. Start from the protocol (CDP) rather than wrapping another automation tool.
2. Put rarely-changing, platform-specific probing in a tiny Rust extension with unit tests.
3. Keep Python dependency-light and fully typed.
4. Prove claims with tests and reproducible benchmarks; state where claims stop (for example,
   the 60%+ memory saving applies to the driver layer, not the Chromium process tree).
5. Ship complete packaging: stubs, CLI, docs, SEO metadata, CI, release automation and a release
   gate script.

## Working with MintSource

MintSource builds custom Rust extensions, Python performance tooling, Go services and PostgreSQL
backends.

* Studio: [mintsource.dev](https://mintsource.dev/?utm_source=docs&utm_medium=development&utm_campaign=rwebly&utm_content=studio)
* Rust catalogue: [mintsource.dev/categories/rust-projects-libraries](https://mintsource.dev/categories/rust-projects-libraries?utm_source=docs&utm_medium=development&utm_campaign=rwebly&utm_content=catalogue)
* Work with us: [mintsource.dev/jobs](https://mintsource.dev/jobs?utm_source=docs&utm_medium=development&utm_campaign=rwebly&utm_content=jobs)
* GitHub: [github.com/coffeecms](https://github.com/coffeecms)

Contributions are welcome under the [MIT License](https://github.com/coffeecms/rwebly/blob/main/LICENSE);
read [`CONTRIBUTING.md`](https://github.com/coffeecms/rwebly/blob/main/CONTRIBUTING.md) and
[`CODE_OF_CONDUCT.md`](https://github.com/coffeecms/rwebly/blob/main/CODE_OF_CONDUCT.md) first.
Security reports follow [`SECURITY.md`](https://github.com/coffeecms/rwebly/blob/main/SECURITY.md).
