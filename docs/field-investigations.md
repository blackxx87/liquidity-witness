# Triage a published liquidity incident

A wallet risk desk has one decision to make when reserves fall. Should it escalate a verified withdrawal, keep investigating an unexplained movement, or continue monitoring? Liquidity Witness checks the pool's wrapped SOL vault and prepares the evidence for the next reviewer.

## Replay the alert the monitor caught live

On your first visit, select **I agree to the terms · Replay the real alert**. Read the decision and open **Verify the Solana receipt**. Expand **How the agent checked this alert** for the thresholds and UTC interval. On 9 December 2026 we selected the monitored pools before the subsequent readings. For pool B5L6…SUe4 the first reading was at 02:46:45 UTC and the next at 02:47:55. The market signal crossed both the 5% and USD 500 thresholds. The decline in SOL-adjusted aggregate reserves was over 99.99%, about USD 13,600. Starting with that pool and the observation window, the monitor found a finalized withdrawal at 02:46:52. The wrapped SOL vault fell from 119.737499537 to 0.000000002 WSOL.

Expand **Compare two other decisions from live monitoring** to see a below-threshold move and an unresolved decline. An operator can send the receipt, remaining balance and UTC interval to the liquidity risk desk. The dollar estimate describes the whole pool. The finalized transfer measures the wrapped SOL leg. These figures cannot establish an investor’s loss. The replay reruns the onchain search against captured index responses. The original historical market series remains outside the distribution. [Finalized receipt](https://explorer.solana.com/tx/43yAP41gHzUyCKmmQF9GKP2jdaU3JtXVv6B3RLQSaKRPjvHVpAokAtkGwWJyicsrWN6QbMdgYkZxSDKjLzY7YFD8) · [Pool](https://www.geckoterminal.com/solana/pools/B5L6zS7qYA8jt1RWsPkEtqTFmAMNVCVEHDoCQLtMSUe4) · [Powered by CoinGecko API](https://www.coingecko.com/en/api/)

Select **Run a live CoinGecko comparison** for two fresh readings on an example pool. The workbench applies the recorded alert’s two thresholds and shows the exact inputs in **Check the calculation**. These readings describe the current example, separate from the historical estimate above.

## Review USAOIL in the workbench

1. In **Investigate**, choose **USAOIL** and select **Investigate this pool**. The workbench checks the minute ending at 01:17:25 UTC on 15 March 2026. Read **Operator handoff**. The verified withdrawal removed 139.406386186 WSOL, leaving 0.000000025 WSOL in that vault.
2. Open **Compare with the published investigation**. Follow the independent report and its cited transaction. The two links let a reviewer distinguish the historical account from what the software calculated.
3. Choose **One second earlier** and run again. The withdrawal was outside that cutoff. Compare the decision and selected receipt. Change back to the event, set a different USD threshold and run again to change the monetary priority. The onchain amount is fixed.
4. Select **Save this decision** to hand over the action, receipt, remaining SOL, time window and coverage. In **My pool**, the same handoff works with fresh Solana data.

## Five external cases

We selected all four named withdrawals and the named comparison trade in Bitquery Research's transaction appendix. Bitquery published its own investigation before this replay. The pool search received the pool address and the event time, located from public records. The appendix supplies four pool addresses. For USAOIL we resolved the shared pool from the published opening and withdrawal. The search received no reference signature. The workbench compares the published transaction only after calculating its own result. The read-only Solana capture uses the pool account to identify its vault. All balance changes come from the finalized historical receipts. The UTC cutoff applies to transaction block times. The USD estimate is obtained retrospectively from CoinGecko. [Bitquery Research](https://bitquery.io/investigations/meteora-pools-emptied) · [Powered by CoinGecko API](https://www.coingecko.com/en/api/)

| Case | Onchain evidence | Triage finding | Verified / indexed in the minute | Independent check |
|---|---|---|---|---|
| USAOIL | 139.406386186 WSOL withdrawn | Withdrawal matched | 8/8 · complete | [Receipt](https://explorer.solana.com/tx/5tPNhyuiFStYDZwQfJm2dbVvvfT29X4n2G4z6SB33RWXVnAxxD7HBE76pnYQDWHmGjmyBvPqAUFkCxq61FUavpWU) |
| egglon | 91.4019285 WSOL withdrawn | Withdrawal covers part of the debit | 41/42 · partial | [Receipt](https://explorer.solana.com/tx/5aLDcKKknksT3hWiVG25RKUHmNsxCJJm1MXCAHS7yCCAtdB45hFBTW2vVyJJDNGVfDQtJUbPz6y5QTB6gSZ2WVyH) |
| LILPEPE | 1153.083010488 WSOL withdrawn | Withdrawal matched | 340/340 · partial | [Receipt](https://explorer.solana.com/tx/67E9NGwRtyYWZrF4ewgSpWr8SpKPCjbWM454PyBuWGZdTjhYnNSJDbN3Q245AMNwEduYrEfgEvxz27yDQARPv4Q1) |
| LEVERAGE10 | 525.200057044 WSOL withdrawn | Withdrawal matched | 336/336 · complete | [Receipt](https://explorer.solana.com/tx/4X4p7PVZ9oKUUvenvaQcSfKA2u6s5ik268T3r9kGFjCeb8sCpzGD4QaMpbQhWmjvAPKe3i8CX4TmY7YmCavUTeYr) |
| Vanguard | 0 WSOL change in the cited trade | Scope the trade separately | 308/308 · complete | [Receipt](https://explorer.solana.com/tx/3HVn5xNnDixd83bHkaS8J2xfD2ob2NENTG6rHpshFSVU8TvtbWGUmbyDx36Sc2qq3aGf3eVPzNC3QSr4kYqyG43B) |

The comparison covers the cited transaction and this vault. The study also follows trading after withdrawals and relationships between wallets. The handoff uses the balance immediately after the transaction when it flags that at most 1% remains.

**egglon** shows why the distinction matters. The exact vault debit was 91.404288494 WSOL. The verified withdrawal accounts for 91.4019285 WSOL. Keep the remaining 0.002359994 WSOL open for reconciliation. The transaction left just 0.00059 WSOL in the vault.

**Vanguard** tests a different question. The specific trade cited in the article began and ended with 70.0001 WSOL in that pool vault. A reviewer can rule out a net SOL drain in that transaction. Assess other activity in the minute separately.

The investigation reads up to 512 signature-index entries per saved case. The counts refer to successful transactions visible within that index. A partial result can still establish the amount in a named receipt. For LILPEPE the index stops inside the minute even though all 340 visible successful transactions were checked. A larger debit could exist earlier in that minute. Intent and any losses to investors require separate evidence. These cases were selected by a published researcher. They do not estimate prevalence or market-wide accuracy.

## A prospective monitoring run

On 9 December 2026 we observed the first eligible wrapped-SOL pools on GeckoTerminal's new Solana pools page. Two matched the selection rule. We kept both and took three live readings per pool, 70 seconds apart. Before the first reading we set a 5% SOL-normalized decline and a USD 500 minimum. All four intervals stayed below the combined thresholds. One interval had an 11.35% decline worth about USD 0.03. A percentage-only queue would have added one review. The combined rule added zero. This short run measures the difference between those queues. Adoption, analyst time and prevented losses were not measured. [Pool observed in that interval](https://www.geckoterminal.com/solana/pools/2sxe8xtNBm4SscSWiYRZDEC3N22UbLK9DzYvENRzMdU3) · [Second observed pool](https://www.geckoterminal.com/solana/pools/F41Xj6NbeDbNpKtSCyxy6LjvcUMRNRzKy2dXZ3xUfJTm) · [Powered by CoinGecko API](https://www.coingecko.com/en/api/)

In a second fixed-length run we selected newly listed supported pools with USD 5,000–250,000 in reserves. 2 eligible pools produced 12 successful live readings and 10 distinct comparable intervals. The percentage-only queue would have opened 2 reviews. The combined policy opened 2. One review found the withdrawal in the alert window. A second reserve decline of about USD 1,536 (7.47%) remained open because the available source coverage could not establish its cause. [Observed pool](https://www.geckoterminal.com/solana/pools/HFNFuFReKkqBFFEkGEohBZPFPTxRH4XosbdsrQDE9g5P) · [Powered by CoinGecko API](https://www.coingecko.com/en/api/)

## Repeat locally

For the same onchain check from the command line, run the following commands from the project directory. The saved Solana records ship with the project. Online access to the historical CoinGecko observation depends on its age and the provider plan.

```sh
python3 -B -m witness pool-check --accept-terms --case usaoil --end 2026-03-15T01:17:24Z
python3 -B -m witness pool-check --accept-terms --case usaoil
python3 -B -m witness pool-check --accept-terms --case egglon
python3 -B -m witness pool-check --accept-terms --case vanguard
```
