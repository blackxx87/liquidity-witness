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

    def cookie(self, accept=True):
        status, headers, _ = self.call()
        self.assertEqual(status, 200)
        self.assertIn("; Secure", headers["Set-Cookie"])
        self.assertIn("; HttpOnly", headers["Set-Cookie"])
        key = headers["Set-Cookie"].partition(";")[0]
        if accept:
            self.assertEqual(self.call("/api/session/accept", key=key, origin=self.app.origin,
                                       data={"version": self.app.version})[0], 200)
        return key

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

    def test_security_headers_match_transport_and_disable_unused_capabilities(self):
        status, headers, _ = self.call("/terms.html")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Strict-Transport-Security"], "max-age=31536000")
        self.assertEqual(headers["Permissions-Policy"], "camera=(), geolocation=(), microphone=()")

        local_visitors = Visitors(clock=lambda: self.now, capacity=2, idle=30)
        local_app = Demo("http://127.0.0.1:8099", visitors=local_visitors)
        try:
            replies = []
            local_app({"HTTP_HOST": "127.0.0.1:8099", "PATH_INFO": "/terms.html",
                       "REQUEST_METHOD": "GET", "HTTP_COOKIE": ""},
                      lambda response, headers: replies.append((response, dict(headers))))
            self.assertNotIn("Strict-Transport-Security", replies[0][1])
        finally:
            local_app.close()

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
        with patch("sqlite3.connect", side_effect=AssertionError("unexpected database opened")):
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


    def test_policies_without_cookie_and_versioned_consent(self):
        for path in ["/terms.html", "/privacy.html"]:
            status, headers, body = self.call(path)
            self.assertEqual(status, 200)
            self.assertNotIn("Set-Cookie", headers)
            self.assertIn(b"Luca Primavera", body)
            self.assertIn(b"ecosystem@vertrix.it", body)
        key = self.cookie(False)
        def post(path, data):
            return self.call(path, key=key, origin=self.app.origin, data=data)
        with patch("witness.server.dispatch", side_effect=AssertionError("premature dispatch")):
            self.assertEqual(post("/api/pool", {})[0], 428)
            self.assertEqual(post("/api/session/accept", {"version":"old"})[0], 409)
            self.assertEqual(post("/api/import", {})[0], 428)
        self.assertEqual(post("/api/session/accept", {"version":self.app.version})[0], 200)
        self.assertEqual(post("/api/lab", {})[0], 200)
        status, headers, _ = post("/api/session/end", {})
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertEqual(post("/api/lab", {})[0], 409)

    def test_acceptance_replaces_expired_entry_cookie_only_for_current_terms(self):
        expired = self.cookie(False)
        self.now = 31
        route = "/api/session/accept"
        acceptance = {"version": self.app.version}
        self.assertEqual(self.call(route, key=expired, data=acceptance)[0], 403)
        status, headers, _ = self.call(route, key=expired, origin=self.app.origin,
                                       data={"version": "old"})
        self.assertEqual(status, 409)
        self.assertNotIn("Set-Cookie", headers)

        status, headers, _ = self.call(route, key=expired, origin=self.app.origin,
                                       data=acceptance)
        self.assertEqual(status, 200)
        new_cookie = headers["Set-Cookie"].partition(";")[0]
        self.assertNotEqual(new_cookie, expired)
        self.assertIn("; Secure", headers["Set-Cookie"])
        self.assertIn(b"data-demo>", self.call(key=new_cookie)[2])
        self.assertEqual(self.call("/api/lab", key=expired, origin=self.app.origin, data={})[0], 409)
        _, headers, _ = self.call(route, key=new_cookie, origin=self.app.origin, data=acceptance)
        self.assertNotIn("Set-Cookie", headers)

    def test_entry_explains_two_agreement_bound_paths(self):
        status, _, body = self.call()
        self.assertEqual(status, 200)
        self.assertIn(b"makes no live provider calls", body)
        self.assertIn(b"Live checks send public pool or transaction IDs", body)
        self.assertIn("I agree to the terms · Replay the real alert".encode(), body)
        self.assertIn("I agree to the terms · Open live tools".encode(), body)
        self.assertIn(b"Five published pool investigations", body)
        self.assertIn(b"Seven reserve-watch replay cases", body)
        self.assertIn(b"All 12 Rule Lab scenarios", body)
        terms = self.call("/terms.html")[2]
        self.assertIn(b"Replay the real alert", terms)
        self.assertIn(b"Open live tools", terms)

    def test_erasure_or_absolute_expiry_during_request_is_final(self):
        for erase in (True, False):
            cookie = self.cookie()
            key = cookie.split("=")[1]
            with self.registry.use(key):
                with live.connect() as conn:
                    self.assertEqual(conn.execute("PRAGMA database_list").fetchone()[2], "")
                    self.assertEqual(conn.execute("PRAGMA temp_store").fetchone()[0], 2)
                if erase:
                    self.registry.erase(key)
                else:
                    self.now += self.registry.lifetime
                with self.assertRaises(DemoError):
                    with self.registry.use(key):
                        self.fail("retired session reused")
                fresh = self.registry.visit(key)
                self.assertNotEqual(fresh, key)
                with self.registry.use(fresh), live.connect() as new:
                    self.assertNotEqual(new, conn)
                self.registry.erase(fresh)
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")
