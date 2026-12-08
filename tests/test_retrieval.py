import json
import os
import tempfile
import unittest
from unittest.mock import patch

from witness import engine, live, sources
from witness.chain import inspect, METEORA, LIQUIDITY_EVENT
from witness.ledger import ReadBudget, pubkey
from witness.search import investigate_window


class Retrieval(unittest.TestCase):
    def test_new_public_replays_find_distinct_receipts(self):
        for case, protocol, seconds in (
            ("qsol", "Meteora DAMM v2", -22),
            ("pistacio", "PumpSwap", -16),
        ):
            f = engine.field_replay({}, case)
            self.assertEqual(f["search"]["status"], "withdrawal_before_window")
            self.assertEqual(f["receipt"]["protocol"], protocol)
            self.assertEqual(f["offset_seconds"], seconds)
            if case == "pistacio":
                self.assertGreater(f["search"]["indexed_signatures"], 0)

    def test_live_alert_places_withdrawal_between_earlier_readings(self):
        event = engine.field_replay({}, "laura")
        times = [sources.stamp(sample["t"]) for sample in event["readings"]]
        withdrawal = sources.stamp(event["receipt"]["t"])
        self.assertEqual((len(times), event["alerts"]), (4, 1))
        self.assertLess(times[1], withdrawal)
        self.assertLess(withdrawal, times[2])
        self.assertEqual(event["offset_seconds"], -33)
        self.assertEqual(event["search"]["status"], "withdrawal_before_window")
        self.assertEqual(event["wsol_leg"]["units"], "6.795017022")
        self.assertEqual(len(event["window_audit"]["transactions"]), 2)
        self.assertNotIn(
            event["receipt"]["signature"], event["window_audit"]["transactions"]
        )

    def test_same_live_receipt_changes_timing_between_observed_windows(self):
        wide = engine.field_replay({}, "spx6900")
        short = engine.field_replay({}, "spx6900-short")
        self.assertEqual(wide["receipt"]["signature"], short["receipt"]["signature"])
        self.assertTrue(wide["inside_window"])
        self.assertFalse(short["inside_window"])
        self.assertEqual((wide["offset_seconds"], short["offset_seconds"]), (172, -23))
        self.assertEqual(wide["wsol_leg"]["units"], "324.365296319")
        self.assertEqual(wide["comparison"]["after_sol"], "0.000001373")
        self.assertEqual(wide["search"]["retries"], 3)
        self.assertTrue(wide["search"]["temporary"])

    def test_meteora_rejects_unmatched_program_event(self):
        f = engine.field_replay({}, "qsol")
        sig = f["receipt"]["signature"]
        tx = json.loads(
            (engine.ROOT / "evidence" / "transactions" / (sig + ".json")).read_text()
        )
        for g in tx["meta"]["innerInstructions"]:
            for ix in g["instructions"]:
                if ix.get("programId") != METEORA:
                    continue
                data = sources.decode58(ix.get("data", ""))
                if data.startswith(LIQUIDITY_EVENT):
                    wrong = bytearray(data)
                    wrong[112] ^= 1
                    ix["data"] = pubkey(wrong)
        self.assertFalse(inspect(tx).get("withdrawn"))

    def test_retry_honors_delay_and_keeps_read_idempotent(self):
        now = [10]
        reads = []
        budget = ReadBudget(
            clock=lambda: now[0], sleep=lambda n: now.__setitem__(0, now[0] + n)
        )

        def read(key):
            reads.append((key, now[0]))
            if len(reads) == 1:
                raise sources.TemporarySourceError("limited", 12)
            return 42

        self.assertEqual(budget.read("Solana", read, "same"), 42)
        self.assertEqual(reads, [("same", 10), ("same", 22)])
        self.assertEqual(budget.retries, 1)
        with self.assertRaises(sources.TemporarySourceError):
            budget.read(
                "test",
                lambda: (_ for _ in ()).throw(
                    sources.TemporarySourceError("limited", 999)
                ),
            )
        self.assertGreaterEqual(budget.retry_after, 999)

    def test_persisted_retry_completes_original_window_once(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, {"WITNESS_DATA_DIR": d}),
        ):
            row = {
                "observation": {"t": "b"},
                "previous": {"t": "a"},
                "investigation": {"status": "unresolved", "temporary": True},
            }
            with live.connect() as c:
                c.execute(
                    "INSERT INTO incidents VALUES(?,?,?)", ("p", "b", json.dumps(row))
                )
                c.execute("INSERT INTO investigation_jobs VALUES(?,?,0,0)", ("p", "b"))
            with patch.object(
                live,
                "investigate",
                return_value={"status": "route_verified", "reason": "Verified"},
            ) as find:
                live.resume_due()
                live.resume_due()
                find.assert_called_once_with(row["previous"], row["observation"])
            with live.connect() as c:
                result = json.loads(
                    c.execute("SELECT data FROM incidents").fetchone()[0]
                )
                self.assertEqual(
                    result["previous_investigations"], [row["investigation"]]
                )
                self.assertEqual(result["investigation"]["status"], "route_verified")
                self.assertEqual(
                    c.execute("SELECT count(*) FROM investigation_jobs").fetchone()[0],
                    0,
                )

    def test_timestamp_and_signature_must_match_search(self):
        f = engine.field_replay({}, "rpow")
        r = f["receipt"]
        raw = json.loads(
            (
                engine.ROOT / "evidence" / "transactions" / (r["signature"] + ".json")
            ).read_text()
        )
        a, b = f["readings"][-2:]
        entry = {"blockTime": raw["blockTime"], "signature": r["signature"]}
        for bad in [
            {**entry, "signature": "different"},
            {**entry, "blockTime": raw["blockTime"] - 1},
        ]:
            result = investigate_window(
                a, b, lambda _: ([], ""), lambda _: [bad], lambda _: raw
            )
            self.assertEqual(result["status"], "unresolved")


