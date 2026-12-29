#!/usr/bin/env python3
"""Release readiness checker for RWebly.

Usage::

    python scripts/check_release.py            # metadata, assets, docs, tests
    python scripts/check_release.py --build    # also build wheel + sdist into dist/
    python scripts/check_release.py --allow-dirty

Exits with status 0 only if every check passes.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "PUBLISHING.md",
    "pyproject.toml",
    "Cargo.toml",
    "Cargo.lock",
    "mkdocs.yml",
    ".gitignore",
    ".gitattributes",
    "python/rwebly/__init__.py",
    "python/rwebly/__main__.py",
    "python/rwebly/_core.pyi",
    "python/rwebly/py.typed",
    "python/rwebly/cdp.py",
    "python/rwebly/browser.py",
    "python/rwebly/page.py",
    "python/rwebly/element.py",
    "python/rwebly/errors.py",
    "python/rwebly/_utils.py",
    "python/rwebly/cli.py",
    "src/lib.rs",
    "tests/conftest.py",
    "tests/server.py",
    "tests/assets/manifest.json",
    "tests/assets/logo.png",
    "tests/assets/upload.txt",
    "tests/assets/upload2.txt",
    "tests/assets/web/index.html",
    "tests/assets/web/page2.html",
    "tests/assets/web/dom.html",
    "tests/assets/web/form.html",
    "tests/assets/web/dialogs.html",
    "tests/assets/web/network.html",
    "tests/assets/web/scroll.html",
    "tests/test_01_api_utils.py",
    "tests/test_02_cdp_connection.py",
    "tests/test_03_browser_launch.py",
    "tests/test_04_page_navigation.py",
    "tests/test_05_events_dialogs.py",
    "tests/test_06_dom_elements.py",
    "tests/test_07_actions_input.py",
    "tests/test_08_contexts_cookies.py",
    "tests/test_09_media_cli.py",
    "tests/test_10_security_robustness.py",
    "tests/test_11_packaging.py",
    "assets/logo.svg",
    "assets/logo.png",
    "assets/favicon.png",
    "assets/social-preview.png",
    "assets/architecture.svg",
    "assets/manifest.json",
    "benchmarks/benchmark.py",
    "benchmarks/results/latest.md",
    "benchmarks/results/latest.json",
    "scripts/generate_assets.py",
    "scripts/check_release.py",
    "docs/index.md",
    "docs/migration.md",
    "docs/architecture.md",
    "docs/api.md",
    "docs/performance.md",
    "docs/development.md",
    "docs/vi/README.md",
    "docs/robots.txt",
    "overrides/main.html",
    "examples/quickstart.py",
    "examples/dom_and_locators.py",
    "examples/forms_and_input.py",
    "examples/contexts_and_cookies.py",
    "examples/screenshot_pdf.py",
    "examples/connect_existing.py",
    ".github/workflows/ci.yml",
    ".github/workflows/release.yml",
    ".github/workflows/docs.yml",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/ISSUE_TEMPLATE/feature_request.yml",
    ".github/pull_request_template.md",
]


class Checker:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.passed = 0

    def check(self, condition: bool, message: str) -> None:
        if condition:
            self.passed += 1
            print(f"  [ok]   {message}")
        else:
            self.failures.append(message)
            print(f"  [FAIL] {message}")

    def section(self, title: str) -> None:
        print(f"\n{title}")


def read_version_pyproject() -> str | None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib

        data = tomllib.loads(text)
        return data.get("project", {}).get("version")
    except ModuleNotFoundError:  # Python < 3.11
        match = re.search(r'(?ms)^\[project\].*?^version\s*=\s*"([^"]+)"', text)
        return match.group(1) if match else None


def read_version_cargo() -> str | None:
    text = (ROOT / "Cargo.toml").read_text(encoding="utf-8")
    match = re.search(r'(?ms)^\[package\].*?^version\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else None


def read_version_lock() -> str | None:
    text = (ROOT / "Cargo.lock").read_text(encoding="utf-8")
    match = re.search(r'(?ms)^name = "rwebly"\nversion = "([^"]+)"', text)
    return match.group(1) if match else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", action="store_true", help="build wheel and sdist into dist/")
    parser.add_argument("--skip-tests", action="store_true", help="skip pytest collection count")
    parser.add_argument("--allow-dirty", action="store_true", help="allow uncommitted git changes")
    args = parser.parse_args(argv)

    checker = Checker()

    checker.section("1. Required files")
    missing = [name for name in REQUIRED_FILES if not (ROOT / name).is_file()]
    checker.check(not missing, f"all {len(REQUIRED_FILES)} required files exist" + (f" (missing: {missing})" if missing else ""))

    checker.section("2. Version consistency")
    py_version = read_version_pyproject()
    cargo_version = read_version_cargo()
    lock_version = read_version_lock()
    checker.check(bool(py_version), f"pyproject version present ({py_version})")
    checker.check(py_version == cargo_version, "pyproject version == Cargo.toml version")
    checker.check(cargo_version == lock_version, "Cargo.toml version == Cargo.lock version")
    try:
        sys.path.insert(0, str(ROOT / "python"))
        import rwebly  # type: ignore[import-not-found]

        installed = rwebly.__version__
        checker.check(installed == py_version, f"installed extension version matches metadata ({installed})")
        benchmark_version = json.loads((ROOT / "benchmarks" / "results" / "latest.json").read_text(encoding="utf-8")).get("rwebly_version")
        checker.check(benchmark_version == py_version, f"benchmark report version matches metadata ({benchmark_version})")
    except Exception as exc:  # pragma: no cover - developer feedback
        checker.check(False, f"rwebly import works ({type(exc).__name__}: {exc})")

    checker.section("3. Assets and manifests")
    for manifest_path in (ROOT / "assets" / "manifest.json", ROOT / "tests" / "assets" / "manifest.json"):
        if not manifest_path.exists():
            checker.check(False, f"manifest exists: {manifest_path.relative_to(ROOT)}")
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        listed = [item["path"] for item in manifest.get("files", [])] if isinstance(manifest.get("files"), list) and manifest.get("files") and isinstance(manifest["files"][0], dict) else manifest.get("files", [])
        missing_assets = [rel for rel in listed if not (ROOT / rel).is_file()]
        checker.check(bool(listed) and not missing_assets, f"{manifest_path.relative_to(ROOT)} lists existing files")

    checker.section("4. Metadata and documentation")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    cargo_text = (ROOT / "Cargo.toml").read_text(encoding="utf-8")
    checker.check('name = "rwebly"' in pyproject, "project name is rwebly")
    checker.check('requires-python = ">=3.9"' in pyproject, "requires-python is >=3.9")
    checker.check('"websockets>=12"' in pyproject, "runtime dependency is websockets>=12")
    for keyword in ("maturin", "pyo3", "abi3-py39", "extension-module"):
        checker.check(keyword in pyproject + cargo_text, f"build config mentions {keyword}")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    checker.check(len(readme) > 5_000, "README is substantial")
    for token in ("rwebly", "playwright", "selenium", "benchmark", "DevTools Protocol", "MIT", "navigator.webdriver"):
        checker.check(token.lower() in readme.lower(), f"README mentions {token}")
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    checker.check("MIT License" in license_text, "LICENSE is MIT")
    pyi = (ROOT / "python" / "rwebly" / "_core.pyi").read_text(encoding="utf-8")
    compile(pyi, "_core.pyi", "exec")
    for stub_name in ("discover_browsers", "find_browser", "read_devtools_active_port", "normalize_browser_channel", "engine_version"):
        checker.check(stub_name in pyi, f"_core.pyi declares {stub_name}")
    python_files = sorted((ROOT / "python" / "rwebly").glob("*.py"))
    for path in python_files:
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
    checker.check(True, f"all {len(python_files)} Python modules compile")
    public_init = (ROOT / "python" / "rwebly" / "__init__.py").read_text(encoding="utf-8")
    checker.check("__all__" in public_init, "public package defines __all__")
    checker.check((ROOT / "python" / "rwebly" / "py.typed").exists(), "py.typed marker is shipped")

    checker.section("4b. Developer attribution and SEO metadata")
    checker.check('name = "MintSource"' in pyproject, "PyPI author is MintSource")
    checker.check("https://github.com/coffeecms/rwebly" in pyproject, "pyproject repository points to coffeecms/rwebly")
    checker.check("https://github.com/coffeecms/rwebly" in cargo_text, "Cargo repository points to coffeecms/rwebly")
    checker.check("mintsource.dev" in pyproject and "utm_source=pypi" in pyproject, "PyPI project URLs market mintsource.dev with UTM")
    checker.check("mintsource.dev" in cargo_text, "Cargo homepage links to mintsource.dev")
    checker.check(
        "rwebly/rwebly" not in pyproject and "rwebly/rwebly" not in cargo_text and "rwebly/rwebly" not in readme,
        "no placeholder rwebly/rwebly URLs remain",
    )
    checker.check("## Developed by MintSource" in readme, "README carries the MintSource developer section")
    checker.check("mintsource.dev" in readme and "utm_source=github" in readme, "README marketing links carry UTM parameters")
    checker.check("## Frequently asked questions (FAQ)" in readme, "README includes a search-friendly FAQ")
    try:
        import rwebly as _rw  # type: ignore[import-not-found]

        checker.check(_rw.__author__ == "MintSource", "package __author__ is MintSource")
        checker.check(_rw.__developer_url__ == "https://mintsource.dev", "package exposes __developer_url__")
        checker.check(_rw.__url__ == "https://github.com/coffeecms/rwebly", "package exposes the canonical GitHub URL")
        checker.check(_rw.__license__ == "MIT", "package exposes the MIT license")
    except Exception as exc:  # pragma: no cover - developer feedback
        checker.check(False, f"developer metadata import failed ({type(exc).__name__}: {exc})")
    mkdocs_text = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    overrides = (ROOT / "overrides" / "main.html").read_text(encoding="utf-8")
    robots = (ROOT / "docs" / "robots.txt").read_text(encoding="utf-8")
    for token in ("site_url: https://coffeecms.github.io/rwebly/", "site_description:", "site_author: MintSource", "https://github.com/coffeecms/rwebly", "mintsource.dev"):
        checker.check(token in mkdocs_text, f"mkdocs.yml contains {token!r}")
    for token in ('application/ld+json', '"@type": "SoftwareApplication"', '"@type": "FAQPage"', "mintsource.dev", "coffeecms/rwebly"):
        checker.check(token in overrides, f"overrides/main.html contains {token!r}")
    checker.check("Sitemap: https://coffeecms.github.io/rwebly/sitemap.xml" in robots, "robots.txt points at the docs sitemap")
    development_doc = (ROOT / "docs" / "development.md").read_text(encoding="utf-8")
    checker.check("MintSource" in development_doc, "development guide credits MintSource")
    vi_doc = (ROOT / "docs" / "vi" / "README.md").read_text(encoding="utf-8")
    checker.check("MintSource" in vi_doc and len(vi_doc) > 3_000, "Vietnamese guide is substantial and credits MintSource")

    checker.section("5. Source hygiene")
    marker_pattern = re.compile(r"\b(?:TODO|FIXME|XXX)\b|OWNER/REPO")
    offenders: list[str] = []
    for folder in ("src", "python", "tests", "examples", "benchmarks", "scripts", "docs"):
        base = ROOT / folder
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in {".rs", ".py", ".pyi", ".md", ".toml", ".yml", ".yaml", ".txt"}:
                continue
            if path.name == "check_release.py":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if marker_pattern.search(text):
                offenders.append(str(path.relative_to(ROOT)))
    for doc in (ROOT / "README.md", ROOT / "CHANGELOG.md", ROOT / "SECURITY.md", ROOT / "CONTRIBUTING.md", ROOT / "PUBLISHING.md"):
        if marker_pattern.search(doc.read_text(encoding="utf-8")):
            offenders.append(doc.name)
    checker.check(not offenders, "no TODO/FIXME/placeholder markers in sources" + (f" ({offenders})" if offenders else ""))

    checker.section("6. Workflows")
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for token in ("cargo fmt", "cargo clippy", "cargo test", "pytest", "maturin", "playwright install chromium"):
        checker.check(token in ci, f"ci.yml contains {token!r}")
    for token in ("PyO3/maturin-action", "pypi-publish", "release", "playwright install --with-deps chromium", "universal2-apple-darwin"):
        checker.check(token in release, f"release.yml contains {token!r}")
    checker.check("windows-latest" in ci and "ubuntu-latest" in ci and "macos-15-intel" in ci, "CI covers Windows, Linux and macOS")
    docs_workflow = (ROOT / ".github" / "workflows" / "docs.yml").read_text(encoding="utf-8")
    for token in ("mkdocs build --strict", "actions/upload-pages-artifact", "actions/deploy-pages", "pages: write"):
        checker.check(token in docs_workflow, f"docs.yml contains {token!r}")

    checker.section("7. Test suite and benchmarks")
    if args.skip_tests:
        checker.check(True, "test collection skipped (--skip-tests)")
    else:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        match = re.search(r"(\d+)\s+tests? collected", proc.stdout + proc.stderr)
        collected = int(match.group(1)) if match else 0
        checker.check(proc.returncode == 0, "pytest collection succeeds")
        checker.check(collected >= 200, f"test suite contains at least 200 collectible tests (found {collected})")
        bench = json.loads((ROOT / "benchmarks" / "results" / "latest.json").read_text(encoding="utf-8"))
        checker.check(set(bench.get("scenarios", {})) >= {"startup", "workflow", "navigation", "dom_actions"}, "benchmark covers all scenarios")
        for engine in ("rwebly", "playwright"):
            checker.check(all(engine in bench["scenarios"][name] for name in bench["scenarios"]), f"benchmark includes {engine}")
        startup = bench["scenarios"]["startup"]["comparison"]
        checker.check(startup.get("driver_layer_rss_reduction_pct", 0) > 0, f"benchmark reports driver-layer reduction ({startup.get('driver_layer_rss_reduction_pct')}%)")
        checker.check(startup.get("total_tree_rss_reduction_pct") is not None, "benchmark reports total-tree reduction honestly")

    checker.section("8. Git working tree")
    if (ROOT / ".git").exists():
        proc = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True)
        dirty = bool(proc.stdout.strip())
        if args.allow_dirty:
            checker.check(True, "git working tree cleanliness not enforced (--allow-dirty)")
        else:
            checker.check(proc.returncode == 0 and not dirty, "git working tree is clean")
    else:
        checker.check(True, "not a git repository yet (skipped)")

    if args.build:
        checker.section("9. Build distributions")
        maturin = shutil.which("maturin")
        checker.check(maturin is not None, "maturin executable is available")
        if maturin is not None:
            dist = ROOT / "dist"
            dist.mkdir(exist_ok=True)
            proc = subprocess.run(
                [maturin, "build", "--release", "--sdist", "--out", str(dist)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode != 0:
                print(proc.stdout[-2000:])
                print(proc.stderr[-2000:])
            checker.check(proc.returncode == 0, "maturin builds wheel + sdist")
            artifacts = sorted(dist.glob("rwebly-*"))
            checker.check(any(path.suffix == ".whl" for path in artifacts), "wheel artifact exists in dist/")
            checker.check(any(path.name.endswith(".tar.gz") for path in artifacts), "sdist artifact exists in dist/")
            for artifact in artifacts:
                checker.check(artifact.stat().st_size > 1_000, f"{artifact.name} is non-trivial ({artifact.stat().st_size} bytes)")

    print("\n" + "=" * 64)
    if checker.failures:
        print(f"NOT READY: {len(checker.failures)} check(s) failed, {checker.passed} passed")
        for failure in checker.failures:
            print(f"  - {failure}")
        return 1
    print(f"READY TO PUBLISH: {checker.passed} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
