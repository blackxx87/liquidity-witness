from contextvars import copy_context
from watch_fixture import watch_space
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import unittest
from unittest.mock import patch

from witness import engine, live, sources
from witness.search import investigate_window
from witness.chain import inspect, retained, TOKEN_PROGRAMS

CASES, REPORTS = engine.read_dataset()
BY_ID = {c["id"]: c for c in CASES}


def receipt(case):
    return REPORTS[BY_ID[case]["signature"]]


def transaction(case):
    return json.loads(
        (
            engine.ROOT
            / "evidence"
            / "transactions"
            / (BY_ID[case]["signature"] + ".json")
        ).read_text()
    )


class Protocol(unittest.TestCase):
    def test_nested_migration_and_missing_event_logs(self):
        t = transaction("full-route")
        self.assertFalse(
            any(s.startswith("Program data:") for s in t["meta"]["logMessages"])
        )
        r = inspect(t)
        self.assertTrue(r["new_pool"] and r["base"]["from_curve"])
        self.assertEqual(int(r["quote"]["initial"]), 84990360175)

    def test_later_buy_does_not_count_as_opening_deposit(self):
        q = receipt("full-route")["quote"]
        self.assertGreater(int(q["ending"]), int(q["initial"]))
        self.assertEqual(q["lower"], q["initial"])

    def test_protocol_outflow_after_success(self):
        r = receipt("opening-debit")
        self.assertEqual(r["quote"]["lower"], "67405853768")
        self.assertLess(int(r["quote"]["upper"]), int(r["quote"]["initial"]))

    def test_new_deposits_do_not_restore_provenance(self):
        q = receipt("mixed-vault")["quote"]
        self.assertLess(int(q["lower"]), int(q["ending"]))

    def test_retry_and_failed_transaction(self):
        self.assertEqual(receipt("idempotent")["outcome"], "already_migrated")
        self.assertEqual(receipt("failed")["outcome"], "failed")

    def test_name_in_logs_cannot_create_a_pool(self):
        t = transaction("full-route")
        t["meta"]["innerInstructions"] = []
        self.assertFalse(inspect(t)["new_pool"])

    def test_opaque_vault_movements(self):
        rows = [
            (1, {}),
            (
                2,
                {
                    "programId": next(iter(TOKEN_PROGRAMS)),
                    "parsed": {"type": "mintTo", "info": {"account": "V"}},
                },
            ),
        ]
        self.assertIsNone(retained(rows, 0, "V", "M", 100, 100))

    def test_fungible_bounds_with_later_inflows(self):
        def leg(a, b, n):
            return (
                2,
                {
                    "programId": next(iter(TOKEN_PROGRAMS)),
                    "parsed": {
                        "type": "transfer",
                        "info": {"source": a, "destination": b, "amount": str(n)},
                    },
                },
            )

        rows = [(1, {}), leg("external", "V", 40), leg("V", "user", 60)]
        self.assertEqual(retained(rows, 0, "V", "M", 100, 80), [40, 80])
        self.assertIsNone(retained(rows, 0, "V", "M", 100, 79))


