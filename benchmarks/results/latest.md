# RWebly vs Playwright — measured benchmark results

Generated: 2026-12-29T07:49:48Z  
Platform: Windows 10 (AMD64), Python 3.11.2  
Browser: Chrome/158.0.8127.18 (`C:\Users\tienlm\AppData\Local\ms-playwright\chromium-1254\chrome-win64\chrome.exe`)  
Runs per cell: 3 (median). Iterations: navigation=15, DOM actions=100.

Both engines drove the same Chromium executable, headless, viewport 1280×720.
RWebly used its defaults (stealth flag on, nothing injected into pages);
Playwright used its default launch configuration.

## Memory

| Scenario | Metric | RWebly | Playwright |
|---|---|---:|---:|
| startup | Python process RSS (MB) | 35.5 | 42.0 |
| startup | Extra driver processes RSS (MB) | 0.0 | 73.7 |
| startup | Browser process tree RSS (MB) | 443.8 | 417.2 |
| startup | Total process tree RSS (MB) | 479.2 | 532.9 |
| startup | Total tree RSS reduction | +10.1% | baseline |
| startup | Driver layer RSS (Python + auxiliary driver) (MB) | 35.5 | 115.7 |
| startup | Driver layer RSS reduction | +69.3% | baseline |
| workflow | Python process RSS (MB) | 36.0 | 42.1 |
| workflow | Extra driver processes RSS (MB) | 0.0 | 75.6 |
| workflow | Browser process tree RSS (MB) | 470.9 | 453.6 |
| workflow | Total process tree RSS (MB) | 507.1 | 571.3 |
| workflow | Total tree RSS reduction | +11.2% | baseline |
| workflow | Driver layer RSS (Python + auxiliary driver) (MB) | 36.0 | 117.7 |
| workflow | Driver layer RSS reduction | +69.5% | baseline |

## Latency and throughput

| Scenario | Metric | RWebly | Playwright |
|---|---|---:|---:|
| startup | Startup: launch + new page (ms) | 446.3 | 410.8 |
| workflow | Startup: launch + new page (ms) | 444.7 | 450.2 |
| workflow | Navigation + fill + click + read + screenshot (ms) | 161.2 | 247.9 |
| navigation | Startup: launch + new page (ms) | 402.8 | 468.4 |
| navigation | Median goto() latency (ms) | 14.2 | 12.5 |
| navigation | Mean goto() latency (ms) | 15.2 | 13.1 |
| dom_actions | Startup: launch + new page (ms) | 379.2 | 447.7 |
| dom_actions | text_content + fill + input_value ops/sec | 445 | 350 |
| dom_actions | Total time for 3×N ops (ms) | 673.6 | 858.2 |

## How to read this

* RSS sums across processes double-count shared memory-mapped pages; they are an
  upper bound on physical memory, not a precise working-set measurement.
* Browser process trees are dominated by Chromium itself (browser, GPU, renderer).
  Any saving on the Python/driver side shows up as a smaller relative share of the
  total tree. The benchmark reports raw numbers so the README can quote them honestly.
* Latency numbers include the local loopback HTTP server in `tests/server.py` and
  process scheduling noise; use them as orders of magnitude, not guarantees.
* RWebly's default launch adds `--disable-blink-features=AutomationControlled`
  so `navigator.webdriver` is `false` without scripts; Playwright's default leaves
  `navigator.webdriver` as `true` (unless launched with `ignore_default_args`).

Reproduce with:

```bash
python benchmarks/benchmark.py --runs 3
```
