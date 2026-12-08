import io
import json
import sqlite3
import unittest
from unittest.mock import patch

from witness import live
from witness.demo import Demo
from witness.visitors import DemoError, Visitors


class SharedDemo(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.registry = Visitors(clock=lambda: self.now, capacity=2, idle=30)
        self.app = Demo("https://demo.example.org", visitors=self.registry)
        self.addCleanup(self.app.close)

    def call(self, path="/", *, key="", data=None, host="demo.example.org", origin=None):
        body = json.dumps(data).encode() if data is not None else b""
        env = {"HTTP_HOST": host, "HTTP_COOKIE": key, "PATH_INFO": path,
               "REQUEST_METHOD": "POST" if data is not None else "GET",
               "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": "application/json",
               "wsgi.input": io.BytesIO(body)}
        if origin:
            env["HTTP_ORIGIN"] = origin
        replies = []
        response, = self.app(env, lambda status, headers: replies.append((int(status[:3]), dict(headers))))
        return replies[0][0], replies[0][1], response

    def cookie(self):
        status, headers, _ = self.call()
        self.assertEqual(status, 200)
        self.assertIn("; Secure", headers["Set-Cookie"])
        self.assertIn("; HttpOnly", headers["Set-Cookie"])
        return headers["Set-Cookie"].partition(";")[0]

    def test_distinct_visitors_and_revisit_same_workspace(self):
        a, b = self.cookie(), self.cookie()
        self.assertNotEqual(a, b)
        self.assertNotIn("Set-Cookie", self.call(key=a)[1])
        self.assertEqual(self.call()[0], 503)
        with self.registry.use(a.split("=")[1]), live.connect() as conn:
            conn.execute("INSERT INTO incidents VALUES(?,?,?)", ("pool","one","{}"))
        for cookie, expected in [(b,0),(a,1)]:
            with self.registry.use(cookie.split("=")[1]), live.connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM incidents").fetchone()[0], expected)
        self.assertIsNone(live.visitor_workspace.get())

    def test_origins_expiry_and_reopening(self):
        token = self.cookie()
        self.assertEqual(self.call(host="localhost")[0], 403)
        self.assertEqual(self.call("/api/lab", key=token, data={})[0], 403)
        self.assertEqual(self.call("/api/lab", key=token, data={}, origin=self.app.origin)[0], 200)
        self.now = 31
        self.assertEqual(self.call("/api/lab", key=token, data={}, origin=self.app.origin)[0], 409)
        self.assertNotEqual(token, self.call(key=token)[1]["Set-Cookie"].partition(";")[0])

    def test_limits_leave_offline_operations_available(self):
        key = self.registry.visit(None)
        for _ in range(20):
            with self.registry.use(key, source=True):
                continue
        with self.assertRaises(DemoError) as limit, self.registry.use(key, source=True):
            pass
        self.assertEqual(limit.exception.status, 429)
        with self.registry.use(key):
            self.assertIsNotNone(live.visitor_workspace.get())
        self.now = 25
        self.registry.visit(key)
        self.now = 50
        self.registry.visit(key)
        self.now = 61
        with self.registry.use(key, source=True):
            pass

    def test_background_does_not_touch_personal_store_or_extend_idle_session(self):
        key = self.registry.visit(None)
        with self.registry.use(key), live.connect() as db:
            db.execute("INSERT INTO investigation_jobs VALUES(?,?,?,?)", ("pool","time",0,0))
        with patch.object(live, "db_path", side_effect=AssertionError("personal store accessed")):
            self.now = 25
            with self.registry.use(key, background=True):
                live.resume_due(before_retry=self.registry.charge_retry)
            self.now = 30
            self.assertEqual(self.registry.workspaces_with_storage(), [])
            with self.assertRaises(sqlite3.ProgrammingError):
                db.execute("SELECT 1")

    def test_active_request_survives_expiry_and_its_transaction_rolls_back(self):
        key = self.registry.visit(None)
        with self.registry.use(key):
            with live.connect():
                pass
            with self.assertRaises(ValueError), live.connect() as db:
                db.execute("INSERT INTO incidents VALUES(?,?,?)", ("pool","one","{}"))
                raise ValueError("cancelled")
            self.now = 31
            self.assertIn(key, self.registry.workspaces_with_storage())
            with live.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM incidents").fetchone()[0], 0)

    def test_bad_payload_and_receipt_link(self):
        cookie = self.cookie()
        self.assertEqual(self.call("/api/import", key=cookie, origin=self.app.origin, data=[])[0], 400)
        self.assertEqual(self.call("/not-a-page")[0], 404)
        self.assertEqual(self.call("/evidence/no-such-receipt")[0], 404)
        self.assertIn(b'data-demo>', self.call(key=cookie)[2])
