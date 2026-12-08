import copy
import json
from http.client import HTTPConnection
import os
import tempfile
import unittest
from threading import Thread
from unittest.mock import patch

from witness import engine, live
from witness.episodes import closing_balance, group_episodes
from witness.search import archived_investigation, investigate_window
from witness.server import serve
from witness.sources import SOL, iso, stamp


class Episodes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = engine.ROOT / "evidence"
        records = json.loads((cls.folder / "field-incidents.json").read_text())
        cls.rows = {}
        for key in ("spx6900", "spx6900-short", "laura"):
            a, b = records[key]["samples"][-2:]
            cls.rows[key] = {
                "previous": a,
                "observation": b,
                "investigation": archived_investigation(cls.folder, key, a, b),
            }

    def test_public_replays_share_the_live_episode_view(self):
        for key in ("spx6900", "spx6900-short"):
            episodes = engine.field_replay({}, key)["episodes"]
            self.assertEqual(
                episodes,
                group_episodes([self.rows["spx6900"], self.rows["spx6900-short"]]),
            )
            (e,) = episodes
            self.assertIn("324.365296319", e["headline"])
            self.assertIn("0.000001373 SOL", e["detail"])
            self.assertEqual(
                [(w["duration"], w["offset_seconds"]) for w in e["windows"]],
                [(325, 172), (65, -23)],
            )
        self.assertFalse(
            engine.field_replay({"material": 100000000}, "spx6900").get("episodes")
        )

    def test_audit_requires_same_pool_and_exact_interval(self):
        row = copy.deepcopy(self.rows["laura"])
        (e,) = engine.field_replay({}, "laura")["episodes"]
        self.assertEqual(e["headline"], "Cause remains open")
        self.assertIn("33 seconds", e["detail"])
        self.assertIn("2 swaps", e["detail"])
        row["previous"]["t"] = iso(stamp(row["previous"]["t"]) + 1)
        (e,) = group_episodes([row])
        self.assertIn("34 seconds", e["detail"])
        self.assertNotIn("swaps", e["detail"])
        self.assertNotIn("audit", e["windows"][0])

    def test_missing_ambiguous_or_wrong_vault_balance_is_unknown(self):
        (receipt,) = self.rows["spx6900"]["investigation"]["receipts"]
        raw = json.loads(
            (
                self.folder / "transactions" / (receipt["signature"] + ".json")
            ).read_text()
        )
        leg = next(v for v in receipt["withdrawn"] if v["mint"] == SOL)
        keys = raw["transaction"]["message"]["accountKeys"]
        vault = next(
            b
            for b in raw["meta"]["postTokenBalances"]
            if keys[b["accountIndex"]]["pubkey"] == leg["vault"]
        )
        self.assertEqual(closing_balance(raw, receipt)["amount"], "1373")
        for replacements in (
            [],
            [vault, vault],
            [dict(vault, mint="other")],
            [None],
            [dict(vault, uiTokenAmount="invalid")],
        ):
            raw["meta"]["postTokenBalances"] = replacements
            self.assertIsNone(closing_balance(raw, receipt))
        raw["meta"]["postTokenBalances"] = [
            dict(vault, uiTokenAmount={"amount": "0", "decimals": 9})
        ]
        self.assertEqual(closing_balance(raw, receipt)["amount"], "0")

    def test_signatures_and_pools_do_not_merge_transitively(self):
        row = copy.deepcopy(self.rows["spx6900"])
        (receipt,) = row["investigation"]["receipts"]
        other = dict(receipt, signature="second")
        row["investigation"]["receipts"].append(other)
        row["previous_investigations"] = [row["investigation"]]
        elsewhere = copy.deepcopy(row)
        elsewhere["observation"]["pool"] = "another-pool"
        episodes = group_episodes([row, elsewhere, row])
        self.assertEqual(len(episodes), 3)
        self.assertEqual(
            {e["signature"] for e in episodes}, {receipt["signature"], "second", None}
        )
        self.assertTrue(all(len(e["windows"]) == 1 for e in episodes))
        unknown = next(e for e in episodes if e["signature"] is None)
        self.assertEqual(unknown["pool"], "another-pool")
        elsewhere["investigation"]["receipts"] = [dict(receipt, pool="another-pool")]
        self.assertEqual(len(group_episodes([row, elsewhere])), 3)
        second = next(e for e in episodes if e["signature"] == "second")
        self.assertNotIn("remained", second["detail"])

    def test_retry_links_original_windows_and_preserves_raw_history(self):
        wide, short = (self.rows[k] for k in ("spx6900", "spx6900-short"))
        pool = wide["observation"]["pool"]
        pending = dict(
            status="unresolved", receipts=[], reason="Awaiting source", temporary=True
        )
        with (
            tempfile.TemporaryDirectory() as data,
            patch.dict(os.environ, WITNESS_DATA_DIR=data),
        ):
            # Each monitoring cadence has its own baseline. Both incident records share the device.
            for row, scan in ((short, short["investigation"]), (wide, pending)):
                with live.connect() as db:
                    db.execute("DELETE FROM samples")
                with (
                    patch.object(
                        live,
                        "sample",
                        side_effect=[row["previous"], row["observation"]],
                    ),
                    patch.object(live, "investigate", return_value=scan),
                ):
                    self.assertEqual(live.observe(pool, {})["action"], "baseline")
                    live.observe(pool, {})
            self.assertEqual(len(live.saved_episodes(pool)), 2)
            with live.connect() as db:
                db.execute("UPDATE investigation_jobs SET due=0")
            with patch.object(
                live, "investigate", return_value=wide["investigation"]
            ) as retry:
                live.resume_due()
                live.resume_due()
                retry.assert_called_once()
            (episode,) = live.saved_episodes(pool)
            self.assertEqual([w["attempts"] for w in episode["windows"]], [2, 1])
            self.assertEqual(
                [w["offset_seconds"] for w in episode["windows"]], [172, -23]
            )
            self.assertEqual(len(live.history(pool)), 2)
            self.assertEqual(live.saved_episodes(pool), [episode])

    def test_group_before_history_limit_and_reopen_legacy_data(self):
        wide, short = (
            copy.deepcopy(self.rows[k]) for k in ("spx6900", "spx6900-short")
        )
        pool = wide["observation"]["pool"]
        for row in (wide, short):
            row["investigation"].pop("closing_balances", None)
        rows = [wide, short]
        # Intervening unresolved windows must not hide the older member of the episode.
        for delta in range(1, 13):
            end = stamp(short["observation"]["t"]) + delta
            rows.append(
                {
                    "previous": {"t": iso(end - 1)},
                    "observation": {"pool": pool, "t": iso(end)},
                    "investigation": {"receipts": [], "reason": "Unresolved"},
                }
            )
        with (
            tempfile.TemporaryDirectory() as data,
            patch.dict(os.environ, WITNESS_DATA_DIR=data),
        ):
            with live.connect() as db:
                db.executemany(
                    "INSERT INTO incidents VALUES (?,?,?)",
                    [(pool, r["observation"]["t"], json.dumps(r)) for r in rows],
                )
            self.assertEqual(len(live.history(pool)), 10)
            episodes = live.saved_episodes(pool)
            self.assertEqual(len(episodes), 10)
            self.assertEqual(len(episodes[0]["windows"]), 2)
            self.assertIn("0.000001373 SOL", episodes[0]["detail"])

    def test_two_new_alerts_over_http_use_one_receipt(self):
        # Three simulated market readings around an authentic finalized transaction.
        row = self.rows["spx6900"]
        (receipt,) = row["investigation"]["receipts"]
        pool, sig, t = receipt["pool"], receipt["signature"], stamp(receipt["t"])
        raw = json.loads((self.folder / "transactions" / (sig + ".json")).read_text())
        samples = []
        for offset, reserve in ((-45, "100000"), (10, "40000"), (69, "16000")):
            at = iso(t + offset)
            samples.append(
                dict(
                    row["observation"],
                    t=at,
                    usd=reserve,
                    sol=dict(row["observation"]["sol"], t=at),
                )
            )

        def search(a, b):
            return investigate_window(
                a,
                b,
                lambda _: ([], ""),
                lambda _: [{"signature": sig, "blockTime": t}],
                lambda _: raw,
            )

        def post(path):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
            try:
                conn.request(
                    "POST",
                    path,
                    json.dumps({"pool": pool}),
                    {"Content-Type": "application/json"},
                )
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                return json.load(response)
            finally:
                conn.close()

        with (
            tempfile.TemporaryDirectory() as data,
            patch.dict(os.environ, WITNESS_DATA_DIR=data),
            patch.object(live, "sample", side_effect=samples),
            patch.object(live, "investigate", side_effect=search),
            serve(0) as server,
        ):
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                self.assertEqual(post("/api/pool")["action"], "baseline")
                (first,) = post("/api/pool")["episodes"]
                self.assertEqual(len(first["windows"]), 1)
                result = post("/api/pool")
                self.assertEqual(
                    result["investigation"]["closing_balances"][sig]["amount"], "1373"
                )
                (second,) = result["episodes"]
                self.assertEqual(second["signature"], sig)
                self.assertEqual(
                    [(w["timing"], w["offset_seconds"]) for w in second["windows"]],
                    [("before", -10), ("inside", 45)],
                )
                self.assertEqual(post("/api/episodes"), [second])
                self.assertEqual(len(post("/api/history")), 2)
            finally:
                server.shutdown()
                thread.join()