class Policy(unittest.TestCase):
    def test_token_separation_and_scores(self):
        a = {c["mint"] for c in CASES if c["split"] == "discovery"}
        b = {c["mint"] for c in CASES if c["split"] == "holdout"}
        self.assertFalse(a & b)
        x = engine.run_lab(CASES, REPORTS, {})
        self.assertEqual((x["focus"], x["search"]["examined"]), ("late-receipt", 16))
        self.assertEqual(len(x["rows"]), 12)
        self.assertEqual(sum(r["case"]["split"] == "discovery" for r in x["rows"]), 5)
        self.assertEqual(sum(r["case"]["split"] == "holdout" for r in x["rows"]), 7)
        self.assertEqual(x["holdout"]["mention"]["false_clear"], 5)
        self.assertEqual(x["holdout"]["learned"]["correct"], 7)
        self.assertEqual(x["same_receipt"], 2)

    def test_holdout_does_not_train_or_select_counterexample(self):
        cfg = engine.settings({})
        expected = engine.learn(CASES, REPORTS, cfg)
        changed = copy.deepcopy(CASES)
        for c in changed:
            if c["split"] == "holdout":
                c["reference"] = {"eligible": True, "retained_min_pct": "100"}
        self.assertEqual(expected, engine.learn(changed, REPORTS, cfg))

    def test_threshold_changes_outcome(self):
        r = receipt("opening-debit")
        c = BY_ID["opening-debit"]
        self.assertEqual(
            engine.assess(c, r, engine.settings({"floor": 79}), "proof")["decision"],
            "accept",
        )
        self.assertEqual(
            engine.assess(c, r, engine.settings({"floor": 80}), "proof")["decision"],
            "open",
        )
        self.assertEqual(
            engine.assess(c, r, engine.settings({"material": 10000}), "proof")[
                "decision"
            ],
            "quiet",
        )

    def test_counterexample_discounted_by_correct_time_window(self):
        c = BY_ID["late-receipt"]
        r = receipt("late-receipt")
        cfg = engine.settings({})
        self.assertEqual(engine.evaluate(c, r, cfg, "identity")[0], "accept")
        self.assertEqual(engine.evaluate(c, r, cfg, "proof")[0], "open")
        self.assertEqual(
            engine.evaluate(
                c,
                r,
                engine.settings({"rule": "custom", "checks": ["window"]}),
                "custom",
            )[0],
            "open",
        )

    def test_future_receipt_never_replayed(self):
        c = BY_ID["late-receipt"]
        r = {**receipt("late-receipt"), "t": "2028-01-01T00:00:00Z"}
        for k in engine.RULES:
            self.assertEqual(engine.evaluate(c, r, engine.settings({}), k)[0], "open")

    def test_currency_repricing(self):
        a, b = copy.deepcopy(BY_ID["late-receipt"]["samples"])
        a["usd"] = "10000"
        b["usd"] = "5000"
        a["sol"]["usd"] = "100"
        b["sol"]["usd"] = "50"
        s = engine.market_signal(a, b, engine.settings({}))
        self.assertEqual((s["raw_pct"], s["pct"], s["active"]), (50, 0, False))

    def test_coin_gecko_benchmark_can_open_live_review(self):
        a, b = copy.deepcopy(BY_ID["late-receipt"]["samples"])
        a["usd"] = b["usd"] = "10000"
        a["sol"]["usd"] = "100"
        b["sol"]["usd"] = "120"
        s = engine.market_signal(a, b, engine.settings({}))
        self.assertEqual(s["raw_pct"], 0)
        self.assertEqual(s["pct"], 16.67)
        self.assertEqual(s["size"], 2000)
        self.assertTrue(s["active"])

    def test_market_thresholds_report_unrounded_comparisons(self):
        a, b = copy.deepcopy(BY_ID["late-receipt"]["samples"])
        a["sol"]["usd"] = b["sol"]["usd"] = "100"
        cfg = engine.settings({"drop": 5, "material": 500})
        for before, after, met in (
            ("10000", "9500.004", (False, False)),
            ("10000", "9500", (True, True)),
            ("10000", "9499.996", (True, True)),
            ("9000", "8500.004", (True, False)),
            ("11000", "10499.996", (False, True)),
        ):
            with self.subTest(before=before, after=after):
                a["usd"], b["usd"] = before, after
                result = engine.market_signal(a, b, cfg)
                thresholds = result["threshold_results"]
                self.assertEqual((thresholds["drop"]["met"], thresholds["material"]["met"]), met)
                self.assertEqual(result["active"], all(met))
                if before == "10000" and after == "9500.004":
                    self.assertEqual((result["pct"], result["size"]), (5, 500))
                    self.assertEqual(thresholds["drop"]["value"], "4.99996")
                    self.assertEqual(thresholds["material"]["value"], "499.996")

    def test_data_order_and_identity(self):
        a, b = copy.deepcopy(BY_ID["late-receipt"]["samples"])
        for x, y in [
            (b, a),
            (a, {**b, "mint": "different"}),
            (a, {**b, "sol": {**b["sol"], "t": "2040-01-01T00:00:00Z"}}),
        ]:
            with self.assertRaises(ValueError):
                engine.market_signal(x, y, engine.settings({}))

    def test_settings_validation(self):
        for data in (
            {"drop": 0},
            {"foo": 4},
            {"floor": True},
            {"rule": "other"},
            {"checks": ["bad"]},
            {"checks": ["origin", "origin"]},
        ):
            with self.assertRaises(ValueError):
                engine.settings(data)

    def test_all_whole_percentage_floors(self):
        for n in (1, 50, 75, 79, 80, 90, 99, 100):
            x = engine.run_lab(CASES, REPORTS, {"floor": n})
            self.assertEqual(x["holdout"]["proof"]["false_clear"], 0)

