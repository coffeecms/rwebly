# Security Policy

RWebly launches browsers and speaks the Chrome DevTools Protocol directly. This page explains
what RWebly guarantees, what it deliberately does not do, and how to report a vulnerability.

## Supported versions

| Version | Supported |
|---|---|
| 1.0.x | Yes |
| < 1.0 | No |

## Reporting a vulnerability

Please report suspected vulnerabilities privately through GitHub's private vulnerability
reporting:

<https://github.com/coffeecms/rwebly/security/advisories/new>

Include affected version, reproduction steps or proof-of-concept, impact and any suggested fix.
We aim to acknowledge within 72 hours and to ship a coordinated fix and advisory. Do not open a
public issue for an unpatched vulnerability.

## Security design

### DevTools endpoint isolation

* The browser is launched with `--remote-debugging-port=0`, so the port is chosen by the OS and is
  ephemeral.
* The endpoint is verified to be a `ws://127.0.0.1:<port>/devtools/browser/…` URL. RWebly never
  connects to a non-loopback host during `launch()`.
* User-supplied `--remote-debugging-port`, `--remote-debugging-pipe`,
  `--remote-debugging-address`, `--user-data-dir`, `--remote-allow-origins` and
  `--enable-automation` flags are stripped before launch, so caller arguments cannot widen the
  debugging surface or re-enable automation markers.
* The browser profile is created in a private temporary directory (`rwebly-profile-*`) and removed
  on close unless the caller passes `user_data_dir`.

`--remote-allow-origins=*` is required by Chromium 111+ for a local WebSocket client that does not
send an `Origin` header (non-browser clients are allowed regardless); exposure remains limited to
the loopback interface on an ephemeral port.

### No injected scripts

RWebly does not register `Page.addScriptToEvaluateOnNewDocument` or
`Page.addScriptToEvaluateOnLoad`, does not patch `navigator`, `window`, Canvas or WebGL, and does
not create isolated worlds for stealth. Page creation and navigation do not call
`Runtime.evaluate`.

### Explicit JavaScript execution

* `page.evaluate()` and `element.evaluate()` execute JavaScript only when the application calls
  them.
* `goto()` rejects `javascript:` and `vbscript:` URLs with `NavigationError`.
* CSS selectors are passed to CDP's DOM domain; they are never concatenated into JavaScript.
* Element helpers are transient `Runtime.callFunctionOn` calls bound to the element object and
  released immediately; they define no globals.

### What RWebly is not

RWebly is **not** a stealth or anti-detection product. It avoids the default
`navigator.webdriver = true` by not passing `--enable-automation` and by disabling the
`AutomationControlled` Blink feature. It does not spoof fingerprints, user agents, WebGL, Canvas,
timezone or CDP itself. Do not treat RWebly as protection against bot-detection systems or as a
way to bypass access controls, authentication, rate limits or terms of service. You are
responsible for how you use the browser automation.

### Handling untrusted content

Automating untrusted websites exposes you to the same risks as browsing them. Pages can:
read cookies not marked `HttpOnly`, navigate, open dialogs, consume memory and CPU, and attempt
to exploit the browser. RWebly does not sandbox the browser. Use isolated `BrowserContext`s per
tenant, dedicated profiles, containerization or a separate machine for untrusted workloads, and
apply navigation and download policies at the browser/network layer.

## Dependency surface

* Python runtime dependency: `websockets>=12` (plus Python standard library).
* Native module `rwebly._core` is compiled from `src/lib.rs` with PyO3; it performs only path
  probing and parsing of `DevToolsActivePort` (two lines: port and WebSocket path). It does not
  open sockets or spawn processes.
* Browser binaries are supplied by the user; RWebly does not download or auto-update them.
