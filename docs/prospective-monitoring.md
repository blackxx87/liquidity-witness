# Prospective monitoring cohort

## Frozen before follow-up readings

On 7 December 2026, release 1.1.3 and its 15% / $1,000 rule were frozen before sampling. The monitor selected 61 supported Solana pools with wrapped SOL quote from public new-pool, trending and DEX listings. Pool selection did not use a future price move, alert, transaction signature or known outcome. The first scheduled request was rate-limited; the next ten reading rounds produced ten valid readings for every pool. Those readings yielded nine 65-second windows and one 325-second window per pool: 610 comparable windows in total. The 325-second window overlaps its constituent short windows. This was a prospectively selected, active-young-pool cohort, not a random sample of every Solana pool.

The three threshold crossings came from two pools. One SPX6900 withdrawal was outside a 65-second window by 23 seconds and inside the overlapping 325-second window. A LAURA alert had a separate withdrawal 33 seconds before its 65-second window; the two swaps inside the window changed the wrapped-SOL vault by only −0.001101088 SOL. The agent kept that alert's cause open. These timing checks show why a market alert and a matching in-window withdrawal must remain separate findings. The repeated SPX withdrawal is one event represented in two overlapping windows, not two independent incidents.

## What the CoinGecko prices changed

The monitor read pool reserves from GeckoTerminal and time-stamped SOL/USD from CoinGecko Simple Price. The live workbench uses the configured CoinGecko Onchain API when an authorized key is present; the public fallback is GeckoTerminal. In both cases, CoinGecko SOL/USD is used to compare each pool observation in a common SOL denomination before applying percentage and dollar limits.

| Live observation | Pool reserves, start → end | CoinGecko SOL/USD, start → end | SOL-adjusted move | On-chain review |
|---|---:|---:|---:|---|
| LAURA/SOL, 65 seconds | $2,572.0627 → $2.0033 | $61.00 → $61.01 | 99.92%, about $2,570.48 | A withdrawal was 33 seconds before the window; cause remains open. [Pool](https://www.geckoterminal.com/solana/pools/E1buNqqZjjTajVS5GZ95LwgeKWBnRfHaoux7V77kaqCu) · [Withdrawal](https://explorer.solana.com/tx/67DUBcGeJFAo2sWv6mXts2oJaVE1nWMRPCBA8mhm4gNNjcFbJtVC9K1R6WckacWbhXNAmHRo92Z1rE7JScXMVs7A) |
| SPX6900/SOL, 65 seconds | $39,566.4693 → $0.0000837316 | $60.97 → $60.95 | 100.00%, about $39,553.49 | The withdrawal preceded this window by 23 seconds. [Pool](https://www.geckoterminal.com/solana/pools/27q5HPiJ9nLpFvDUmfj9bVLmhwcZuCb2uMmR8xRLi9T3) · [Withdrawal](https://explorer.solana.com/tx/5ozro55vq7TRe3ML1ofN622vHZcy1wmpfL19U9z52CdbzaWSAAGEmH3ovHMQ7H9RXEvJKaPJoKAvKV6idJ5cBPQt) |
| SPX6900/SOL, 325 seconds | $38,014.99 → $0.0000837316 | $60.99 → $60.93 | 100.00%, about $37,977.59 | The same finalized withdrawal falls inside this longer window. |

The market reserve decline is not the withdrawal amount and does not establish investor loss. On LAURA the dollar reserve change and SOL-adjusted change are nearly equal because SOL moved only one cent during those readings; the CoinGecko price is shown as an input to the calculation, not as a claim that it changed this particular decision. Other live pairs can diverge when SOL moves more. The thresholds and formula are visible in **Reserve watch** after two live observations.

The separate one-minute live trial on 9 December is also documented in [field investigations](field-investigations.md): an 11.35% reserve move worth about $0.03 would enter a percentage-only review queue, while the $500 materiality floor filtered it out.

## Limits

The cohort proves these observed cases and permits a reproducible method check. It does not establish market-wide precision, recall, alert prevalence, analyst time saved, prevented losses or adoption. Several intervals can refer to the same withdrawal. The cohort used the 1.1.3 release frozen before collection; the SOL-normalized market-signal calculation is unchanged in the current workbench. No human risk-team study was run.

Attribution: [Powered by CoinGecko API](https://www.coingecko.com/en/api/). The underlying API response archive is retained in private research files and is not redistributed in this package.
