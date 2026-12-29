---
title: Performance & benchmarks — RWebly vs Playwright memory and latency
description: Measured RWebly vs Playwright results on the same Chromium binary — driver-layer RSS is ~69% lower, total process tree ~10–11% lower, with honest methodology, caveats and reproduction steps.
keywords: rwebly benchmark, playwright memory comparison, Python browser automation performance, CDP automation RAM usage, headless Chrome memory Python
---

# Performance & benchmarks

RWebly has one headline promise: **do the same browser automation with far less automation
overhead**. This page reports exactly what we measured, how, and where the numbers stop.

## Setup

* Date: 2026-12-29 (UTC)
* Machine: Windows 10 (AMD64), Python 3.11.2
* Browser: Chrome/158.0.8127.18 (Playwright's Chromium cache build), headless
* Engines: RWebly 1.0.0 (defaults, `stealth=True`) vs Playwright 1.57 (default launch)
* Viewport: 1280×720 for both, same `executable_path` passed explicitly to both
* Each engine/scenario combination runs in a **fresh subprocess**, 3 runs per cell, **median**
  reported
* Memory via `psutil`: RSS summed over the Python host, non-browser automation processes (the
  Playwright Node driver) and the whole browser process tree
* Local loopback HTTP server with static pages in `tests/assets/web/`

Raw JSON and the full generated tables are committed at
[`benchmarks/results/latest.json`](https://github.com/coffeecms/rwebly/blob/main/benchmarks/results/latest.json)
and [`benchmarks/results/latest.md`](https://github.com/coffeecms/rwebly/blob/main/benchmarks/results/latest.md).

## Results

### Memory

| Scenario | Metric | RWebly | Playwright | Difference |
|---|---|---:|---:|---:|
| Startup | Python process RSS | 35.5 MB | 42.1 MB | −15.5% |
| Startup | Extra driver processes RSS | 0.0 MB | 73.7 MB | −73.7 MB |
| Startup | Driver layer (Python + driver, no browser) | **35.5 MB** | 115.7 MB | **−69.3%** |
| Startup | Browser process tree RSS | 443.8 MB | 417.2 MB | +6.4% |
| Startup | Total process tree RSS | **479.2 MB** | 532.9 MB | **−10.1%** |
| Workflow | Python process RSS | 36.0 MB | 42.1 MB | −14.7% |
| Workflow | Extra driver processes RSS | 0.0 MB | 75.6 MB | −75.6 MB |
| Workflow | Driver layer (Python + driver, no browser) | **36.0 MB** | 117.7 MB | **−69.5%** |
| Workflow | Browser process tree RSS | 470.9 MB | 453.6 MB | +3.8% |
| Workflow | Total process tree RSS | **507.1 MB** | 571.3 MB | **−11.2%** |

### Latency and throughput

| Scenario | Metric | RWebly | Playwright |
|---|---|---:|---:|
| Startup | launch + new page (ms) | 446.3 | 410.8 |
| Startup (dom_actions run) | launch + new page (ms) | 379.2 | 447.7 |
| Workflow | goto + fill + click + read + title + screenshot (ms) | **161.2** | 248.0 |
| Navigation | median `goto()` (15 local navigations, ms) | 14.3 | 12.5 |
| Navigation | mean `goto()` (ms) | 15.2 | 13.1 |
| DOM actions | `text_content` + `fill` + `input_value` ops/sec | **445** | 350 |

Startup time is roughly on par with Playwright (RWebly ranges 379–446 ms; Playwright 411–468 ms
across scenarios). Per-navigation `goto()` was about 1.8 ms slower in this run because RWebly waits on
CDP lifecycle events instead of Playwright's optimized navigation tracker. End-to-end workflow and
DOM-action throughput were faster.

## Honest interpretation

1. **The “>60% less RAM” claim is true for the automation/driver layer, not the whole process
   tree.** Removing Playwright's Node.js driver (~74–76 MB) plus a smaller Python footprint cuts
   driver-layer RSS from ~117 MB to ~36 MB (−69%). Chromium itself is ~420–480 MB in both tools, so
   total process-tree RSS is 10–11% lower.
2. **RSS sums double-count shared pages** (renderer, GPU and browser processes map the same
   binaries). Treat these numbers as an upper-bound footprint, useful for relative comparison.
3. **Browser RSS varies by more than the driver difference** — note the startup row where RWebly's
   browser tree was 26 MB larger than Playwright's even though its total tree was smaller. That is
   run-to-run browser variance. The driver-layer saving is structural; the total-tree percentage
   fluctuates with it.
4. **Latency numbers include a local HTTP server and OS scheduling noise.** `goto()` goes over
   loopback; real sites are dominated by network latency. Do not treat microsecond claims as
   universal.

## What RWebly does differently

* **No Node.js driver process** — commands and events flow through one Python `websockets`
  connection.
* **Single browser WebSocket** with flattened sessions (`Target.attachToTarget(flatten=True)`)
  instead of a separate pipe per page in a second runtime.
* **Event-driven waits** for loads and history navigation; no polling loops for load states.
* **DOM queries** use the browser's DOM domain directly instead of round-tripping evaluation code.

## Reproduce

```bash
python -m pip install playwright psutil Pillow
python -m playwright install chromium      # if you do not already have a browser
python benchmarks/benchmark.py --runs 3
# Quick single-scenario check:
python benchmarks/benchmark.py --scenario startup --runs 1
```

The script writes `benchmarks/results/latest.json` and `latest.md`. Compare them with your own CI
hardware before quoting figures externally; browser version, OS scheduler and page content all move
the numbers.

## Practical tips to keep memory low

* Use one `Browser` and one `BrowserContext` per tenant; close pages when done (`await page.close()`).
* Launch a browser per worker process rather than dozens of tabs in one browser if pages grow heavy;
  Chromium's per-renderer cost is usually bigger than RWebly's own overhead.
* Prefer `frame`-free static pages or block heavy resources at the network layer for large scraping
  jobs.
* Persistent `user_data_dir` adds disk cache over time; temporary profiles are cleaned on close.
