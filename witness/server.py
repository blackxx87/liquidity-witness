"""Loopback-only HTTP UI. All market requests originate in the local Python process."""

import json
import mimetypes
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .engine import ROOT, field_replay, read_dataset, run_lab
from .sources import address, stamp
from .live import (
    compare_own,
    flow_bounds,
    history,
    import_watch,
    inspect_live,
    observe,
    resume_due,
    saved_episodes,
)
from .sources import SourceError
from .withdrawal import verify_withdrawal
from .pool_scan import scan_pool
from .observation_scan import scan_observations

ASSETS = {
    "/": "index.html",
    "/style.css": "style.css",
    "/app.js": "app.js",
    "/pool-scan.js": "pool-scan.js",
    "/brand/vertrix-logo.svg": "brand/vertrix-logo.svg",
    "/brand/vertrix-logo-flat.svg": "brand/vertrix-logo-flat.svg",
    "/brand/vertrix-symbol.svg": "brand/vertrix-symbol.svg",
    "/brand/manrope.woff2": "brand/manrope.woff2",
}


class WatchServer(ThreadingHTTPServer):
    def serve_forever(self, poll_interval=0.5):
        stop = threading.Event()

        def resume():
            while not stop.wait(5):
                try:
                    resume_due()
                except (OSError, sqlite3.Error, ValueError):
                    continue

        worker = threading.Thread(target=resume, name="watch-resume", daemon=True)
        worker.start()
        try:
            super().serve_forever(poll_interval)
        finally:
            stop.set()
            worker.join(timeout=1)


def serve(port):
    cases, reports = read_dataset()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, mime):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def payload(self, status, obj):
            self.reply(
                status,
                json.dumps(obj, ensure_ascii=False, allow_nan=False).encode(),
                "application/json; charset=utf-8",
            )

        def allowed(self):
            host = self.headers.get("Host", "")
            return (
                host
                in {
                    f"127.0.0.1:{self.server.server_port}",
                    f"localhost:{self.server.server_port}",
                }
                and self.headers.get("Origin", "http://" + host) == "http://" + host
            )

        def do_GET(self):
            if not self.allowed():
                return self.payload(403, {"error": "Loopback requests only"})
            path = urlsplit(self.path).path
            if path in ASSETS:
                asset = ROOT / "web" / ASSETS[path]
                return self.reply(
                    200,
                    asset.read_bytes(),
                    (mimetypes.guess_type(asset)[0] or "application/octet-stream")
                    + (
                        "; charset=utf-8"
                        if asset.suffix in (".html", ".js", ".css")
                        else ""
                    ),
                )
            if path == "/api/start":
                return self.payload(200, run_lab(cases, reports, {}))
            if path.startswith("/evidence/"):
                key = path.rsplit("/", 1)[-1]
                try:
                    address(key, 64)
                except ValueError:
                    return self.payload(404, {"error": "Unknown capture"})
                capture = ROOT / "evidence" / "transactions" / (key + ".json")
                if path == "/evidence/" + key and capture.is_file():
                    return self.reply(200, capture.read_bytes(), "application/json")
            return self.payload(404, {"error": "Not found"})

        def do_POST(self):
            if not self.allowed():
                return self.payload(403, {"error": "Loopback requests only"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if (
                    not 1 <= n <= 65536
                    or self.headers.get_content_type() != "application/json"
                ):
                    return self.payload(
                        400, {"error": "A small JSON request is required"}
                    )
                data = json.loads(self.rfile.read(n))
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object")
                if self.path == "/api/lab":
                    result = run_lab(cases, reports, data)
                elif self.path == "/api/pool-scan":
                    result = scan_pool(data)
                elif self.path == "/api/withdrawal":
                    result = verify_withdrawal(data.get("config", {}))
                elif self.path == "/api/field":
                    result = field_replay(
                        data.get("config", data), data.get("case", "strk")
                    )
                elif self.path == "/api/observation-scan":
                    result = scan_observations(data["rows"], data.get("config", {}))
                elif self.path == "/api/import":
                    result = import_watch(data["rows"], data.get("config", {}))
                elif self.path == "/api/flow":
                    result = flow_bounds(
                        data["origin"],
                        data["other"],
                        data["deposit"],
                        data.get("route", "mixed"),
                    )
                elif self.path == "/api/transaction":
                    result = inspect_live(data["signature"], data.get("config", {}))
                elif self.path == "/api/pool":
                    result = observe(data["pool"], data.get("config", {}))
                    if result.get("investigation"):
                        span = (
                            stamp(result["previous"]["t"]),
                            stamp(result["observation"]["t"]),
                        )
                        result["episodes"] = saved_episodes(data["pool"], focus=span)
                elif self.path == "/api/episodes":
                    result = saved_episodes(data["pool"])
                elif self.path == "/api/history":
                    result = history(data["pool"])
                elif self.path == "/api/attach":
                    result = compare_own(
                        data["pool"], data["signature"], data.get("config", {})
                    )
                else:
                    return self.payload(404, {"error": "Unknown operation"})
                self.payload(200, result)
            except SourceError as exc:
                self.payload(422, {"error": str(exc)})
            except (
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                ArithmeticError,
            ) as exc:
                self.payload(400, {"error": str(exc) or "Invalid input"})
            except (OSError, sqlite3.Error):
                self.payload(503, {"error": "Local storage is unavailable"})

    return WatchServer(("127.0.0.1", port), Handler)
