import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from witness import __main__ as cli
from witness import demo, engine, live, sources, withdrawal
from witness.watch_client import end_shared_watch, watch_client


class DataTerms(unittest.TestCase):
    def test_scheduled_watch_recovers_a_temporary_read_failure(self):
        first, second = engine.field_replay({}, "spx6900")["readings"][-2:]
        args = ["witness", "watch", first["pool"], "--samples", "2", "--accept-terms"]
        output, diagnostics = io.StringIO(), io.StringIO()
        with patch("sys.argv", args), patch.object(cli.time, "sleep") as sleep, patch.object(
            live, "sample",
            side_effect=[first, sources.TemporarySourceError("Rate limited", 45), second],
        ) as sample, patch.object(live, "investigate", return_value={"reason": "Test coverage"}), redirect_stdout(
            output
        ), redirect_stderr(diagnostics):
            cli.main()
        self.assertEqual(sample.call_count, 3)
        self.assertEqual([call.args for call in sleep.call_args_list], [(65,), (45,)])
        readings = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([r["observation"]["t"] for r in readings], [first["t"], second["t"]])
        self.assertEqual(readings[1]["previous"]["t"], first["t"])
        self.assertIn("retry", diagnostics.getvalue().lower())

    def test_watch_does_not_retry_a_permanent_or_ambiguous_failure(self):
        pool = engine.field_replay({}, "spx6900")["readings"][0]["pool"]
        args = ["witness", "watch", pool, "--accept-terms"]
        for failure in (sources.SourceError("Invalid pool"), OSError("Workspace commit status unknown")):
            with self.subTest(failure=failure), patch("sys.argv", args), patch.object(
                live, "sample", side_effect=failure
            ) as sample, patch.object(cli.time, "sleep") as sleep:
                with self.assertRaises(sources.SourceError):
                    cli.main()
                sample.assert_called_once()
                sleep.assert_not_called()

    def test_watch_skips_a_failed_sample_after_two_retries(self):
        first, second = engine.field_replay({}, "spx6900")["readings"][-2:]
        args = ["witness", "watch", first["pool"], "--samples", "3", "--interval", "10", "--accept-terms"]
        output, diagnostics = io.StringIO(), io.StringIO()
        unavailable = sources.TemporarySourceError("Provider unavailable")
        with patch("sys.argv", args), patch.object(cli.time, "sleep") as sleep, patch.object(
            live, "sample", side_effect=[first, unavailable, unavailable, unavailable, second]
        ), patch.object(live, "investigate", return_value={"reason": "Test coverage"}), redirect_stdout(
            output
        ), redirect_stderr(diagnostics):
            cli.main()
        self.assertEqual([call.args for call in sleep.call_args_list], [(10,), (5,), (10,), (10,)])
        self.assertIn("skipped sample 2 of 3", diagnostics.getvalue())
        readings = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([r["observation"]["t"] for r in readings], [first["t"], second["t"]])

    def test_zero_reserve_baseline_is_not_reported_as_a_zero_change(self):
        rows = engine.field_replay({}, "spx6900")["readings"][-2:]
        rows[0]["usd"] = "0"
        result = engine.market_signal(*rows, engine.settings({}))
        self.assertFalse(result["active"])
        self.assertIsNone(result["pct"])
        self.assertIsNone(result["size"])

    def test_attached_receipt_reports_window_and_identity_independently_of_alert(self):
        rows = engine.field_replay({}, "spx6900")["readings"][-2:]
        unrelated_signature = (
            "SXbt81edGTJ1xKpQssc8hHkhU94UAuCDhqVTfb1A8Fc5TgZEr22YAKoRbGkjaRNmuotbzdJSbYW2pAipoSPajku"
        )
        unrelated = json.loads(
            (engine.ROOT / "evidence" / "transactions" / (unrelated_signature + ".json")).read_bytes()
        )
        with patch.object(live, "connect") as connect, patch.object(
            live, "transaction", return_value=unrelated
        ):
            connection = connect.return_value.__enter__.return_value
            connection.execute.return_value.fetchall.return_value = [
                (json.dumps(row),) for row in reversed(rows)
            ]
            quiet = live.compare_own(
                rows[0]["pool"],
                unrelated_signature,
                {"drop": 100, "material": 1_000_000_000},
            )
        check = quiet["receipt_window"]
        self.assertEqual(
            quiet["receipt"]["reason"],
            "This finalized migration created the pool reported in its receipt",
        )
        self.assertNotIn("matching pool", quiet["receipt"]["reason"].lower())
        self.assertFalse(quiet["signal"]["active"])
        self.assertEqual(check["status"], "outside_window")
        self.assertFalse(check["inside_window"])
        self.assertFalse(check["pool_match"])
        self.assertFalse(check["mint_match"])
        self.assertTrue(any("predates" in reason for reason in check["reasons"]))
        self.assertTrue(any("different pool" in reason for reason in check["reasons"]))
        self.assertTrue(any("different token" in reason for reason in check["reasons"]))

        withdrawal_signature = withdrawal.SIGNATURE
        actual = json.loads(
            (engine.ROOT / "evidence" / "transactions" / (withdrawal_signature + ".json")).read_bytes()
        )
        with patch.object(live, "connect") as connect, patch.object(
            live, "transaction", return_value=actual
        ):
            connection = connect.return_value.__enter__.return_value
            connection.execute.return_value.fetchall.return_value = [
                (json.dumps(row),) for row in reversed(rows)
            ]
            matched = live.compare_own(rows[0]["pool"], withdrawal_signature, {})
        self.assertEqual(
            matched["receipt_window"]["status"], "verified_withdrawal_in_window"
        )
        self.assertTrue(matched["receipt_window"]["inside_window"])
        self.assertTrue(matched["receipt_window"]["pool_match"])
        self.assertTrue(matched["receipt_window"]["mint_match"])

    def test_attribution_follows_real_adapters_and_excludes_import(self):
        rows = engine.field_replay({}, "spx6900")["readings"][-2:]
        self.assertNotIn("attribution", live.import_watch(rows, {})["readings"][0])
        pool = rows[0]["pool"]
        reply = {"data":{"attributes":{"address":pool, "name":"Example","reserve_in_usd":"12"},
                 "relationships":{k:{"data":{"id":v}} for k,v in
                  [("base_token","solana_"+pool),("quote_token","solana_"+sources.SOL),("dex","pumpswap")]}}}
        with patch.object(sources, "read", side_effect=[reply, {"solana":{"usd":2,"last_updated_at":100}}]):
            reading = sources.sample(pool)
        with patch.object(withdrawal, "read", return_value={"prices":[[0,2]]}):
            historic = withdrawal.benchmark_at(100)
        for source in [reading, reading["sol"], historic]:
            self.assertEqual(source["attribution"], {"text":"Powered by CoinGecko API","url":"https://www.coingecko.com/en/api/"})

    def test_expired_price_removed_even_without_another_lookup(self):
        now = [0]
        cache = withdrawal.HistoricalQuotes(clock=lambda: now[0])
        cache.get("provider", 42, lambda _: {"usd":"3"})
        now[0] = 300
        cache.expire()
        self.assertFalse(cache.quotes)

    def test_external_factory_requires_host_notice_and_display_rights(self):
        with patch.dict("os.environ", {"WITNESS_DEMO_ORIGIN":"https://demo.example.org"}, clear=True):
            with self.assertRaisesRegex(ValueError, "display rights"):
                demo.create_app()
            with patch.dict("os.environ", {"WITNESS_HOST_PRIVACY":"Local TLS test. <script>"}):
                with self.assertRaises(ValueError):
                    demo.create_app()
                with patch.dict("os.environ", {"WITNESS_DISPLAY_AUTHORIZATION":"pro"}):
                    with self.assertRaisesRegex(ValueError, "active public API route"):
                        demo.create_app()
                with patch.dict("os.environ", {"WITNESS_DISPLAY_AUTHORIZATION":"public"}):
                    app = demo.create_app()
                    try:
                        self.assertIn(b"&lt;script&gt;", app.policies["/privacy.html"])
                        self.assertNotIn(b"In a local run", app.policies["/privacy.html"])
                    finally:
                        app.close()

    def test_render_origin_is_used_when_no_explicit_origin_is_set(self):
        self.assertEqual(
            demo.configured_origin({"RENDER_EXTERNAL_URL": "https://lw.onrender.com"}),
            "https://lw.onrender.com",
        )
        self.assertEqual(
            demo.configured_origin({
                "WITNESS_DEMO_ORIGIN": "https://custom.example",
                "RENDER_EXTERNAL_URL": "https://lw.onrender.com",
            }),
            "https://custom.example",
        )

    def test_render_configuration_builds_secure_app_with_server_side_key(self):
        notice = "Render hosts this demo in Singapore; service logs are retained for seven days."
        env = {
            "RENDER_EXTERNAL_URL": "https://lw.onrender.com",
            "COINGECKO_PRO_API_KEY": "test-only-placeholder",
            "WITNESS_DISPLAY_AUTHORIZATION": "pro",
            "WITNESS_HOST_PRIVACY": notice,
        }
        with patch.dict("os.environ", env, clear=True):
            app = demo.create_app()
            try:
                self.assertEqual(app.origin, "https://lw.onrender.com")
                self.assertTrue(app.secure)
                self.assertIn(notice.encode(), app.policies["/privacy.html"])
            finally:
                app.close()

    def test_cli_reconnects_to_same_watch_and_erases_it(self):
        rows = engine.field_replay({}, "spx6900")["readings"][-2:]
        pool = rows[0]["pool"]
        params = {"pool":pool}
        receipt = withdrawal.SIGNATURE
        raw = json.loads((engine.ROOT/"evidence"/"transactions"/(receipt+".json")).read_bytes())
        with tempfile.TemporaryDirectory() as folder, patch("pathlib.Path.home", return_value=Path(folder)), demo.local_server(0) as httpd:
            thread = Thread(target=httpd.serve_forever)
            thread.start()
            try:
                port = httpd.server_port
                with patch.object(live, "sample", side_effect=rows), patch.object(live, "investigate", return_value={"status":"unresolved","reason":"test","receipts":[]}):
                    with watch_client(port) as client:
                        self.assertEqual(client.post("/api/pool", params)["action"], "baseline")
                        self.assertEqual(client.post("/api/pool", params)["action"], "review")
                with watch_client(port, resume_only=True) as reopened, patch.object(live, "transaction", return_value=raw):
                    answer = reopened.post("/api/attach", {**params, "signature":receipt})
                    self.assertEqual(answer["receipt"]["signature"], receipt)
                    self.assertEqual(answer["attribution"], sources.MARKET_CREDIT)
                files = [p for p in Path(folder).rglob("*") if p.is_file() and not p.name.startswith("._")]
                self.assertEqual([p.name for p in files], [f"cli-session-{port}"])
                self.assertEqual(end_shared_watch(port), {"ended": True})
                self.assertFalse(files[0].exists())
                with self.assertRaises(sources.SourceError):
                    with watch_client(port, resume_only=True):
                        self.fail("deleted watch reopened")
            finally:
                httpd.shutdown()
                thread.join()
