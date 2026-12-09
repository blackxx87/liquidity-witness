import json
import unittest
from unittest.mock import patch

from witness import engine, live, withdrawal
from witness.sources import SourceError, TemporarySourceError


class PublicEvidence(unittest.TestCase):
    def test_latest_eligible_price(self):
        epoch = 1800000000
        points = [[(epoch+1)*1000, 200], [epoch*1000, 82], [(epoch-100)*1000, 75]]
        with patch.object(withdrawal, "read", return_value={"prices": points}):
            result = withdrawal.benchmark_at(epoch)
        self.assertEqual(result["usd"], "82")
        self.assertEqual(result["age_seconds"], 0)

    def test_requires_a_timely_unambiguous_price(self):
        epoch = 1800000000
        for points in ([], [[(epoch-7201)*1000, 23]], [[epoch*1000+1, 3]],
                       [[epoch*1000, 0]], [[epoch*1000, 3], [epoch*1000, 5]]):
            with self.subTest(points=points), patch.object(withdrawal, "read", return_value={"prices": points}):
                with self.assertRaises(SourceError):
                    withdrawal.benchmark_at(epoch)

    def test_chain_and_dollar_decisions_are_independent(self):
        with patch.object(withdrawal, "transaction", side_effect=SourceError("offline")):
            with patch.object(withdrawal, "benchmark_at", side_effect=SourceError("offline")):
                r = withdrawal.verify_withdrawal({})
                self.assertEqual((r["decision"], r["value"], r["ending"]), ("USD threshold unresolved", None, "0.000001373"))
            with patch.object(withdrawal, "benchmark_at", return_value={"usd": "100", "t": "", "url": ""}):
                low = withdrawal.verify_withdrawal({"material": 32000})
                high = withdrawal.verify_withdrawal({"material": 33000})
        self.assertEqual((low["decision"], high["decision"]), ("Review the withdrawal", "Below the review threshold"))
        self.assertEqual(low["units"], high["units"])
        self.assertEqual(low["source"], "Packaged finalized Solana record")

    def test_shared_quote_uses_exact_provider_and_time_and_expires(self):
        now = [0]
        store = withdrawal.HistoricalQuotes(clock=lambda: now[0])
        calls = []
        def fetch(epoch):
            calls.append(epoch)
            return {"usd": str(epoch)}
        store.get("public", 101, fetch)["usd"] = "wrong"
        self.assertEqual(store.get("public", 101, fetch)["usd"], "101")
        store.get("pro", 101, fetch)
        store.get("public", 102, fetch)
        now[0] = 301
        store.get("public", 101, fetch)
        self.assertEqual(calls, [101, 101, 102, 101])

    def test_rate_limit_respects_retry_after_and_preserves_available_quote(self):
        now = [0]
        store = withdrawal.HistoricalQuotes(clock=lambda: now[0])
        def unavailable(_):
            raise TemporarySourceError("HTTP 429", 60)
        store.get("public", 100, lambda _: {"usd": "2"})
        with self.assertRaises(TemporarySourceError):
            store.get("public", 101, unavailable)
        now[0] = 30
        with self.assertRaises(TemporarySourceError):
            store.get("public", 102, lambda _: self.fail("request during backoff"))
        self.assertEqual(store.get("public", 100, unavailable)["usd"], "2")
        now[0] = 60
        self.assertEqual(store.get("public", 102, lambda _: {"usd": "3"})["usd"], "3")

    def test_market_data_origins_and_export(self):
        for key in ("rpow", "spx6900", "torplug", "pistacio", "qsol", "laura", "strk"):
            series = engine.field_replay({}, key)
            self.assertEqual(series["origin"], "Synthetic market inputs")
            self.assertTrue(all(r["sol"]["usd"] == "100" for r in series["readings"]))
        rows = json.loads((engine.ROOT/"evidence"/"field.json").read_text())
        self.assertEqual(live.import_watch(rows, {})["origin"], "Imported synthetic scenario")
        rows[0].pop("origin")
        imported = live.import_watch(rows, {})
        self.assertEqual(imported["origin"], "User-supplied observations")
        self.assertFalse(imported["price_url"])
