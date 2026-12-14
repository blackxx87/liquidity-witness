"""Loopback CLI access to a time-limited watch, optionally shared between commands."""
import json
import os
import tempfile
from http import HTTPStatus
from contextlib import contextmanager
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from pathlib import Path
from threading import Thread

from .demo import local_server, policy_version
from .engine import ROOT
from .sources import SourceError, TemporarySourceError, retry_delay


class Client:
    def __init__(self, port, session_path=None):
        self.port = port
        self.cookie = ""
        self.path = session_path

    def request(self, path, data=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=180)
        try:
            connection.request("GET" if data is None else "POST", path,
                               None if data is None else json.dumps(data),
                               {"Origin": f"http://127.0.0.1:{self.port}",
                                "Content-Type": "application/json", "Cookie": self.cookie})
            response = connection.getresponse()
            body = response.read()
            if response.status != 200:
                details = (json.loads(body)
                           if response.getheader("Content-Type", "").startswith("application/json")
                           else {})
                message = details.get("error") or response.reason
                delay = response.getheader("Retry-After")
                if path == "/api/pool" and delay is not None and (
                    response.status == HTTPStatus.TOO_MANY_REQUESTS
                    or (response.status == HTTPStatus.SERVICE_UNAVAILABLE
                        and details.get("capture_retryable") is True)
                ):
                    raise TemporarySourceError(message, retry_delay(delay))
                raise SourceError(message)
            return response, body
        finally:
            connection.close()

    def open(self, resume_only=False):
        if self.path and self.path.exists():
            self.cookie = self.path.read_text(encoding="ascii").strip()
        elif resume_only:
            raise SourceError("Start a shared watch with --workbench on this port before attaching a receipt.")
        response, _ = self.request("/")
        issued = response.getheader("Set-Cookie")
        if issued:
            if resume_only:
                raise SourceError("This watch session expired. Collect two new observations in a shared watch.")
            jar = SimpleCookie()
            jar.load(issued)
            self.cookie = jar[f"lw-local-{self.port}"].OutputString(attrs=[])
        version = response.getheader("Witness-Terms-Version")
        web = ROOT / "web"
        if version != policy_version((web / "terms.html").read_text(encoding="utf-8").encode(),
                                     (web / "privacy.html").read_text(encoding="utf-8").encode()):
            raise SourceError("Start the current version of the local workbench on this port.")
        self.post("/api/session/accept", {"version": version})
        if self.path and issued:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=self.path.parent, delete=False) as handle:
                try:
                    handle.write(self.cookie)
                    handle.close()
                    os.replace(handle.name, self.path)
                finally:
                    Path(handle.name).unlink(missing_ok=True)

    def post(self, path, data):
        return json.loads(self.request(path, data)[1])


@contextmanager
def watch_client(port=None, *, resume_only=False):
    if port is not None:
        if not 1 <= port <= 65535:
            raise ValueError("Choose a local workbench port between 1 and 65535.")
        path = Path.home() / ".liquidity-witness" / f"cli-session-{port}"
        client = Client(port, path)
        client.open(resume_only)
        yield client
        return
    with local_server(0) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            client = Client(server.server_port)
            client.open()
            yield client
        finally:
            server.shutdown()
            worker.join()


def end_shared_watch(port):
    if not 1 <= port <= 65535:
        raise ValueError("Choose a local workbench port between 1 and 65535.")
    path = Path.home() / ".liquidity-witness" / f"cli-session-{port}"
    if path.exists():
        client = Client(port, path)
        client.cookie = path.read_text(encoding="ascii").strip()
        client.post("/api/session/end", {})
        path.unlink(missing_ok=True)
    return {"ended": True}
