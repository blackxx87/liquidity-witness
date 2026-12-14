"""Ephemeral, per-browser watch storage and source budgets for the shared demo."""

import secrets
import threading
import time
from collections import deque
from contextlib import contextmanager

from .workspace import Workspace, visitor_workspace


class DemoError(Exception):
    def __init__(self, status, message, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class Visitors:
    def __init__(self, *, clock=time.monotonic, capacity=64, idle=1800, lifetime=43200):
        self.clock = clock
        self.capacity = capacity
        self.idle = idle
        self.lifetime = lifetime
        self.lock = threading.Lock()
        self.sessions = {}
        self.source_requests = deque()
        self.closed = False

    def _expire(self, now):
        for key, space in list(self.sessions.items()):
            expired = now - space.created >= self.lifetime or (
                space.users == 0 and now - space.last_seen >= self.idle
            )
            if self.closed or expired:
                self._retire(key)

    def _retire(self, key):
        space = self.sessions.pop(key, None)
        if space is not None:
            space.retired = True
            if not space.users:
                space.close()

    def erase(self, key):
        with self.lock:
            self._retire(key)

    def consent(self, key):
        with self.lock:
            self._expire(self.clock())
            space = self.sessions.get(key)
            if space is None:
                raise DemoError(409, "Your session ended. Reopen the workbench.")
            return space.accepted

    def visit(self, key, *, accept_version=None):
        with self.lock:
            now = self.clock()
            self._expire(now)
            if self.closed:
                raise DemoError(503, "The demo is restarting. Reopen the page shortly.", 5)
            if key not in self.sessions:
                if len(self.sessions) >= self.capacity:
                    raise DemoError(503, "All demo workspaces are in use. Please try again later.", 60)
                key = secrets.token_urlsafe(32)
                self.sessions[key] = Workspace(now)
            space = self.sessions[key]
            space.last_seen = now
            if accept_version is not None:
                space.accepted = accept_version
            return key

    def _count_source(self, space, now):
        for queue, limit in ((space.source_requests, 20), (self.source_requests, 60)):
            while queue and now - queue[0] >= 60:
                queue.popleft()
            if len(queue) >= limit:
                wait = max(1, int(61 - (now - queue[0])))
                raise DemoError(429, f"Source request limit reached. Try again in {wait} seconds.", wait)
        space.source_requests.append(now)
        self.source_requests.append(now)

    def charge_retry(self):
        with self.lock:
            space = visitor_workspace.get()
            self._expire(self.clock())
            if space.retired:
                raise DemoError(409, "This session has ended.")
            self._count_source(space, self.clock())

    @contextmanager
    def use(self, key, *, source=False, background=False):
        with self.lock:
            now = self.clock()
            self._expire(now)
            space = self.sessions.get(key)
            if self.closed or space is None:
                raise DemoError(409, "Your demo session ended. Reload the page to start a new workspace.")
            if source:
                self._count_source(space, now)
            space.users += 1
            if not background:
                space.last_seen = now
        token = visitor_workspace.set(space)
        try:
            yield
        finally:
            visitor_workspace.reset(token)
            with self.lock:
                space.users -= 1
                if space.retired and not space.users:
                    space.close()
                if not background:
                    space.last_seen = self.clock()
                self._expire(self.clock())

    def workspaces_with_storage(self):
        with self.lock:
            self._expire(self.clock())
            return [key for key, space in self.sessions.items() if space.database is not None]

    def close(self):
        with self.lock:
            self.closed = True
            self._expire(self.clock())
