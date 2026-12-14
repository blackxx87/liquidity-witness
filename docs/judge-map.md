# Judge's project map

## What decision the agent supports

The intended operator is a Solana wallet-risk investigator reviewing a DEX pool whose reserves have fallen. Liquidity Witness checks the market move, searches finalized Solana activity, and prepares evidence to escalate, keep open, or clear under the chosen rule. It is read-only: it does not connect a wallet, sign, trade, or move funds.

## Run the complete workflow

1. Choose **I agree to the terms · Replay the real alert**. This is the recommended first case: a recorded monitoring alert contains a real 119.737499535 WSOL withdrawal and only 0.000000002 WSOL left in its vault. It runs without live provider calls.
2. Select **Verify the Solana receipt**, then expand **Compare two other decisions from live monitoring**. This shows the receipt behind the main decision and two outcomes that did not trigger the same escalation.
3. From **The other cases are ready to try**, choose another pool case, compare reserve cases, or open all 12 Rule Lab scenarios. To see automatic transaction discovery, choose **SPX6900** in **Investigate another pool**; the agent receives no transaction signature. Choose **LAURA** to see why a debit outside the selected minute does not close the investigation.
4. For live use, choose **I agree to the terms · Open live tools**. In **Reserve watch**, select **My pool** and use **Watch twice · 65 s** or capture two readings manually. The result shows both reserve readings and times, CoinGecko SOL/USD readings and times, the raw and SOL-adjusted changes, thresholds, and the decision. A public pool address is enough; no organization account or wallet is needed.

## Every workbench area serves that decision

| Workbench area | Role in the risk review | Data used |
|---|---|---|
| Investigate | Find the largest pool-vault debit in a bounded time window and prepare a receipt handoff | Finalized Solana records; CoinGecko historical SOL/USD for eligible valuation |
| Reserve watch | Compare market reserve movement, apply materiality thresholds, and investigate an alert | CoinGecko pool reserves and SOL/USD; finalized Solana records for alert follow-up |
| Inspect receipt | Verify a public finalized transaction and its USD threshold | Solana transaction and balance evidence; CoinGecko historical SOL/USD when available |
| Rule lab | Compare clearance policies and inspect a case at a time | 12 labeled scenarios; modeled market readings and real finalized Solana receipts |

All 12 Rule Lab cases are available in the judge-facing case selector and can be opened one by one. None is hidden or omitted. Five discovery cases are used to choose the proposed rule. The other seven are held out only from that fitting step, so they can check it independently; judges can still select and inspect every one. “Held out” does not mean removed from the product. The downloadable decision report is for the currently selected case and includes the shared rule-search and validation summary; select another case to create its report.

| Case | Split | What it checks |
|---|---|---|
| MEMESTONK | Discovery | A withdrawal receipt that predates the modeled reserve decline |
| qrBTC | Discovery | Funds routed from a bonding curve into a new pool, with partial retained funds |
| Cult | Discovery | A successful pool opening with the full source amount retained |
| Duplicate call | Discovery | A repeated call that did not create or fund another pool |
| Failed call | Discovery | An unsuccessful pool-opening call |
| QXM | Held out | A late receipt that predates the modeled decline |
| OFFATLAS | Held out | An older pool opening outside the modeled decline window |
| NVIDIA AI | Held out | A curve route with partial funds retained |
| PumpFrog | Held out | A second debit from the curve and its retained-funds evidence |
| QXM retry | Held out | A retry that did not create or fund a new pool |
| Funded pool | Held out | A successfully funded pool with the full source amount retained |
| Bundled purchase | Held out | A pool opening accompanied by another purchase |

The scenarios combine finalized Solana receipts with modeled market readings. Simulated reserve paths are exercises, not live market outcomes. All 12 cases remain selectable; the judge-facing replay foregrounds the primary real incident so the full case list does not crowd the first screen.

## What the field evidence establishes

- **Prospective live cohort:** 61 supported pools were selected before follow-up outcomes. Ten valid readings per pool produced 610 windows: nine 65-second intervals and one 325-second interval. Three windows crossed the rule, representing two pools and one repeated withdrawal in overlapping windows. One 325-second window contains a finalized withdrawal; two short-window attributions remain open. The cohort is biased toward active young pools and is not a random market sample. See [protocol, calculations, and receipts](prospective-monitoring.md).
- **Published incident comparisons:** five named cases compare the tool with an earlier public investigation. These are selected incidents, not a prevalence or accuracy sample. See [field investigations](field-investigations.md).
- **Unseen-pool search check:** eight pools were chosen before their outcomes to check whether the agent could select a debit without being given a signature. The selected amounts matched independent balance calculations in 8/8; one was a verified withdrawal and seven remained unattributed. Coverage was complete in three cases. See [pool investigation validation](pool-investigation-validation.md).
- **Live alert replay:** the packaged alert preserves a real 119.737499535 WSOL withdrawal, a 70-second observation window, the remaining vault balance, and the finalized receipt. See [field investigations](field-investigations.md).

These are concrete examples of the workflow, not a market-wide precision or recall estimate. No human risk-team usability study or analyst-time savings measurement has been performed; those claims are not made.

## How this maps to the Long Tail track

The CoinGecko feeds affect the reserve signal and its USD materiality decision; the CoinGecko price is shown beside both observations and the calculation in the live result. Solana is used to find and verify finalized pool-vault movements. The README provides a runnable end-to-end local demo, explains both data providers, includes screenshots, and separates synthetic exercises from live evidence.