class DenseHistory(unittest.TestCase):
    def test_failed_burst_expands_pages_before_concluding(self):
        from witness.ledger import LedgerIndex

        pages = []

        def rpc(method, request):
            self.assertEqual(method, "getSignaturesForAddress")
            size = request[1]["limit"]
            pages.append(size)
            if len(pages) == 3:
                return [{"signature": "funded", "blockTime": 101, "err": None}]
            return [
                {"signature": f"{len(pages)}-{n}", "blockTime": 105, "err": "failed"}
                for n in range(size)
            ]

        idx = LedgerIndex(rpc)
        entries = idx.history("curve", 100, 110)
        self.assertEqual(pages, [256, 1000, 1000])
        self.assertFalse(idx.truncated)
        self.assertEqual(entries[-1]["signature"], "funded")


class ConcurrentWithdrawals(unittest.TestCase):
    def test_keeps_both_verified_receipts_within_the_same_window(self):
        market = {
            "pool": "pool",
            "mint": "base",
            "dex": "pumpswap",
            "t": "2025-01-01T00:01:00Z",
        }
        previous = {"t": "2025-01-01T00:00:00Z"}
        entries = [
            {"signature": s, "blockTime": sources.stamp(market["t"])}
            for s in ("second", "first")
        ]

        def receipt(sig):
            return {
                "signature": sig,
                "t": market["t"],
                "outcome": "withdrawal",
                "pool": "pool",
                "withdrawn": [{"mint": "base"}, {"mint": "quote"}],
            }

        with patch("witness.search.inspect", side_effect=lambda obj: obj):
            answer = investigate_window(
                previous,
                market,
                lambda _: ([], ""),
                None,
                receipt,
                window_index=lambda *_: (entries, {"first", "second"}),
            )
        self.assertEqual(
            [r["signature"] for r in answer["receipts"]], ["second", "first"]
        )
        self.assertEqual(answer["status"], "withdrawal_in_window")
        self.assertIn("multiple", answer["reason"].lower())


class RetryReceiptHistory(unittest.TestCase):
    def test_partial_result_survives_an_incomplete_retry(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"WITNESS_DATA_DIR": tmp}),
        ):
            prior = {
                "status": "withdrawal_in_window",
                "receipts": [{"signature": "first"}],
                "temporary": True,
                "reason": "First finalized receipt",
            }
            retry = {
                "status": "unresolved",
                "receipts": [],
                "temporary": True,
                "source_error": "HTTP 429",
                "reason": "Incomplete archive",
            }
            observation = {
                "observation": {"t": "b"},
                "previous": {"t": "a"},
                "investigation": prior,
            }
            with live.connect() as db:
                db.execute(
                    "INSERT INTO incidents VALUES(?,?,?)",
                    ("pool", "b", json.dumps(observation)),
                )
                db.execute(
                    "INSERT INTO investigation_jobs VALUES(?,?,0,0)", ("pool", "b")
                )
            with patch.object(live, "investigate", return_value=retry):
                live.resume_due()
            with live.connect() as db:
                updated = json.loads(
                    db.execute("SELECT data FROM incidents").fetchone()[0]
                )
            self.assertEqual(updated["investigation"]["receipts"], prior["receipts"])
            self.assertEqual(updated["investigation"]["status"], "withdrawal_in_window")
            self.assertEqual(updated["investigation"]["source_error"], "HTTP 429")
            self.assertEqual(updated["previous_investigations"], [prior])
            with live.connect() as db:
                db.execute("UPDATE investigation_jobs SET due=0")
            later = {
                "status": "withdrawal_in_window",
                "reason": "Additional receipts verified",
                "receipts": [{"signature": "first"}, {"signature": "second"}],
            }
            with patch.object(live, "investigate", return_value=later):
                live.resume_due()
            with live.connect() as db:
                joined = json.loads(
                    db.execute("SELECT data FROM incidents").fetchone()[0]
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM investigation_jobs").fetchone()[0],
                    0,
                )
            self.assertEqual(
                [r["signature"] for r in joined["investigation"]["receipts"]],
                ["first", "second"],
            )
            self.assertIn("Multiple", joined["investigation"]["reason"])
