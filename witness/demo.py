"""One WSGI application for a local rehearsal and a hosted, isolated demo."""

import atexit
import hashlib
import html
import json
import mimetypes
import os
import sqlite3
import threading
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from math import ceil
from urllib.parse import urlsplit

from . import server
from .engine import ROOT, read_dataset, run_lab
from .live import SampleUnavailable, resume_due
from .sources import SourceError, address
from .visitors import DemoError, Visitors
from .withdrawal import _quotes

LIVE_PATHS = frozenset(("/api/pool-scan", "/api/observation-scan", "/api/withdrawal",
                        "/api/transaction", "/api/pool", "/api/attach"))
JSON_MIME = "application/json; charset=utf-8"


def policy_version(terms, privacy):
    return hashlib.sha256(terms + b"\0" + privacy).hexdigest()


def encode(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False).encode()


def configured_origin(environ):
    return (environ.get("WITNESS_DEMO_ORIGIN", "").strip()
            or environ.get("RENDER_EXTERNAL_URL", "").strip())


class Demo:
    def __init__(self, origin, *, visitors=None, hosting_notice=None):
        parts = urlsplit(origin)
        local = parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")
        if (not parts.hostname or parts.username is not None or parts.password is not None
                or origin != f"{parts.scheme}://{parts.netloc}"
                or (parts.scheme != "https" and not local)):
            raise ValueError("Choose one HTTPS origin or a loopback HTTP origin")
        self.origin = origin
        self.host = parts.netloc
        self.secure = parts.scheme == "https"
        self.cookie = "__Host-lw-visitor" if self.secure else "lw-local-" + str(parts.port or 80)
        self.visitors = visitors if visitors is not None else Visitors()
        web = ROOT / "web"
        terms = (web / "terms.html").read_text(encoding="utf-8")
        privacy = (web / "privacy.html").read_text(encoding="utf-8")
        if hosting_notice:
            begin = privacy.index('<p id="hosting">')
            end = privacy.index("</p>", begin) + 4
            privacy = privacy[:begin] + "<p>" + html.escape(hosting_notice) + "</p>" + privacy[end:]
        self.policies = {"/terms.html": terms.encode(), "/privacy.html": privacy.encode()}
        self.version = policy_version(terms.encode(), privacy.encode())
        self.entry = (web / "entry.html").read_bytes().replace(b"__POLICY_VERSION__", self.version.encode())
        self.cases, self.reports = read_dataset()
        self.startup = encode(run_lab(self.cases, self.reports, {}))
        self.slots = threading.BoundedSemaphore(4)
        self.stop = threading.Event()
        self.maintenance = threading.Thread(target=self._maintain, daemon=True)
        self.maintenance.start()

    def _maintain(self):
        while not self.stop.wait(5):
            _quotes.expire()
            for key in self.visitors.workspaces_with_storage():
                if self.stop.is_set() or not self.slots.acquire(blocking=False):
                    break
                try:
                    with self.visitors.use(key, background=True):
                        resume_due(before_retry=self.visitors.charge_retry)
                except (DemoError, OSError, sqlite3.Error, ValueError):
                    continue
                finally:
                    self.slots.release()

    def close(self):
        self.stop.set()
        self.visitors.close()
        self.maintenance.join(timeout=1)

    def _key(self, env):
        jar = SimpleCookie()
        try:
            jar.load(env.get("HTTP_COOKIE", ""))
        except CookieError:
            return None
        item = jar.get(self.cookie)
        return item.value if item else None

    def _visit(self, key, headers, *, accept_version=None):
        visitor = self.visitors.visit(key, accept_version=accept_version)
        if visitor != key:
            cookie = f"{self.cookie}={visitor}; Path=/; HttpOnly; SameSite=Lax"
            headers.append(("Set-Cookie", cookie + ("; Secure" if self.secure else "")))
        return visitor

    def _get(self, path, key, headers):
        if path in self.policies:
            return "text/html; charset=utf-8", self.policies[path]
        if path == "/api/start":
            return JSON_MIME, self.startup
        if path in server.ASSETS:
            file = ROOT / "web" / server.ASSETS[path]
            body = file.read_bytes()
            mime = mimetypes.guess_type(file)[0] or "application/octet-stream"
            if path == "/":
                visitor = self._visit(key, headers)
                headers.append(("Witness-Terms-Version", self.version))
                if self.visitors.consent(visitor) != self.version:
                    return "text/html; charset=utf-8", self.entry
                body = body.replace(b' data-demo hidden', b' data-demo')
            return mime, body
        if path.startswith("/evidence/"):
            try:
                signature = address(path[len("/evidence/"):], 64)
            except ValueError:
                raise DemoError(404, "Unknown receipt") from None
            record = ROOT / "evidence" / "transactions" / (signature + ".json")
            if record.is_file():
                return JSON_MIME, record.read_bytes()
        raise DemoError(404, "Page not found")

    def _post(self, env, path, key, headers):
        if env.get("HTTP_ORIGIN") != self.origin:
            raise DemoError(403, "Open the demo in its own tab to run a check.")
        length = int(env.get("CONTENT_LENGTH") or 0)
        if not 1 <= length <= 65536:
            raise DemoError(413, "Choose a JSON file under 64 KB.")
        if env.get("CONTENT_TYPE", "").split(";")[0].strip() != "application/json":
            raise DemoError(415, "Send a JSON request.")
        data = json.loads(env["wsgi.input"].read(length))
        if not isinstance(data, dict):
            raise DemoError(400, "Expected a JSON object.")
        if path == "/api/session/end":
            self.visitors.erase(key)
            expired = f"{self.cookie}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"
            headers.append(("Set-Cookie", expired + ("; Secure" if self.secure else "")))
            return JSON_MIME, encode({"ended": True})
        if path == "/api/session/accept":
            if data.get("version") != self.version:
                raise DemoError(409, "Reopen the current terms before accepting.")
            self._visit(key, headers, accept_version=self.version)
            return JSON_MIME, encode({"accepted": self.version})
        if self.visitors.consent(key) != self.version:
            raise DemoError(428, "Read and accept the current terms to open the workbench.")
        live = path in LIVE_PATHS
        if live and not self.slots.acquire(blocking=False):
            raise DemoError(429, "Other investigations are running. Try again shortly.", 5)
        try:
            with self.visitors.use(key, source=live):
                return JSON_MIME, encode(server.dispatch(path, data, self.cases, self.reports))
        finally:
            if live:
                self.slots.release()

    def __call__(self, env, start_response):
        headers = [("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                   ("Content-Security-Policy", server.CONTENT_POLICY), ("X-Content-Type-Options", "nosniff"),
                   ("Permissions-Policy", "camera=(), geolocation=(), microphone=()")]
        if self.secure:
            headers.append(("Strict-Transport-Security", "max-age=31536000"))
        status = HTTPStatus.OK
        mime = JSON_MIME
        try:
            if env.get("HTTP_HOST") != self.host:
                raise DemoError(403, "Unrecognized demo origin.")
            path, method, key = env["PATH_INFO"], env["REQUEST_METHOD"], self._key(env)
            if method == "GET":
                mime, body = self._get(path, key, headers)
            elif method == "POST":
                mime, body = self._post(env, path, key, headers)
            else:
                headers.append(("Allow", "GET, POST"))
                raise DemoError(405, "Method not supported.")
        except DemoError as exc:
            status = HTTPStatus(exc.status)
            body = encode({"error": str(exc)})
            if exc.retry_after is not None:
                headers.append(("Retry-After", str(exc.retry_after)))
            if status == HTTPStatus.SERVICE_UNAVAILABLE and env.get("PATH_INFO") == "/":
                mime, body = "text/plain; charset=utf-8", str(exc).encode()
        except server.UnknownOperation:
            status, body = HTTPStatus.NOT_FOUND, encode({"error": "Unknown operation"})
        except SampleUnavailable as exc:
            status = HTTPStatus.SERVICE_UNAVAILABLE
            headers.append(("Retry-After", str(ceil(exc.retry_after))))
            body = encode({"error": str(exc), "capture_retryable": True})
        except SourceError as exc:
            status, body = HTTPStatus.UNPROCESSABLE_ENTITY, encode({"error": str(exc)})
        except (KeyError, ValueError, TypeError, IndexError, ArithmeticError):
            status, body = HTTPStatus.BAD_REQUEST, encode({"error": "Check the address, dates and input values."})
        except (OSError, sqlite3.Error):
            status, body = HTTPStatus.SERVICE_UNAVAILABLE, encode({"error": "This workspace is temporarily unavailable."})
        headers.extend([("Content-Type", mime), ("Content-Length", str(len(body)))])
        start_response(f"{status.value} {status.phrase}", headers)
        return [body]


def create_app():
    origin = configured_origin(os.environ)
    if not origin.startswith("https://"):
        raise ValueError("Set WITNESS_DEMO_ORIGIN to the browser-facing HTTPS origin")
    notice = os.environ.get("WITNESS_HOST_PRIVACY", "").strip()
    route = ("pro" if os.environ.get("COINGECKO_PRO_API_KEY") else
             "demo" if os.environ.get("COINGECKO_DEMO_API_KEY") else "public")
    if not notice or os.environ.get("WITNESS_DISPLAY_AUTHORIZATION") != route:
        raise ValueError(f"Configure the hosting privacy disclosure and verify display rights for the active {route} API route before serving external users")
    app = Demo(origin, hosting_notice=notice)
    atexit.register(app.close)
    return app


def local_server(port):
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

    class LocalServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True
        multithread = True

        def server_close(self):
            app = self.get_app()
            if app:
                app.close()
            super().server_close()

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    httpd = make_server("127.0.0.1", port, None, LocalServer, QuietHandler)
    try:
        httpd.set_app(Demo(f"http://127.0.0.1:{httpd.server_port}"))
    except BaseException:
        httpd.server_close()
        raise
    return httpd


def run_local(port, open_browser):
    import webbrowser
    with local_server(port) as httpd:
        url = f"http://127.0.0.1:{httpd.server_port}/"
        print("Liquidity Witness · " + url, flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
