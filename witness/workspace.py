"""Session-scoped, in-memory observation storage."""
import sqlite3
import threading
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar

visitor_workspace = ContextVar("visitor_workspace", default=None)


class Workspace:
    def __init__(self, now):
        self.created = self.last_seen = now
        self.users = 0
        self.accepted = None
        self.retired = False
        self.source_requests = deque()
        self.database = None
        self.decision_quotes = {}
        self.scans = {}
        self.lock = threading.Lock()

    @contextmanager
    def connection(self):
        with self.lock:
            if self.database is None:
                self.database = sqlite3.connect(":memory:", check_same_thread=False)
                self.database.execute("PRAGMA temp_store = MEMORY")
                self.database.execute("PRAGMA max_page_count = 1024")
            yield self.database

    def close(self):
        with self.lock:
            self.decision_quotes.clear()
            self.scans.clear()
            if self.database is not None:
                self.database.close()
                self.database = None
