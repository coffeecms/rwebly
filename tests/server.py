"""Tiny local HTTP test server used by browser integration tests."""

from __future__ import annotations

import html
import json
import mimetypes
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

WEB_DIR = Path(__file__).resolve().parent / "assets" / "web"


class _Handler(BaseHTTPRequestHandler):
    server_version = "RWeblyTestServer/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send(self, status: int, body: bytes, content_type: str, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                # Browser navigations legitimately cancel in-flight requests.
                pass

    def _send_json(self, payload: Any, status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra_headers)

    def _send_html(self, html: str, status: int = 200, extra_headers: dict[str, str] | None = None) -> None:
        self._send(status, html.encode("utf-8"), "text/html; charset=utf-8", extra_headers)

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        headers = {key.lower(): value for key, value in self.headers.items()}

        if path == "/api/slow":
            try:
                milliseconds = min(int(query.get("ms", ["100"])[0]), 10_000)
            except ValueError:
                milliseconds = 100
            time.sleep(milliseconds / 1000.0)
            self._send_json({"ok": True, "ms": milliseconds})
            return
        if path == "/api/echo":
            self._send_json({"headers": headers, "path": path, "query": query, "method": self.command})
            return
        if path == "/api/cookies":
            self._send_json({"cookie": headers.get("cookie", "")})
            return
        if path == "/api/set-cookie":
            name = query.get("name", ["session"])[0]
            value = query.get("value", ["abc"])[0]
            self._send_json(
                {"set": True},
                extra_headers={"Set-Cookie": f"{name}={value}; Path=/; SameSite=Lax"},
            )
            return
        if path == "/redirect":
            self._send(302, b"", "text/plain", {"Location": "/page2.html"})
            return
        if path == "/redirect-chain":
            self._send(302, b"", "text/plain", {"Location": "/redirect"})
            return
        if path.startswith("/status/"):
            try:
                code = int(path.rsplit("/", 1)[1])
            except ValueError:
                code = 400
            self._send_html(f"<!doctype html><html><head><title>Status {code}</title></head><body><h1>Status {code}</h1></body></html>", status=code)
            return
        if path == "/slow-page":
            try:
                milliseconds = min(int(query.get("ms", ["500"])[0]), 10_000)
            except ValueError:
                milliseconds = 500
            time.sleep(milliseconds / 1000.0)
            self._send_html("<!doctype html><html><head><title>Slow Page</title></head><body><h1 id='slow'>Slow</h1></body></html>")
            return
        if path == "/submit":
            rendered = "".join(
                f"<div id='q-{urllib.parse.quote(key)}'>{html.escape(value)}</div>"
                for key, values in query.items()
                for value in values
            )
            title = "Submitted " + "&".join(f"{key}={values[0]}" for key, values in query.items())
            self._send_html(f"<!doctype html><html><head><title>{html.escape(title)}</title></head><body><h1 id='submitted'>Submitted</h1>{rendered}</body></html>")
            return

        if path == "/":
            file_path = WEB_DIR / "index.html"
        else:
            relative = path.lstrip("/")
            file_path = (WEB_DIR / relative).resolve()
            try:
                file_path.relative_to(WEB_DIR.resolve())
            except ValueError:
                self._send_html("<h1>Forbidden</h1>", status=403)
                return
        if file_path.is_file():
            content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
                content_type += "; charset=utf-8"
            self._send(200, file_path.read_bytes(), content_type)
            return
        self._send_html(
            f"<!doctype html><html><head><title>Not Found</title></head><body><h1>404</h1><p>{html.escape(path)}</p></body></html>",
            status=404,
        )


class _QuietThreadingHTTPServer(ThreadingHTTPServer):
    def handle_error(self, request: Any, client_address: Any) -> None:
        # Browsers routinely abort keep-alive sockets on navigation/close.
        import sys

        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class TestServer:
    def __init__(self) -> None:
        self._server = _QuietThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self.host, self.port = self._server.server_address[0], self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, name="rwebly-test-server", daemon=True)
        self._thread.start()

    def url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return self.base_url + path

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