class Market(unittest.TestCase):
    def test_captured_and_imported_series(self):
        f = engine.field_replay({})
        self.assertEqual(len(f["readings"]), 7)
        self.assertGreater(f["alerts"], 0)
        self.assertEqual(live.import_watch(f["readings"], {})["alerts"], f["alerts"])
        self.assertEqual(engine.field_replay({"drop": 90})["alerts"], 0)

    def test_nonfinite_input(self):
        for value in ("NaN", "Infinity", -1):
            with self.assertRaises(ValueError):
                sources.money(value)

    def test_simultaneous_first_observations_share_one_baseline(self):
        original = BY_ID["late-receipt"]["samples"][0]
        with (
            watch_space(),
            patch.object(live, "sample", return_value=original),
        ):
            with ThreadPoolExecutor(4) as workers:
                futures = [workers.submit(copy_context().run, live.observe, original["pool"], {}) for _ in range(4)]
                results = [future.result() for future in futures]
            self.assertTrue(all(r["action"] == "baseline" for r in results))
            with live.connect() as conn:
                self.assertEqual(
                    conn.execute("SELECT count(*) FROM samples").fetchone()[0], 1
                )

    def test_first_write_rolls_back_schema_and_observation_together(self):
        with (
            watch_space(),
        ):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                with live.connect() as conn:
                    conn.execute(
                        "INSERT INTO samples VALUES (?,?,?)", ("pool", "time", "{}")
                    )
                    raise RuntimeError("interrupted")
            with live.visitor_workspace.get().connection() as conn:
                self.assertEqual(
                    conn.execute(
                        "SELECT count(*) FROM sqlite_master WHERE type='table'"
                    ).fetchone()[0],
                    0,
                )
            with live.connect() as conn:
                self.assertEqual(
                    conn.execute("SELECT count(*) FROM samples").fetchone()[0], 0
                )
                self.assertEqual(
                    conn.execute("SELECT count(*) FROM incidents").fetchone()[0], 0
                )

    def test_live_storage_reopens_and_duplicate_is_idempotent(self):
        a, b = copy.deepcopy(BY_ID["late-receipt"]["samples"])
        with (
            watch_space(),
            patch.object(live, "sample", side_effect=[a, a, b]),
            patch.object(live, "rpc", return_value=[]),
            patch.object(
                live, "related_pools", return_value=([], "https://example.invalid")
            ),
        ):
            self.assertEqual(live.observe(a["pool"], {})["action"], "baseline")
            self.assertEqual(live.observe(a["pool"], {})["action"], "baseline")
            self.assertEqual(live.observe(a["pool"], {})["action"], "review")
            with live.connect() as c:
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 2
                )

    def test_source_failure_never_clears(self):
        a, b = BY_ID["late-receipt"]["samples"]
        with (
            patch.object(
                live, "related_pools", side_effect=sources.SourceError("limited")
            ),
            patch.object(live, "rpc", return_value=[]),
        ):
            self.assertEqual(live.investigate(a, b)["status"], "unresolved")

    def test_archived_search_uses_candidate_history(self):
        for key, expected in [("rpow", 1), ("torplug", 5)]:
            result = engine.field_replay({}, key)
            self.assertEqual(result["search"]["history_count"], 64)
            self.assertEqual(result["search"]["receipts_examined"], expected)
            previous, current = result["readings"][-2:]
            empty = investigate_window(
                previous, current, lambda mint: ([], ""), lambda pool: [], self.fail
            )
            self.assertEqual(empty["status"], "unresolved")
            self.assertEqual(empty["receipts"], [])

    def test_two_real_withdrawals_different_windows(self):
        for key, inside, offset, atoms in [
            ("rpow", True, 39, "218548567631"),
            ("torplug", False, -18, "694491393413"),
        ]:
            f = engine.field_replay({}, key)
            self.assertEqual(
                (f["inside_window"], f["offset_seconds"], f["window_triggered"]),
                (inside, offset, True),
            )
            sol = next(v for v in f["receipt"]["withdrawn"] if v["mint"] == sources.SOL)
            self.assertEqual(sol["amount"], atoms)

    def test_rpc_still_read_when_venue_provider_fails(self):
        f = engine.field_replay({}, "rpow")
        a, b = f["readings"][-2:]
        r = f["receipt"]
        raw = json.loads(
            (
                engine.ROOT / "evidence" / "transactions" / (r["signature"] + ".json")
            ).read_text()
        )
        entries = [
            {
                "signature": r["signature"],
                "blockTime": int(engine.stamp(r["t"])),
                "err": None,
            }
        ]
        with (
            patch.object(
                live, "related_pools", side_effect=sources.SourceError("limited")
            ),
            patch.object(live, "rpc", return_value=entries),
            patch.object(live, "transaction", return_value=raw),
        ):
            answer = live.investigate(a, b)
            self.assertEqual(answer["status"], "withdrawal_in_window")
            self.assertIn("market_lookup_warning", answer)

    def test_route_search_and_call_bound(self):
        r = receipt("full-route")
        a = {"t": "2025-04-15T01:40:38Z"}
        b = {"t": "2025-04-15T01:40:40Z", "mint": r["mint"], "pool": r["curve"]}
        candidates = [{"pool": r["pool"], "created": r["t"], "dex": "pumpswap"}]
        history = [
            {
                "signature": r["signature"],
                "blockTime": int(engine.stamp(r["t"])),
                "err": None,
            }
        ]
        with (
            patch.object(
                live,
                "related_pools",
                return_value=(candidates, "https://example.invalid"),
            ),
            patch.object(live, "rpc", return_value=history),
            patch.object(live, "transaction", return_value=transaction("full-route")),
        ):
            q = live.investigate(a, b)
            self.assertEqual((q["status"], q["calls"]), ("route_verified", 3))

    def test_invalid_addresses(self):
        for value in ("abc", "0" * 44, "1" * 49):
            with self.assertRaises(ValueError):
                sources.address(value)

    def test_unsupported_transaction(self):
        t = transaction("full-route")
        t["transaction"]["message"]["instructions"] = []
        t["meta"]["innerInstructions"] = []
        self.assertEqual(inspect(t)["outcome"], "unsupported")


if __name__ == "__main__":
    unittest.main()
