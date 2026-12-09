import unittest
from collections import Counter
from decimal import Decimal
from unittest.mock import patch

from witness import pool_scan, sources, withdrawal
from witness.workspace import Workspace, visitor_workspace


class JudgeReview(unittest.TestCase):
    def test_uses_event_hour_and_preserves_session_observation(self):
        event = 1796651605
        hour = event // 3600 * 3600
        ws = Workspace(0)
        token = visitor_workspace.set(ws)
        self.addCleanup(visitor_workspace.reset, token)
        def chart(url, **kwargs):
            self.assertIn("interval=hourly", url)
            return {"prices": [[hour * 1000, 61], [(event - 1) * 1000, 90]]}
        with patch.object(withdrawal, "_quotes", withdrawal.HistoricalQuotes()), patch.object(withdrawal, "read", side_effect=chart):
            first = withdrawal.cached_benchmark_at(event)
        with patch.object(withdrawal, "benchmark_at", side_effect=AssertionError("re-read frozen observation")):
            self.assertEqual(withdrawal.cached_benchmark_at(event), first)
        self.assertEqual(first["usd"], "61")
        self.assertEqual(first["age_seconds"], event-hour)
        with patch.object(withdrawal, "read", return_value={"prices": [[(hour-3600)*1000, 60]]}):
            with self.assertRaises(sources.SourceError):
                withdrawal.benchmark_at(event)

    def test_pinned_window_resumes_after_backoff_without_reopening_receipts(self):
        pool = pool_scan.CASE_POOLS["laura"]
        account, history, fetch = pool_scan.captured_inputs("laura", pool)
        called = Counter()
        transient = []
        def read(signature):
            called[signature] += 1
            if not transient and len(called) == 2:
                transient.append(signature)
                raise sources.TemporarySourceError("Busy", 37)
            return fetch(signature)

        def rpc(method, params):
            return {"value": account} if method == "getAccountInfo" else history

        ws = Workspace(0)
        token = visitor_workspace.set(ws)
        self.addCleanup(visitor_workspace.reset, token)
        with patch.object(sources, "rpc", side_effect=rpc) as index, patch.object(sources, "transaction", side_effect=read), patch.object(withdrawal, "benchmark_at", return_value={"usd":"60"}), patch.object(withdrawal, "_quotes", withdrawal.HistoricalQuotes()):
            first = pool_scan.scan_pool({"pool":pool})
            self.assertEqual(first["coverage"]["checked"], 1)
            self.assertFalse(first["coverage"]["complete"])
            resume = {"resume":first["resume"]}
            self.assertGreaterEqual(first["retry_after"], 36)
            with self.assertRaises(pool_scan.DemoError) as blocked:
                pool_scan.scan_pool(resume)
            self.assertEqual(blocked.exception.status, 429)
            self.assertGreaterEqual(blocked.exception.retry_after, 36)
            other = visitor_workspace.set(Workspace(0))
            try:
                with self.assertRaises(pool_scan.DemoError) as detached:
                    pool_scan.scan_pool(resume)
                self.assertEqual(detached.exception.status, 410)
            finally:
                visitor_workspace.reset(other)
            state = ws.scans[first["resume"]]
            state.next_read = 0
            last = pool_scan.scan_pool(resume)
            self.assertEqual(last["coverage"]["start"], first["coverage"]["start"])
            self.assertEqual(last["coverage"]["end"], first["coverage"]["end"])
            self.assertTrue(last["coverage"]["complete"])
            self.assertEqual(last["state"], "earlier")
            self.assertEqual(last["coverage"]["checked"], 2)
            self.assertNotIn("resume", last)
            self.assertEqual(pool_scan.scan_pool(resume), last)
            self.assertEqual(index.call_count, 2)
            self.assertEqual([k for k,v in called.items() if v > 1], transient)

    def test_unusable_balance_remains_open(self):
        pool = pool_scan.CASE_POOLS["laura"]
        account, history, fetch = pool_scan.captured_inputs("laura", pool)
        row = next(r for r in history if r["err"] is None)
        tx = fetch(row["signature"])
        tx["meta"]["preTokenBalances"] = []
        progress = pool_scan.PinnedWindow(account, [row], pool, 1000, row["blockTime"])
        with patch.object(sources, "transaction", return_value=tx):
            result = progress.run()
        self.assertEqual(result["coverage"]["unverifiable"], 1)
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(result["state"], "incomplete")
        self.assertNotIn("resume", result)

    def test_fixed_hour_is_independent_of_response_granularity_on_two_days(self):
        event = 1796651605
        hour = event - event % 3600
        original = [hour*1000, 61.451212779318034]
        for retrieved, rows in [
            ("2026-12-08T13:54:00Z", [original, [(hour+3000)*1000, 60.978144]]),
            ("2026-12-09T13:54:00Z", [original])]:
            with patch.object(withdrawal, "utc", return_value=retrieved), patch.object(withdrawal, "read", return_value={"prices":rows}):
                quote = withdrawal.benchmark_at(event)
            self.assertGreaterEqual(Decimal("324.365296319") * Decimal(quote["usd"]), 19850)
            self.assertEqual(quote["age_seconds"], 3205)
            self.assertEqual(quote["retrieved_at"], retrieved)
        for rows in [[original, [hour*1000, 58]], [[(hour+60)*1000, 62]], [[hour*1000,0]]]:
            with patch.object(withdrawal, "read", return_value={"prices":rows}), self.assertRaises(sources.SourceError):
                withdrawal.benchmark_at(event)

    def test_cursor_extends_same_window_and_keeps_receipts(self):
        pool = pool_scan.CASE_POOLS["laura"]
        account, history, fetch = pool_scan.captured_inputs("laura", pool)
        rows = sorted((r for r in history if r["err"] is None),key=lambda r:(r["blockTime"],r["slot"]),reverse=True)
        first, older = rows[:2], rows[2:4]
        called = Counter()
        def read(signature):
            called[signature] += 1
            return fetch(signature)
        def rpc(method, params):
            self.assertEqual(method, "getSignaturesForAddress")
            self.assertEqual(params[1]["before"], first[-1]["signature"])
            return older
        with patch.object(pool_scan, "PAGE", 2), patch.object(sources,"transaction",side_effect=read), patch.object(sources,"rpc",side_effect=rpc), patch.object(withdrawal, "_quotes", withdrawal.HistoricalQuotes()), patch.object(withdrawal,"benchmark_at",return_value={"usd":"60"}):
            job = pool_scan.PinnedWindow(account, first, pool, 1000, None)
            a = job.run()
            self.assertFalse(a["coverage"]["index_covers_start"])
            self.assertIn("resume", a)
            b = job.run()
            self.assertTrue(b["coverage"]["complete"])
            self.assertEqual(a["coverage"]["end"], b["coverage"]["end"])
            self.assertEqual(a["selected"], b["selected"])
            self.assertTrue(all(n==1 for n in called.values()))

    def test_busy_price_retries_only_the_price(self):
        pool = pool_scan.CASE_POOLS["spx6900"]
        account, history, fetch = pool_scan.captured_inputs("spx6900",pool)
        row = next(r for r in history if r["signature"] == withdrawal.SIGNATURE)
        with patch.object(sources, "transaction",side_effect=fetch) as read:
            job = pool_scan.PinnedWindow(account, [row], pool, 19850, None)
            with patch.object(withdrawal,"_quotes",withdrawal.HistoricalQuotes()), patch.object(withdrawal,"benchmark_at",side_effect=sources.TemporarySourceError("Retry",47)):
                a = job.run()
            self.assertIn("resume",a)
            self.assertIsNone(a["usd"])
            self.assertGreaterEqual(a["retry_after"],46)
            job.next_read=0
            with patch.object(withdrawal,"_quotes",withdrawal.HistoricalQuotes()), patch.object(withdrawal,"benchmark_at",return_value={"usd":"61.45"}):
                b = job.run()
            self.assertEqual(b["priority"],"Review threshold reached")
            self.assertNotIn("resume",b)
            self.assertEqual(read.call_count,1)
