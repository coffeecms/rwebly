#!/usr/bin/env python3
"""Benchmark RWebly against Playwright's Python API.

Fairness rules
--------------
* Both engines drive the *same* Chromium executable (explicit ``executable_path``).
* Both run headless and use the same viewport (1280x720).
* RWebly runs with its default settings (stealth flag on, no scripts injected).
* Playwright runs with its default launch arguments.
* Each engine/scenario pair runs in a fresh Python subprocess, repeated 3 times;
  the report uses the median of each metric.
* Memory is measured with ``psutil``:
    - ``python_rss_mb``       — the Python process hosting the library
    - ``aux_driver_rss_mb``   — extra non-browser automation processes (e.g. Node driver)
    - ``browser_tree_rss_mb`` — all browser processes (browser, GPU, renderers, …)
    - ``total_tree_rss_mb``   — Python + driver + whole browser process tree
  RSS sums double-count shared pages, so treat them as an upper-bound footprint.

Usage::

    python benchmarks/benchmark.py                 # run everything, write results/
    python benchmarks/benchmark.py --runs 5
    python benchmarks/benchmark.py --scenario startup --runs 1   # quick check
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"
WEB_DIR = TESTS_DIR / "assets" / "web"
RESULTS_DIR = ROOT / "benchmarks" / "results"
SCENARIOS = ("startup", "workflow", "navigation", "dom_actions")
ENGINES = ("rwebly", "playwright")
VIEWPORT = {"width": 1280, "height": 720}
BROWSER_PREFIXES = ("chrome", "chromium", "msedge", "headless_shell", "chrome-headless-shell", "brave")


# ---------------------------------------------------------------------------
# Process-tree memory measurement (child process side)
# ---------------------------------------------------------------------------


def _process_tree(pid: int) -> list[Any]:
    import psutil

    try:
        parent = psutil.Process(pid)
    except psutil.Error:
        return []
    try:
        return [parent, *parent.children(recursive=True)]
    except psutil.Error:
        return [parent]


def _is_browser_process(proc: Any) -> bool:
    try:
        name = (proc.name() or "").lower()
    except Exception:
        return False
    stem = name.rsplit(".", 1)[0] if name.endswith(".exe") else name
    return stem.startswith(BROWSER_PREFIXES) or "headless_shell" in stem


def _rss_mb(proc: Any) -> float:
    try:
        return float(proc.memory_info().rss) / (1024 * 1024)
    except Exception:
        return 0.0


def measure_memory(pid: int | None = None) -> dict[str, float]:
    import os

    import psutil

    pid = pid or os.getpid()
    tree = _process_tree(pid)
    python_rss = 0.0
    browser_rss = 0.0
    aux_driver_rss = 0.0
    for proc in tree:
        rss = _rss_mb(proc)
        if proc.pid == pid:
            python_rss = rss
        elif _is_browser_process(proc):
            browser_rss += rss
        else:
            aux_driver_rss += rss
    # Node's Playwright driver spawns Chrome; Chrome helpers are matched by name
    # above, everything else below the Python host counts as auxiliary driver.
    return {
        "python_rss_mb": round(python_rss, 2),
        "aux_driver_rss_mb": round(aux_driver_rss, 2),
        "browser_tree_rss_mb": round(browser_rss, 2),
        "total_tree_rss_mb": round(python_rss + aux_driver_rss + browser_rss, 2),
        "process_count": len(tree),
    }


async def _settle(seconds: float = 0.6) -> None:
    await asyncio.sleep(seconds)


# ---------------------------------------------------------------------------
# Child process scenarios
# ---------------------------------------------------------------------------


def _make_server() -> Any:
    sys.path.insert(0, str(TESTS_DIR))
    from server import TestServer

    return TestServer()


async def _run_rwebly(scenario: str, repeat: int, exe: str, base_url: str) -> dict[str, Any]:
    import rwebly

    metrics: dict[str, Any] = {}
    t0 = time.perf_counter()
    browser = await rwebly.launch(exe, headless=True, viewport=(VIEWPORT["width"], VIEWPORT["height"]))
    page = await browser.new_page()
    metrics["startup_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    try:
        if scenario == "startup":
            await _settle()
            metrics["memory"] = measure_memory()
        elif scenario == "workflow":
            t1 = time.perf_counter()
            await page.goto(base_url + "/index.html")
            await page.fill("#name", "RWebly benchmark")
            await page.click("#change")
            heading = await page.text_content("#title")
            title = await page.title()
            png = await page.screenshot()
            metrics["workflow_ms"] = round((time.perf_counter() - t1) * 1000, 2)
            metrics["screenshot_bytes"] = len(png)
            assert heading == "Changed by click" and title == "RWebly Test Home"
            await _settle()
            metrics["memory"] = measure_memory()
        elif scenario == "navigation":
            await page.goto(base_url + "/index.html")
            await _settle()
            durations = []
            for index in range(repeat):
                target = "/page2.html" if index % 2 == 0 else "/index.html"
                start = time.perf_counter()
                await page.goto(base_url + target)
                durations.append((time.perf_counter() - start) * 1000)
            metrics["navigation_ms_median"] = round(statistics.median(durations), 2)
            metrics["navigation_ms_mean"] = round(statistics.mean(durations), 2)
            metrics["iterations"] = repeat
            metrics["memory"] = measure_memory()
        elif scenario == "dom_actions":
            await page.goto(base_url + "/dom.html")
            await _settle()
            start = time.perf_counter()
            for index in range(repeat):
                text = await page.text_content("#heading")
                assert text == "DOM Heading"
                await page.fill("#text", f"value-{index}")
                if index % 25 == 0:
                    assert await page.input_value("#text") == f"value-{index}"
            elapsed = time.perf_counter() - start
            metrics["dom_actions_total_ms"] = round(elapsed * 1000, 2)
            metrics["dom_actions_iterations"] = repeat
            metrics["dom_actions_ops_per_sec"] = round((repeat * 3) / elapsed, 1)
            metrics["memory"] = measure_memory()
        else:
            raise ValueError(f"unknown scenario {scenario}")
    finally:
        await browser.close()
    return metrics


async def _run_playwright(scenario: str, repeat: int, exe: str, base_url: str) -> dict[str, Any]:
    from playwright.async_api import async_playwright

    metrics: dict[str, Any] = {}
    async with async_playwright() as pw:
        t0 = time.perf_counter()
        browser = await pw.chromium.launch(
            executable_path=exe,
            headless=True,
            args=[f"--window-size={VIEWPORT['width']},{VIEWPORT['height']}"],
        )
        context = await browser.new_context(viewport=VIEWPORT)
        page = await context.new_page()
        metrics["startup_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        try:
            if scenario == "startup":
                await _settle()
                metrics["memory"] = measure_memory()
            elif scenario == "workflow":
                t1 = time.perf_counter()
                await page.goto(base_url + "/index.html")
                await page.fill("#name", "RWebly benchmark")
                await page.click("#change")
                heading = await page.text_content("#title")
                title = await page.title()
                png = await page.screenshot()
                metrics["workflow_ms"] = round((time.perf_counter() - t1) * 1000, 2)
                metrics["screenshot_bytes"] = len(png)
                assert heading == "Changed by click" and title == "RWebly Test Home"
                await _settle()
                metrics["memory"] = measure_memory()
            elif scenario == "navigation":
                await page.goto(base_url + "/index.html")
                await _settle()
                durations = []
                for index in range(repeat):
                    target = "/page2.html" if index % 2 == 0 else "/index.html"
                    start = time.perf_counter()
                    await page.goto(base_url + target)
                    durations.append((time.perf_counter() - start) * 1000)
                metrics["navigation_ms_median"] = round(statistics.median(durations), 2)
                metrics["navigation_ms_mean"] = round(statistics.mean(durations), 2)
                metrics["iterations"] = repeat
                metrics["memory"] = measure_memory()
            elif scenario == "dom_actions":
                await page.goto(base_url + "/dom.html")
                await _settle()
                start = time.perf_counter()
                for index in range(repeat):
                    text = await page.text_content("#heading")
                    assert text == "DOM Heading"
                    await page.fill("#text", f"value-{index}")
                    if index % 25 == 0:
                        assert await page.input_value("#text") == f"value-{index}"
                elapsed = time.perf_counter() - start
                metrics["dom_actions_total_ms"] = round(elapsed * 1000, 2)
                metrics["dom_actions_iterations"] = repeat
                metrics["dom_actions_ops_per_sec"] = round((repeat * 3) / elapsed, 1)
                metrics["memory"] = measure_memory()
            else:
                raise ValueError(f"unknown scenario {scenario}")
        finally:
            await context.close()
            await browser.close()
    return metrics


def child_main(args: argparse.Namespace) -> int:
    server = _make_server()
    exe = _resolve_browser()
    try:
        if args.engine == "rwebly":
            metrics = asyncio.run(_run_rwebly(args.scenario, args.repeat, exe, server.base_url))
        else:
            metrics = asyncio.run(_run_playwright(args.scenario, args.repeat, exe, server.base_url))
    finally:
        server.close()
    payload = {"engine": args.engine, "scenario": args.scenario, "metrics": metrics}
    Path(args.out).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return 0


def _resolve_browser() -> str:
    sys.path.insert(0, str(ROOT / "python"))
    import rwebly

    for channel in ("chromium", "chrome", "msedge", "brave"):
        candidate = rwebly.find_browser(channel)
        if candidate is not None:
            return candidate.path
    raise SystemExit(
        "No Chrome/Chromium/Edge found. Install Chromium (e.g. `playwright install chromium`) first."
    )


# ---------------------------------------------------------------------------
# Orchestrator (parent process)
# ---------------------------------------------------------------------------


def _flatten(prefix: str, value: Any, out: dict[str, float]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            _flatten(f"{prefix}.{key}" if prefix else key, item, out)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        out[prefix] = float(value)


def _unflatten(data: dict[str, float]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in data.items():
        parts = key.split(".")
        cursor = result
        for part in parts[:-1]:
            cursor = cursor.setdefault(part, {})
        cursor[parts[-1]] = round(value, 2)
    return result


def _run_case(engine: str, scenario: str, repeat: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="rwebly-bench-") as tmp:
        out = Path(tmp) / "result.json"
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--child",
            "--engine",
            engine,
            "--scenario",
            scenario,
            "--repeat",
            str(repeat),
            "--out",
            str(out),
        ]
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        if proc.returncode != 0:
            raise RuntimeError(f"{engine}/{scenario} failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
        return json.loads(out.read_text(encoding="utf-8"))["metrics"]


def _median_metrics(samples: list[dict[str, Any]]) -> dict[str, Any]:
    flattened: list[dict[str, float]] = []
    for sample in samples:
        flat: dict[str, float] = {}
        _flatten("", sample, flat)
        flattened.append(flat)
    keys = sorted(set().union(*[set(item) for item in flattened]))
    return _unflatten({key: statistics.median([item.get(key, 0.0) for item in flattened]) for key in keys})


def _pct_reduction(baseline: float, candidate: float) -> float:
    if baseline == 0:
        return 0.0
    return round((baseline - candidate) / baseline * 100.0, 1)


def _browser_version(exe: str) -> str:
    try:
        sys.path.insert(0, str(ROOT / "python"))
        import rwebly

        async def probe() -> str:
            browser = await rwebly.launch(exe, headless=True)
            try:
                return browser.browser_version
            finally:
                await browser.close()

        return asyncio.run(probe())
    except Exception as exc:  # pragma: no cover
        return f"unknown ({exc})"


def _format_table(rows: list[tuple[str, str, str, str]]) -> str:
    lines = ["| Scenario | Metric | RWebly | Playwright |", "|---|---|---:|---:|"]
    lines += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows]
    return "\n".join(lines)


def _write_markdown(report: dict[str, Any], path: Path) -> None:
    scenarios = report["scenarios"]
    lines = [
        "# RWebly vs Playwright — measured benchmark results",
        "",
        f"Generated: {report['generated_at']}  ",
        f"Platform: {report['platform']['system']} {report['platform']['release']} ({report['platform']['machine']}), Python {report['platform']['python']}  ",
        f"Browser: {report['browser']['version']} (`{report['browser']['path']}`)  ",
        f"Runs per cell: {report['runs']} (median). Iterations: navigation={report['iterations']['navigation']}, DOM actions={report['iterations']['dom_actions']}.",
        "",
        "Both engines drove the same Chromium executable, headless, viewport 1280×720.",
        "RWebly used its defaults (stealth flag on, nothing injected into pages);",
        "Playwright used its default launch configuration.",
        "",
        "## Memory",
        "",
    ]
    rows = []
    for scenario in ("startup", "workflow"):
        if scenario not in scenarios:
            continue
        for metric, label in (
            ("python_rss_mb", "Python process RSS (MB)"),
            ("aux_driver_rss_mb", "Extra driver processes RSS (MB)"),
            ("browser_tree_rss_mb", "Browser process tree RSS (MB)"),
            ("total_tree_rss_mb", "Total process tree RSS (MB)"),
        ):
            rw = scenarios[scenario]["rwebly"]["median"]["memory"][metric]
            pw = scenarios[scenario]["playwright"]["median"]["memory"][metric]
            rows.append((scenario, label, f"{rw:.1f}", f"{pw:.1f}"))
        comparison = scenarios[scenario]["comparison"]
        rw_total = scenarios[scenario]["rwebly"]["median"]["memory"]["total_tree_rss_mb"]
        pw_total = scenarios[scenario]["playwright"]["median"]["memory"]["total_tree_rss_mb"]
        rows.append((scenario, "Total tree RSS reduction", f"{_pct_reduction(pw_total, rw_total):+.1f}%", "baseline"))
        rows.append(
            (
                scenario,
                "Driver layer RSS (Python + auxiliary driver) (MB)",
                f"{comparison['driver_layer_rss_rwebly_mb']:.1f}",
                f"{comparison['driver_layer_rss_playwright_mb']:.1f}",
            )
        )
        rows.append(
            (scenario, "Driver layer RSS reduction", f"{comparison['driver_layer_rss_reduction_pct']:+.1f}%", "baseline")
        )
    lines.append(_format_table(rows))
    lines += ["", "## Latency and throughput", ""]
    rows = []
    for scenario in ("startup", "workflow", "navigation", "dom_actions"):
        if scenario not in scenarios:
            continue
        rw = scenarios[scenario]["rwebly"]["median"]
        pw = scenarios[scenario]["playwright"]["median"]
        if "startup_ms" in rw:
            rows.append((scenario, "Startup: launch + new page (ms)", f"{rw['startup_ms']:.1f}", f"{pw['startup_ms']:.1f}"))
        if "workflow_ms" in rw:
            rows.append((scenario, "Navigation + fill + click + read + screenshot (ms)", f"{rw['workflow_ms']:.1f}", f"{pw['workflow_ms']:.1f}"))
        if "navigation_ms_median" in rw:
            rows.append(("navigation", "Median goto() latency (ms)", f"{rw['navigation_ms_median']:.1f}", f"{pw['navigation_ms_median']:.1f}"))
            rows.append(("navigation", "Mean goto() latency (ms)", f"{rw['navigation_ms_mean']:.1f}", f"{pw['navigation_ms_mean']:.1f}"))
        if "dom_actions_ops_per_sec" in rw:
            rows.append(("dom_actions", "text_content + fill + input_value ops/sec", f"{rw['dom_actions_ops_per_sec']:.0f}", f"{pw['dom_actions_ops_per_sec']:.0f}"))
            rows.append(("dom_actions", "Total time for 3×N ops (ms)", f"{rw['dom_actions_total_ms']:.1f}", f"{pw['dom_actions_total_ms']:.1f}"))
    lines.append(_format_table(rows))
    lines += [
        "",
        "## How to read this",
        "",
        "* RSS sums across processes double-count shared memory-mapped pages; they are an",
        "  upper bound on physical memory, not a precise working-set measurement.",
        "* Browser process trees are dominated by Chromium itself (browser, GPU, renderer).",
        "  Any saving on the Python/driver side shows up as a smaller relative share of the",
        "  total tree. The benchmark reports raw numbers so the README can quote them honestly.",
        "* Latency numbers include the local loopback HTTP server in `tests/server.py` and",
        "  process scheduling noise; use them as orders of magnitude, not guarantees.",
        "* RWebly's default launch adds `--disable-blink-features=AutomationControlled`",
        "  so `navigator.webdriver` is `false` without scripts; Playwright's default leaves",
        "  `navigator.webdriver` as `true` (unless launched with `ignore_default_args`).",
        "",
        "Reproduce with:",
        "",
        "```bash",
        "python benchmarks/benchmark.py --runs 3",
        "```",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def parent_main(args: argparse.Namespace) -> int:
    exe = _resolve_browser()
    scenario_list = [args.scenario] if args.scenario else list(SCENARIOS)
    raw: dict[str, dict[str, list[dict[str, Any]]]] = {scenario: {engine: [] for engine in ENGINES} for scenario in scenario_list}
    for scenario in scenario_list:
        for engine in ENGINES:
            for index in range(args.runs):
                print(f"[{scenario}] {engine} run {index + 1}/{args.runs} ...", flush=True)
                raw[scenario][engine].append(_run_case(engine, scenario, args.repeat_for(scenario)))
    report: dict[str, Any] = {
        "suite": "rwebly-vs-playwright",
        "rwebly_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "browser": {"name": "chromium", "path": exe, "version": _browser_version(exe)},
        "runs": args.runs,
        "iterations": {"navigation": args.navigation, "dom_actions": args.dom_actions},
        "scenarios": {},
        "notes": [
            "Same Chromium executable and headless viewport (1280x720) for both engines.",
            "Memory is RSS summed over the Python process, auxiliary driver processes and the browser process tree.",
            "RSS sums double-count shared pages; treat them as an upper-bound footprint.",
            "RWebly used default settings (stealth=True). Playwright used default launch configuration.",
        ],
    }
    for scenario in scenario_list:
        entry: dict[str, Any] = {}
        for engine in ENGINES:
            entry[engine] = {"median": _median_metrics(raw[scenario][engine]), "samples": raw[scenario][engine]}
        if scenario in ("startup", "workflow"):
            rw = entry["rwebly"]["median"]["memory"]["total_tree_rss_mb"]
            pw = entry["playwright"]["median"]["memory"]["total_tree_rss_mb"]
            rw_mem = entry["rwebly"]["median"]["memory"]
            pw_mem = entry["playwright"]["median"]["memory"]
            rw_driver = rw_mem["python_rss_mb"] + rw_mem["aux_driver_rss_mb"]
            pw_driver = pw_mem["python_rss_mb"] + pw_mem["aux_driver_rss_mb"]
            entry["comparison"] = {
                "total_tree_rss_reduction_pct": _pct_reduction(pw, rw),
                "driver_layer_rss_rwebly_mb": round(rw_driver, 2),
                "driver_layer_rss_playwright_mb": round(pw_driver, 2),
                "driver_layer_rss_reduction_pct": _pct_reduction(pw_driver, rw_driver),
                "python_rss_reduction_pct": _pct_reduction(
                    entry["playwright"]["median"]["memory"]["python_rss_mb"],
                    entry["rwebly"]["median"]["memory"]["python_rss_mb"],
                ),
                "aux_driver_rss_saved_mb": round(
                    entry["playwright"]["median"]["memory"]["aux_driver_rss_mb"]
                    - entry["rwebly"]["median"]["memory"]["aux_driver_rss_mb"],
                    2,
                ),
            }
        report["scenarios"][scenario] = entry

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.scenario:
        suffix = f".{args.scenario}"
        (RESULTS_DIR / f"latest{suffix}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        _write_markdown(report, RESULTS_DIR / f"latest{suffix}.md")
        print(f"Wrote partial results to benchmarks/results/latest{suffix}.{{json,md}}")
    else:
        (RESULTS_DIR / "latest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        _write_markdown(report, RESULTS_DIR / "latest.md")
        print("Wrote benchmarks/results/latest.json and latest.md")
    for scenario, data in report["scenarios"].items():
        rw = data["rwebly"]["median"]
        pw = data["playwright"]["median"]
        mem_rw = rw.get("memory", {}).get("total_tree_rss_mb")
        mem_pw = pw.get("memory", {}).get("total_tree_rss_mb")
        print(
            f"  {scenario}: rwebly total_rss={mem_rw} MB, playwright total_rss={mem_pw} MB, "
            f"startup {rw.get('startup_ms')} vs {pw.get('startup_ms')} ms"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Benchmark RWebly against Playwright")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--engine", choices=ENGINES, default="rwebly")
    parser.add_argument("--scenario", choices=SCENARIOS, default=None)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--navigation", type=int, default=15, help="goto() iterations per navigation sample")
    parser.add_argument("--dom-actions", type=int, default=100, help="fill cycles per DOM-action sample")
    parser.add_argument("--repeat", type=int, default=100, help=argparse.SUPPRESS)
    parser.add_argument("--out", default=None, help=argparse.SUPPRESS)
    return parser


def _repeat_for(parser_args: argparse.Namespace, scenario: str) -> int:
    if scenario == "navigation":
        return parser_args.navigation
    if scenario == "dom_actions":
        return parser_args.dom_actions
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.repeat = getattr(args, "repeat", 0)
    if args.child:
        return child_main(args)
    args.repeat_for = lambda scenario: _repeat_for(args, scenario)
    return parent_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
