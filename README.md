# Liquidity Witness

A read-only agent for teams that operate Solana wallet alerts. It checks whether a finalized transaction explains a reserve change, identifies withdrawals that merit review and keeps a case open when the evidence falls short.

## Run the workbench

With Python 3.10 or newer, open a terminal in this directory and run:

```sh
python3 -B -m witness ui --open
```

The app opens at **http://127.0.0.1:8774/**. On Windows use `py -3 -m witness ui --open`. On macOS you can also open **Start Witness.command**. Press Ctrl+C to stop. The offline exercises need no account, key, wallet or installation of additional packages. For live lookups, the Python runtime must be able to reach the data providers via HTTPS.

1. **Verify a real withdrawal.** From the home page, open the SPX6900 check. The agent verifies the finalized vault transfer and asks CoinGecko for the last eligible SOL/USD price at or before execution. Open the receipt and benchmark to check both sources. Change the USD review threshold and verify again. If pricing is unavailable, the vault movement remains verifiable and the dollar decision stays open.
2. **Test my rule.** Compare a successful-call rule with a rule fitted on separate cases. The offline exercise pairs synthetic USD inputs with finalized Solana records. Expand the timeline and change the coverage floor to see exactly why the policies disagree.
3. **Reserve watch.** Choose SPX6900 and replay its two modeled windows around one real withdrawal. Switch to LAURA for an unresolved cause. To use real market readings, enter a public Solana pool or select **Use example**, then **Watch twice**. Allow 65 seconds for a second reading. A threshold crossing triggers the search. You can also import your own observations or inspect another finalized signature.

![Workbench and synthetic reserve scenario](docs/workbench.png)

![Comparing the two clearance decisions in the rule lab](docs/rule-comparison.png)

![One finalized withdrawal checked against two modeled windows](docs/two-windows.png)

## How CoinGecko API is used

The live pool monitor combines a time-stamped SOL/USD price from Simple Price with pool reserves from GeckoTerminal or CoinGecko’s authenticated onchain API. It converts each observation to SOL-equivalent terms before applying both percentage and dollar thresholds. The real withdrawal check uses the historical chart range API to value the verified wrapped SOL leg. Only a positive price within the two hours ending at execution can drive the dollar decision. Links alongside the live output identify its providers. Configure optional keys in your shell as described in [.env.example](.env.example). [Powered by CoinGecko API](https://www.coingecko.com/en/api/)

## How Solana is used

The agent checks finalized signatures, program instructions, pool and mint identities, vault ownership and transfers. Its bounded search can find receipts from a time window without being given a signature. Overlapping windows share an episode when they refer to the same verified transaction. A withdrawal alone cannot establish intent or explain every change in aggregate market value. [Solana RPC](https://solana.com/docs/rpc/http/gettransaction) · [48-pool search results](docs/search-validation.md)

## Evidence and privacy

All packaged market prices and USD reserve readings in the offline exercises are synthetic. The transaction records, vault balances, signature histories and account responses come from Solana mainnet. Replay timestamps delimit the exercise. The reserve and price widgets do not reconstruct historical market prices. The real withdrawal check queries a historical price on demand and explicitly labels its receipt source; when RPC is unavailable it can verify the packaged finalized record. The download in Reserve watch contains synthetic observations suitable for the file importer.

The local server listens on loopback. It serves its own font and visual assets. Imported files are evaluated locally. Live queries disclose public addresses and query times to the configured providers. The personal watch history is stored under `~/.liquidity-witness/`; set `WITNESS_DATA_DIR` to use another directory. To back up or restore it, stop the app and copy that directory. Respect provider attribution and applicable API terms when displaying their data. [CoinGecko API terms](https://www.coingecko.com/en/api_terms)

## Reproduce a decision

```sh
python3 -B -m witness withdrawal --material 1000
python3 -B -m witness audit --rule funded --floor 90
python3 -B -m witness replay --case spx6900
python3 -B -m witness investigate 27q5HPiJ9nLpFvDUmfj9bVLmhwcZuCb2uMmR8xRLi9T3 FnRgG95WQSGeykMVPe64HriTJeph55tDHb12mYTBsy2n meteora-damm-v2 2026-12-07T13:50:33Z 2026-12-07T13:55:58Z
python3 -B -m unittest discover -s tests
```

The investigation uses live providers subject to rate limits, archival coverage and a bounded request budget. The replay runs offline. The SHA-256 inventory in `evidence/integrity.json` verifies the packaged records at startup.

Built for Long Tail in December 2026. The rule search, reserve monitor, finalized-transaction checks, retry handling, episode comparison and withdrawal valuation were developed for this entry. The VertriX identity predates the event. The local Manrope font includes its OFL notice under `web/brand/`.

The Solana Long-Tail Observatory helped identify pool examples for investigation. Its [MIT notice](docs/Observatory-LICENSE.txt) accompanies that credit. [Source project](https://github.com/xgbtxy/solana-longtail-observatory)
