# Liquidity Witness

When a Solana pool loses reserves, wallet risk teams need to decide whether to escalate. Liquidity Witness checks the market signal against finalized transactions and hands over the decision with its evidence.

## Try the demo

**Try the real alert:** [Open the judge preview](https://liquidity-witness-preview.onrender.com/) to see the decision and check the Solana receipt immediately. Select **Run the full demo** to open the [workbench](https://liquidity-witness-judge.onrender.com/) with CoinGecko evidence, more cases and live data. The workbench can take about a minute to wake after inactivity. Its live tools send public pool or transaction identifiers and requested time ranges to the listed providers.

Extract the ZIP. On macOS, open **Start Demo.command**. From a terminal with Python 3.10 or newer, run:

```sh
python3 -B -m witness demo --open
```

On Windows use `py -3 -m witness demo --open`. Read the terms and privacy notice. **I agree to the terms · Replay the real alert** rechecks a real withdrawal from bundled Solana records without live provider calls. **I agree to the terms · Open live tools** opens the workbench for current pool and transaction data. Neither path needs a wallet. Live checks send public pool or transaction identifiers and requested time ranges to the listed providers.

**Suggested judge route:** start with the recorded 119.737499535 WSOL withdrawal, open **Verify the Solana receipt**, and then expand **Compare two other decisions from live monitoring**. The alert page links to the other investigations, reserve-watch examples and all 12 Rule Lab scenarios. For a second real investigation, choose **SPX6900** to let the agent find the largest debit without a supplied transaction signature; choose **LAURA** to see a withdrawal that falls outside the selected minute and therefore remains unresolved. The Rule Lab market readings are modeled and labeled separately from the real finalized Solana receipts.

[Judge's route map](docs/judge-map.md) explains how the workbench areas, all 12 Rule Lab cases and the field evidence fit the track.

**Escalate this withdrawal.** During live monitoring the agent found 119.737499535 wrapped SOL withdrawn in a 70-second interval. Only 0.000000002 remained in that vault. Select **Verify the Solana receipt** to check the decision. Select **Run a live CoinGecko comparison** beneath the recorded market estimate to watch two fresh readings on the example pool. The result shows both sources, the exact inputs and how the thresholds were applied. [Field evidence and method](docs/field-investigations.md)

![Real reserve alert, verified withdrawal and link to its Solana receipt](docs/observed-alert.png)

Select **Investigate another pool** to work with other examples or enter your own pool address. For a live CoinGecko check, open **Reserve watch**, select **Use example** or enter a supported Solana pool address, then select **Watch twice · 65 s**. After the second observation, the result shows pool reserve values, CoinGecko SOL/USD values, the raw and SOL-adjusted changes, the exact thresholds and whether they opened a review. It also names the reserve provider and links the market source. Live source lookups and historical dollar valuations need internet access. Each browser has its own watch history. Press Ctrl+C in the terminal to stop. [Shared demo and hosting instructions](docs/shared-demo.md)

## Evidence from a broader live cohort

Before seeing future price moves, the monitor selected 61 supported pools and observed 610 comparable windows: nine 65-second windows and one 325-second window per pool. Three windows crossed thresholds; they represented two pools and one repeated withdrawal across overlapping windows. The on-chain review confirmed one withdrawal inside a window and left two 65-second attributions open. This is field evidence for the same liquidity-risk workflow, not a market-wide accuracy estimate. [Protocol, CoinGecko calculations and receipts](docs/prospective-monitoring.md)

<details>
<summary>Explore other cases, tools and screenshots</summary>

**Compare a published case.** In **Investigate**, choose **USAOIL** and select **Investigate this pool**. Read the operator handoff and expand **Compare with the published investigation**. Change **Transaction time cutoff** to **One second earlier** and run it again to see which conclusion the earlier evidence supported. Repeat with egglon to investigate a debit that only partly matches its withdrawal. [Five published cases and a live monitoring trial](docs/field-investigations.md)

1. **Investigate this pool.** Choose **SPX6900** on the home screen. Supply no transaction signature or event minute. The agent reads the pool account, locates its wrapped SOL vault, scans finalized activity and selects the largest observed debit. Open the selected transaction and **Verify the USD estimate** to see the historical CoinGecko observation, its age and the exact calculation. Use **Save this decision** to keep a copy you can reopen offline. The vault lost **324.365296319 wrapped SOL** in a verified withdrawal. Change the review threshold to see the independent dollar decision.
2. **Try LAURA in the same form.** Its largest debit in the selected minute was **0.001099466 wrapped SOL**. The verified withdrawal of **6.795017022 wrapped SOL** occurred 66 seconds before that debit, outside the review window. Open both transactions and check their slots. The cause stays open.
3. **Choose My pool** and paste a PumpSwap or Meteora DAMM v2 address with a wrapped SOL vault. The agent repeats the investigation against live finalized RPC data. By default it scans the minute ending at the latest successful activity. Expand **Time and review threshold** to supply another UTC end time. A partial result lists unchecked transactions. For a temporary interruption, **Resume this window** continues from the same records after the indicated wait. Missing receipt data stays marked as unverified. **Monitor total pool reserves** carries the address into the existing watch.
4. **Follow one risk-review workflow.** **Investigate** finds and verifies a pool-vault withdrawal. **Reserve watch** compares live CoinGecko market inputs and investigates a material decline. **Inspect receipt** checks the finalized transaction and historical USD threshold. **Rule lab** compares clearance policies on separate mints using clearly labeled synthetic market inputs and real Solana receipts. Its 12 scenarios exercise different risk-review conditions; they are not counted as live market results. Import your own ordered reserve readings in **Reserve watch**. **Investigate largest alert** searches Solana without being given a signature. The same verified withdrawal is checked against overlapping windows.

![Comparing two clearance decisions](docs/rule-comparison.png)

![USAOIL operator handoff and comparison with the public investigation](docs/field-handoff.png)

</details>

### What was searched?

The two pool examples preserve pre-existing finalized mainnet signature indexes. The program locates the latest successful activity and sets the window itself. It checks pre/post token balances for the exact onchain vault and matches a decoded withdrawal against the selected transaction, vault and net amount. When that match is missing it looks for an earlier withdrawal in the preceding two minutes. Amounts on this screen describe one asset in one vault. Aggregate market reserves are investigated separately in Reserve watch.

The default SPX6900 minute covers 249 successful transactions. LAURA covers two in the selected minute, followed by 14 checks of earlier transactions. Each live pass reads up to 16 new receipts in the target minute and checks up to 16 in preceding activity within a time budget. The browser can resume the same minute and read older index pages, from 128 entries initially up to 512 in total. The result distinguishes a complete selected minute from a partial search; selecting another time in a recorded example is also subject to available evidence. With no historical CoinGecko price the dollar threshold remains unresolved. The chain evidence can still be verified offline. [Eight additional mainnet pools, receipt links and a repeatable command](docs/pool-investigation-validation.md)

## How CoinGecko API is used

The live pool monitor combines a time-stamped SOL/USD price from Simple Price with pool reserves from GeckoTerminal or CoinGecko’s authenticated onchain API. It converts each observation to SOL-equivalent terms before applying both percentage and dollar thresholds. The real withdrawal check uses the historical chart range API to value the verified wrapped SOL leg. The agent requests hourly data explicitly. It uses a single positive observation at the start of the transaction’s UTC hour. The workbench keeps the first accepted observation for that transaction time in the session. A fresh session may receive a revised price from the provider. The individual decision file preserves the estimate used, its timestamp, age, threshold and receipt. The guest link opens the timestamped hourly price on CoinGecko. Reserve watch also links to the public pool page and current SOL price. Configure optional keys in your shell as described in [.env.example](.env.example). [Powered by CoinGecko API](https://www.coingecko.com/en/api/)

## How Solana is used

The agent checks finalized signatures, program instructions, pool and mint identities, vault ownership and transfers. Its bounded search can find receipts from a time window without being given a signature. Overlapping windows share an episode when they refer to the same verified transaction. A withdrawal alone cannot establish intent or explain every change in aggregate market value. [Solana RPC](https://solana.com/docs/rpc/http/gettransaction) · [48-pool search results](docs/search-validation.md)

## Evidence and privacy

The Rule lab and synthetic Reserve watch exercises use modeled market prices and reserves. The recorded live alert preserves the rounded outcome of an actual CoinGecko-backed monitoring run and the public Solana records required to repeat its transaction search. The recorded pool investigations derive real vault balances from finalized Solana records and request an actual historical benchmark on demand. The transaction records, vault balances, signature histories and account responses come from Solana mainnet. Replay timestamps delimit the exercise. The reserve and price widgets do not reconstruct historical market prices. The real withdrawal check queries a historical price on demand and explicitly labels its receipt source; when RPC is unavailable it can verify the packaged finalized record. The download in Reserve watch contains synthetic observations suitable for the file importer.

## Hackathon build provenance

The software repository's first commit is dated 8 December 2026, within the 1–15 December Long Tail build window. The product workflows and evidence tooling in this repository were built for this entry. The VertriX brand identity predates the event; no earlier product codebase is being submitted as the project.

The browser and personal workbench keep observations and alerts in server memory. Each session expires after 30 minutes idle or 12 hours in total. Use **End session and erase history** at any time. Imported readings are processed for the request. Live investigations send public identifiers or time ranges to the relevant provider. The [terms of use](web/terms.html) and [privacy notice](web/privacy.html) describe the operator, sources and controls.

CLI live checks require your explicit acceptance of the bundled terms. A standalone watch holds its readings in memory until the command exits. It retries confirmed temporary capture failures up to twice and reports gaps on standard error. To attach a receipt in the same run, use `watch POOL --samples 2 --attach SIGNATURE --accept-terms`. To reuse readings between commands, start `python3 -m witness ui --port 8774`. Run `watch POOL --workbench 8774 --accept-terms`, then `attach POOL SIGNATURE --workbench 8774 --accept-terms` through `python3 -m witness`. The CLI has its own session, distinct from the browser. Only the local session token is saved. Use `python3 -m witness end-watch --workbench 8774` to erase it. A server restart releases all watches. See [operation and legacy cleanup](docs/shared-demo.md).

## Reproduce a decision

```sh
python3 -B -m witness pool-check --accept-terms --case laura
python3 -B -m witness pool-check --accept-terms --pool 27q5HPiJ9nLpFvDUmfj9bVLmhwcZuCb2uMmR8xRLi9T3
python3 -B -m witness withdrawal --accept-terms --material 1000
python3 -B -m witness audit --rule funded --floor 90
python3 -B -m witness replay --case spx6900
python3 -B -m witness investigate --accept-terms 27q5HPiJ9nLpFvDUmfj9bVLmhwcZuCb2uMmR8xRLi9T3 FnRgG95WQSGeykMVPe64HriTJeph55tDHb12mYTBsy2n meteora-damm-v2 2026-12-07T13:50:33Z 2026-12-07T13:55:58Z
python3 -B -m unittest discover -s tests
```

The investigation uses live providers subject to rate limits, archival coverage and a bounded request budget. The replay runs offline. The SHA-256 inventory in `evidence/integrity.json` verifies the packaged records at startup.

Built for Long Tail in December 2026. The rule search, reserve monitor, finalized-transaction checks, retry handling, episode comparison, withdrawal valuation, automatic pool investigations, published incident replays and operator handoffs were developed for this entry. The VertriX identity predates the event. The local Manrope font includes its OFL notice under `web/brand/`.

The Solana Long-Tail Observatory helped identify pool examples for investigation. Its [MIT notice](docs/Observatory-LICENSE.txt) accompanies that credit. [Source project](https://github.com/xgbtxy/solana-longtail-observatory)
