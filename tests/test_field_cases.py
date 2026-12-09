import unittest
from unittest.mock import patch

from witness import field_cases, pool_scan, withdrawal
from witness.sources import SourceError


class FieldTriage(unittest.TestCase):
    def setUp(self):
        cache = patch.object(withdrawal, "_quotes", withdrawal.HistoricalQuotes())
        cache.start()
        self.addCleanup(cache.stop)
        quote = patch.object(withdrawal, "benchmark_at", return_value={"usd": "100"})
        quote.start()
        self.addCleanup(quote.stop)

    def test_only_event_evidence_can_identify_the_published_withdrawal(self):
        for name in ("egglon", "lilpepe", "usaoil", "leverage10"):
            with self.subTest(case=name):
                sig = field_cases.FIELD_CASES[name]["reference"]
                before = pool_scan.scan_pool({"case": name, "moment": "before"})
                self.assertNotIn("publication", before)
                self.assertNotEqual(
                    (before.get("selected") or {}).get("signature"), sig
                )
                event = pool_scan.scan_pool({"case": name, "moment": "event"})
                self.assertEqual(event["selected"]["signature"], sig)
                self.assertEqual(event["publication"]["reference"], sig)
                self.assertIn("Escalate", event["handoff"]["action"])

    def test_threshold_changes_handoff_while_evidence_is_preserved(self):
        low = pool_scan.scan_pool({"case": "usaoil", "material": 1000})
        high = pool_scan.scan_pool({"case": "usaoil", "material": 1000000})
        self.assertEqual(low["selected"], high["selected"])
        self.assertEqual(low["handoff"]["action"], "Escalate the verified withdrawal")
        self.assertEqual(
            high["handoff"]["action"], "Record the below-threshold withdrawal"
        )
        self.assertIn("Check current exit liquidity", high["handoff"]["next"])
        self.assertEqual(low["handoff"]["remaining"], "0.000000025")

    def test_separate_withdrawal_amount_and_residual_debit(self):
        result = pool_scan.scan_pool({"case": "egglon"})
        self.assertEqual(result["state"], "partial_match")
        self.assertIn("0.002359994", result["handoff"]["next"])
        self.assertIn("91.4019285", result["handoff"]["next"])

    def test_separate_trade_receipt_from_its_minute(self):
        result = pool_scan.scan_pool({"case": "vanguard"})
        self.assertEqual(result["publication"]["net_change"], "0")
        self.assertEqual(result["publication"]["kind"], "trade")
        self.assertNotEqual(
            (result["selected"] or {}).get("signature"),
            result["publication"]["reference"],
        )

    def test_unavailable_price_and_wrong_cutoff(self):
        with patch.object(
            withdrawal, "benchmark_at", side_effect=SourceError("Price unavailable")
        ):
            result = pool_scan.scan_pool({"case": "usaoil"})
            self.assertEqual(
                result["handoff"]["action"], "Review the verified withdrawal"
            )
            self.assertIn("historical USD price", result["handoff"]["next"])
        with self.assertRaises(ValueError):
            pool_scan.scan_pool({"case": "egglon", "end": "2026-01-01T00:00:00Z"})

    def test_unsupported_pool_routes_to_reserve_watch(self):
        handoff = field_cases.operator_handoff(
            {"state": "unsupported", "selected": None}
        )
        self.assertEqual(handoff["action"], "Check aggregate reserves")

    def test_recorded_live_alert_replays_without_a_market_connection(self):
        with patch("witness.sources.read", side_effect=AssertionError("Network access")):
            result = field_cases.replay_observed_alert()
        self.assertEqual(result["status"], "withdrawal_in_window")
        self.assertEqual(len(result["proofs"]), 1)
        receipt = result["proofs"][0]
        self.assertLess(result["start"]["t"], receipt["time"])
        self.assertLessEqual(receipt["time"], result["end"]["t"])
        self.assertEqual(receipt["withdrawn"], "119.737499535")
        self.assertEqual(receipt["remaining"], "0.000000002")
        self.assertEqual(result["approximate_usd"], 13600)
