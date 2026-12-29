"""Packaging, metadata, documentation/SEO, assets and repository contract tests."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

import pytest
from PIL import Image

import rwebly
from rwebly import _core

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "python" / "rwebly"


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _toml(relative: str) -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:  # pragma: no cover - Python 3.9/3.10
        pytest.skip("tomllib requires Python 3.11+")
    return tomllib.loads(_text(relative))


# ---------------------------------------------------------------------------
# Packaging metadata
# ---------------------------------------------------------------------------


def test_pyproject_project_metadata() -> None:
    data = _toml("pyproject.toml")
    project = data["project"]
    assert project["name"] == "rwebly"
    assert project["version"] == "1.0.0"
    assert project["requires-python"] == ">=3.9"
    assert project["dependencies"] == ["websockets>=12"]
    assert project["license"] == "MIT"
    assert project["authors"] == [{"name": "MintSource"}]
    assert project["maintainers"] == [{"name": "MintSource"}]
    assert project["readme"] == "README.md"
    assert project["scripts"]["rwebly"] == "rwebly.cli:main"
    assert "Programming Language :: Rust" in project["classifiers"]
    assert "Typing :: Typed" in project["classifiers"]
    assert "3.9" in " ".join(project["classifiers"])
    assert "playwright alternative" in project["keywords"]
    assert "selenium alternative" in project["keywords"]


def test_pyproject_urls_market_mintsource_with_utm() -> None:
    urls = _toml("pyproject.toml")["project"]["urls"]
    assert urls["Repository"] == "https://github.com/coffeecms/rwebly"
    assert urls["Source Code"] == "https://github.com/coffeecms/rwebly"
    assert urls["Homepage"].startswith("https://mintsource.dev/?")
    assert "utm_source=pypi" in urls["Homepage"] and "utm_campaign=rwebly" in urls["Homepage"]
    assert "MintSource (Developer)" in urls and "utm_source=pypi" in urls["MintSource (Developer)"]
    placeholder = "OWNER" + "/REPO"
    for value in urls.values():
        assert placeholder not in value and "rwebly/rwebly" not in value


def test_pyproject_build_and_pytest_config() -> None:
    data = _toml("pyproject.toml")
    assert data["build-system"]["build-backend"] == "maturin"
    assert any("maturin" in item for item in data["build-system"]["requires"])
    maturin = data["tool"]["maturin"]
    assert maturin["python-source"] == "python"
    assert maturin["module-name"] == "rwebly._core"
    assert "pyo3/extension-module" in maturin["features"]
    included = [item["path"] for item in maturin["include"]]
    assert "python/rwebly/py.typed" in included
    assert "python/rwebly/_core.pyi" in included
    assert "assets/**" in included
    pytest_cfg = data["tool"]["pytest"]["ini_options"]
    assert pytest_cfg["testpaths"] == ["tests"]
    assert pytest_cfg["asyncio_mode"] == "auto"
    assert any("error" == item for item in pytest_cfg["filterwarnings"])


def test_cargo_metadata() -> None:
    data = _toml("Cargo.toml")
    package = data["package"]
    assert package["name"] == "rwebly"
    assert package["version"] == "1.0.0"
    assert package["license"] == "MIT"
    assert package["authors"] == ["MintSource"]
    assert package["repository"] == "https://github.com/coffeecms/rwebly"
    assert "mintsource.dev" in package["homepage"]
    assert package["edition"]
    lib = data["lib"]
    assert lib["name"] == "_core"
    assert "cdylib" in lib["crate-type"] and "rlib" in lib["crate-type"]
    deps = data["dependencies"]["pyo3"]
    features = deps["features"] if isinstance(deps, dict) else []
    assert "extension-module" in features and "abi3-py39" in features


def test_version_is_consistent_everywhere() -> None:
    cargo = _toml("Cargo.toml")["package"]["version"]
    lock = _text("Cargo.lock")
    match = re.search(r'(?ms)^name = "rwebly"\nversion = "([^"]+)"', lock)
    assert match and match.group(1) == cargo == rwebly.__version__ == _core.__version__ == "1.0.0"
    benchmark = json.loads(_text("benchmarks/results/latest.json"))
    assert benchmark["rwebly_version"] == "1.0.0"


def test_native_extension_exports_are_documented() -> None:
    for name in ("discover_browsers", "find_browser", "read_devtools_active_port", "normalize_browser_channel", "engine_version"):
        assert hasattr(_core, name), name
    stub = _text("python/rwebly/_core.pyi")
    compile(stub, "_core.pyi", "exec")
    for name in ("discover_browsers", "find_browser", "read_devtools_active_port", "normalize_browser_channel", "engine_version"):
        assert f"def {name}(" in stub
    assert (PY / "py.typed").is_file()
    assert (PY / "_core.pyi").is_file()


def test_license_is_mit() -> None:
    text = _text("LICENSE")
    assert "MIT License" in text
    assert "MintSource" in text
    assert "Permission is hereby granted" in text


# ---------------------------------------------------------------------------
# README and docs
# ---------------------------------------------------------------------------


def test_readme_contents() -> None:
    readme = _text("README.md")
    assert len(readme) > 8_000
    for heading in (
        "## Why RWebly?",
        "## No script injection — what that means",
        "## Installation",
        "## Quick start",
        "## Architecture",
        "## Frequently asked questions (FAQ)",
        "## Developed by MintSource",
        "## License",
    ):
        assert heading in readme, heading
    for token in ("navigator.webdriver", "Page.addScriptToEvaluateOnNewDocument", "benchmarks/results/latest.md",
                  "utm_source=github", "mintsource.dev", "github.com/coffeecms/rwebly", "ropenpyxl", "MIT"):
        assert token in readme, token
    assert ("TO" "DO") not in readme and ("FIX" "ME") not in readme
    assert ("OWNER" + "/REPO") not in readme
    assert "[![CI]" not in readme  # badge syntax should be raw HTML img tags like the top block
    assert "assets/social-preview.png" in readme and "assets/logo.svg" in readme and "assets/architecture.svg" in readme
    # README quoted benchmark numbers must match the committed results.
    bench = json.loads(_text("benchmarks/results/latest.json"))
    workflow = bench["scenarios"]["workflow"]
    comparison = workflow["comparison"]
    assert f"{comparison['driver_layer_rss_reduction_pct']:.1f}% less" in readme
    assert f"{comparison['total_tree_rss_reduction_pct']:.1f}% less" in readme
    assert readme.count("69.5%") >= 1


def test_readme_code_blocks_are_balanced() -> None:
    fences = [line for line in _text("README.md").splitlines() if line.strip().startswith("```")]
    assert len(fences) % 2 == 0
    assert len(fences) >= 20


def test_changelog_publication_and_community_docs() -> None:
    changelog = _text("CHANGELOG.md")
    assert "## [1.0.0]" in changelog
    assert "MintSource" in changelog and "mintsource.dev" in changelog
    for token in ("69.5%", "10–11%", "navigator.webdriver", "Benchmarks"):
        assert token in changelog, token
    assert "Trusted Publishing" in _text("PUBLISHING.md")
    assert "v*" in _text("PUBLISHING.md")
    contributing = _text("CONTRIBUTING.md")
    assert "No script injection" in contributing and "Code of Conduct" in contributing and "cargo clippy" in contributing
    security = _text("SECURITY.md")
    assert "security/advisories/new" in security
    assert "not a stealth" in security.lower() or "is **not** a stealth" in security
    conduct = _text("CODE_OF_CONDUCT.md")
    assert "Contributor Covenant" in conduct and "2.1" in conduct


def test_mkdocs_and_seo_files() -> None:
    mkdocs = _text("mkdocs.yml")
    for token in (
        "site_name: RWebly",
        "site_url: https://coffeecms.github.io/rwebly/",
        "site_author: MintSource",
        "https://github.com/coffeecms/rwebly",
        "mintsource.dev",
        "repo_url: https://github.com/coffeecms/rwebly",
        "strict: true",
    ):
        assert token in mkdocs, token
    for page in ("index.md", "migration.md", "architecture.md", "api.md", "performance.md", "development.md", "vi/README.md"):
        assert page in mkdocs, page
        assert (ROOT / "docs" / page).is_file(), page
    overrides = _text("overrides/main.html")
    for token in (
        "application/ld+json",
        '"@type": "SoftwareApplication"',
        '"@type": "WebSite"',
        '"@type": "FAQPage"',
        "mintsource.dev",
        "coffeecms/rwebly",
        "utm_source=docs",
        "social-preview.png",
    ):
        assert token in overrides, token
    robots = _text("docs/robots.txt")
    assert "Sitemap: https://coffeecms.github.io/rwebly/sitemap.xml" in robots
    assert "Allow: /" in robots


def test_docs_pages_have_frontmatter_and_metadata() -> None:
    for relative in ("docs/index.md", "docs/migration.md", "docs/architecture.md", "docs/api.md", "docs/performance.md", "docs/development.md", "docs/vi/README.md"):
        text = _text(relative)
        assert text.startswith("---\n"), relative
        front = text.split("---", 2)[1]
        for key in ("title:", "description:", "keywords:"):
            assert key in front, f"{relative} missing {key}"
        assert len(text) > 2_000, relative
    dev = _text("docs/development.md")
    assert "MintSource" in dev and "utm_source=docs" in dev
    vi = _text("docs/vi/README.md")
    assert "MintSource" in vi and "navigator.webdriver" in vi and "Playwright" in vi
    performance = _text("docs/performance.md")
    assert "69.3%" in performance and "69.5%" in performance and "10.1%" in performance
    assert "double-count" in performance
    api = _text("docs/api.md")
    for name in ("launch(", "connect(", "BrowserContext", "ElementHandle", "Locator", "Dialog", "CDPConnection", "set_cookie", "screenshot(", "pdf(", "expect_navigation"):
        assert name in api, name
    migration = _text("docs/migration.md")
    assert "Playwright" in migration and "Selenium" in migration and "Not implemented in 1.0" in migration


# ---------------------------------------------------------------------------
# Assets, examples, workflows, release gate
# ---------------------------------------------------------------------------


def test_assets_exist_and_are_valid() -> None:
    import io

    with Image.open(io.BytesIO((ROOT / "assets" / "logo.png").read_bytes())) as logo:
        assert logo.size == (512, 512) and logo.mode == "RGBA"
    with Image.open(io.BytesIO((ROOT / "assets" / "favicon.png").read_bytes())) as favicon:
        assert favicon.size == (64, 64)
    with Image.open(io.BytesIO((ROOT / "assets" / "social-preview.png").read_bytes())) as social:
        assert social.size == (1280, 640) and social.format == "PNG"
    for svg in ("assets/logo.svg", "assets/architecture.svg"):
        text = _text(svg)
        assert text.lstrip().startswith("<svg") and text.rstrip().endswith("</svg>")
        assert "<title" in text and "<desc" in text
    arch = _text("assets/architecture.svg")
    for token in ("RWebly architecture", "CDPConnection", "PyO3", "DevToolsActivePort", "no stealth", "addScriptToEvaluateOnNewDocument"):
        assert token.lower() in arch.lower(), token


@pytest.mark.parametrize("manifest_rel", ["assets/manifest.json", "tests/assets/manifest.json"])
def test_asset_manifests_match_files(manifest_rel: str) -> None:
    manifest = json.loads(_text(manifest_rel))
    assert manifest["project"] == "rwebly" and manifest["version"] == "1.0.0"
    files = manifest["files"]
    assert files
    for entry in files:
        path = ROOT / entry["path"]
        assert path.is_file(), entry["path"]
        data = path.read_bytes()
        assert entry["bytes"] == len(data), entry["path"]
        assert entry["sha256"] == hashlib.sha256(data).hexdigest(), entry["path"]
    # Every asset on disk (other than the manifest itself) is listed.
    if manifest_rel.startswith("assets"):
        on_disk = {f"assets/{p.name}" for p in (ROOT / "assets").iterdir() if p.is_file() and p.name != "manifest.json"}
    else:
        base = ROOT / "tests" / "assets"
        on_disk = {p.relative_to(ROOT).as_posix() for p in base.rglob("*") if p.is_file() and p.name != "manifest.json"}
    assert {entry["path"] for entry in files} == on_disk


def test_examples_and_scripts_compile() -> None:
    paths = sorted((ROOT / "examples").glob("*.py")) + sorted((ROOT / "scripts").glob("*.py")) + [ROOT / "benchmarks" / "benchmark.py"]
    assert len(paths) >= 9
    for path in paths:
        source = path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(path), feature_version=(3, 9))
        compile(source, str(path), "exec")
    example_files = {path.name for path in (ROOT / "examples").glob("*.py")}
    assert {"quickstart.py", "forms_and_input.py", "screenshot_pdf.py", "connect_existing.py"} <= example_files


def test_workflows_contract() -> None:
    ci = _text(".github/workflows/ci.yml")
    for token in (
        "cargo fmt --all -- --check",
        "cargo clippy --all-targets -- -D warnings",
        "cargo test --all-targets",
        "cargo doc --no-deps",
        "python -m pytest -q",
        "maturin build --release --sdist --out dist",
        "twine check dist/*",
        "playwright install chromium",
        "playwright install --with-deps chromium",
        "RWEBLY_NO_SANDBOX",
        "windows-latest",
        "ubuntu-latest",
        "macos-15-intel",
        "ubuntu-22.04",
    ):
        assert token in ci, token
    release = _text(".github/workflows/release.yml")
    for token in (
        'tags:\n      - "v*"',
        "PyO3/maturin-action@v1",
        "pypa/gh-action-pypi-publish@release/v1",
        "softprops/action-gh-release@v2",
        "id-token: write",
        "environment:",
        "name: pypi",
        "macos-15-intel",
        "universal2-apple-darwin",
        "scripts/check_release.py --allow-dirty",
        "playwright install --with-deps chromium",
    ):
        assert token in release, token
    docs = _text(".github/workflows/docs.yml")
    for token in ("mkdocs build --strict", "actions/upload-pages-artifact@v3", "actions/deploy-pages@v4", "pages: write", "id-token: write"):
        assert token in docs, token
    for workflow in ("ci.yml", "release.yml", "docs.yml"):
        import yaml

        parsed = yaml.safe_load(_text(f".github/workflows/{workflow}"))
        assert parsed["name"] and "jobs" in parsed
        assert isinstance(parsed.get("on") or parsed.get(True), (dict, list, str))


def test_benchmark_results_are_honest_and_complete() -> None:
    report = json.loads(_text("benchmarks/results/latest.json"))
    assert report["suite"] == "rwebly-vs-playwright"
    assert report["runs"] >= 1
    assert report["scenarios"].keys() >= {"startup", "workflow", "navigation", "dom_actions"}
    for scenario, data in report["scenarios"].items():
        for engine in ("rwebly", "playwright"):
            assert engine in data, f"{scenario}/{engine}"
            median = data[engine]["median"]
            assert median["memory"]["total_tree_rss_mb"] > 0
            assert median["memory"]["browser_tree_rss_mb"] > 0
            assert median["memory"]["process_count"] >= 1
        assert len(data["rwebly"]["samples"]) == report["runs"]
        assert len(data["playwright"]["samples"]) == report["runs"]
    startup = report["scenarios"]["startup"]["comparison"]
    assert startup["aux_driver_rss_saved_mb"] > 50  # Playwright's Node driver is counted
    assert report["scenarios"]["startup"]["rwebly"]["median"]["memory"]["aux_driver_rss_mb"] == 0
    assert 0 < startup["driver_layer_rss_reduction_pct"] < 100
    assert 0 < startup["total_tree_rss_reduction_pct"] < 50
    markdown = _text("benchmarks/results/latest.md")
    assert "Driver layer RSS reduction" in markdown and "Total tree RSS reduction" in markdown
    assert "double-count" in markdown and "Chromium itself" in markdown


def test_check_release_script_is_importable() -> None:
    script = _text("scripts/check_release.py")
    compile(script, "check_release.py", "exec")
    assert "Readiness" in script or "readiness" in script
    assert "rwebly" in script and "MintSource" in script
    assert "REQUIRED_FILES" in script
    assert '"macos-15-intel" in ci' in script and '"universal2-apple-darwin"' in script
