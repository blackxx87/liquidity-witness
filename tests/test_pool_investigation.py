import copy
import unittest
from unittest.mock import patch

from witness import observation_scan, pool_scan, sources
from witness.engine import field_replay


def fixed_price(epoch):
    return {"usd": "100", "url": "", "t": sources.iso(epoch)}


class PoolInvestigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = {
            k: pool_scan.captured_inputs(k, p) for k, p in pool_scan.CASE_POOLS.items()
        }

    def run_case(self, key, **kwargs):
        account, history, fetch = self.inputs[key]
        return pool_scan.investigate_pool(
            account,
            history,
            fetch,
            pool_scan.CASE_POOLS[key],
            1000,
            price=fixed_price,
            **kwargs,
        )

    def test_pool_index_selects_withdrawal_and_unrelated_earlier_receipt(self):
        inside = self.run_case("spx6900")
        outside = self.run_case("laura")
        self.assertEqual(
            (inside["state"], inside["selected"]["debit"]), ("matched", "324.365296319")
        )
        self.assertEqual(
            (outside["state"], outside["selected"]["debit"]), ("earlier", "0.001099466")
        )
        self.assertLess(outside["earlier"]["slot"], outside["selected"]["slot"])
        self.assertNotEqual(
            outside["earlier"]["signature"], outside["selected"]["signature"]
        )

    def test_incomplete_data_cannot_be_quiet(self):
        account, history, _ = self.inputs["spx6900"]

        def missing(_):
            raise sources.TemporarySourceError("Limited")

        result = pool_scan.investigate_pool(
            account, history, missing, pool_scan.CASE_POOLS["spx6900"], 1000
        )
        self.assertEqual(result["state"], "incomplete")
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(result["coverage"]["checked"], 0)

    def test_unavailable_price_preserves_receipt(self):
        a, h, f = self.inputs["laura"]

        def missing(_):
            raise sources.SourceError("Unavailable")

        result = pool_scan.investigate_pool(
            a, h, f, pool_scan.CASE_POOLS["laura"], 1000, price=missing
        )
        self.assertEqual(result["state"], "earlier")
        self.assertIsNone(result["usd"])
        self.assertEqual(result["priority"], "Undetermined")

    def test_quiet_window_and_unsupported_account(self):
        account, history, fetch = self.inputs["laura"]
        # A complete one-row index has no entry in this requested interval.
        low = 1796651278
        window_end = low + 50
        r = pool_scan.investigate_pool(
            account,
            [history[0]],
            fetch,
            pool_scan.CASE_POOLS["laura"],
            1000,
            as_of=window_end,
        )
        self.assertEqual(r["state"], "quiet")
        self.assertTrue(r["coverage"]["complete"])
        self.assertEqual(
            pool_scan.investigate_pool(
                {}, [], fetch, pool_scan.CASE_POOLS["laura"], 1000
            )["state"],
            "unsupported",
        )

    def test_wrong_identity_or_missing_balance_is_unresolved(self):
        account, history, fetch = self.inputs["spx6900"]
        row = next(r for r in history if r["err"] is None)
        raw = fetch(row["signature"])
        bad = copy.deepcopy(raw)
        bad["slot"] += 1
        pool = pool_scan.CASE_POOLS["spx6900"]
        for corrupted in (bad, dict(raw, meta=dict(raw["meta"], preTokenBalances=[]))):
            r = pool_scan.investigate_pool(account, [row], lambda _: corrupted, pool, 0)
            self.assertEqual(r["state"], "incomplete")

    def test_recorded_case_cannot_claim_future_or_unavailable_period(self):
        result = pool_scan.scan_pool({"case": "laura", "end": "2026-12-07T14:20:00Z"})
        self.assertEqual(result["state"], "incomplete")
        with self.assertRaises(ValueError):
            pool_scan.scan_pool({"case": "own", "pool": "invalid"})


class ObservationScan(unittest.TestCase):
    def test_selects_slow_loss_without_given_minute_or_signature(self):
        row = field_replay({}, "spx6900")["readings"][0]
        rows = []
        for i in range(6):
            t = sources.iso(1796651000 + i * 65)
            rows.append(
                dict(row, usd=str(10000 - i * 500), t=t, sol={"t": t, "usd": "100"})
            )
        calls = []

        def search(a, b):
            calls.append((a["t"], b["t"]))
            return {"status": "unresolved"}

        r = observation_scan.scan_observations(rows, {}, search=search)
        self.assertEqual(r["eligible"], 1)
        self.assertEqual(r["windows"], 6)
        self.assertEqual(calls, [(rows[0]["t"], rows[5]["t"])])
        self.assertEqual(r["selected"]["drop"], 25)

    def test_same_receipt_has_distinct_timing_in_overlapping_windows(self):
        row = field_replay({}, "spx6900")["readings"][0]
        points = []
        for i, usd in enumerate([50000, 49000, 49500, 50000, 51000, 20000]):
            t = sources.iso(1796651000 + 65 * i)
            points.append(dict(row, t=t, usd=str(usd), sol={"t": t, "usd": "100"}))
        receipt = {"signature": "finalized", "pool": row["pool"],
                   "outcome": "withdrawal", "t": points[3]["t"]}
        result = observation_scan.scan_observations(
            points, {}, search=lambda a, b: {"receipts": [receipt]}
        )
        self.assertEqual(result["selected"]["start"], points[4]["t"])
        self.assertEqual(len(result["overlaps"]), 1)
        self.assertEqual(result["overlaps"][0]["start"], points[0]["t"])
        self.assertTrue(result["overlaps"][0]["inside"])

    def test_flat_and_zero_baselines_make_no_receipt_requests(self):
        rows = field_replay({}, "spx6900")["readings"]
        for value, measurable in (("50000", 1), ("0", 0)):
            sample = [dict(r, usd=value) for r in rows]
            out = observation_scan.scan_observations(sample, {}, search=self.fail)
            self.assertEqual(
                (out["eligible"], out["measurable"], out["investigation"]),
                (0, measurable, None),
            )

    def test_rejects_changed_mint_order_and_future_prices(self):
        rows = field_replay({}, "spx6900")["readings"]
        for bad in (
            [rows[1], rows[0]],
            [rows[0], dict(rows[1], mint=rows[1]["pool"])],
            [dict(rows[0], sol={"usd": "2", "t": rows[1]["t"]}), rows[1]],
        ):
            with self.assertRaises(ValueError):
                observation_scan.scan_observations(bad, {}, search=self.fail)
