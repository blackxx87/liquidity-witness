# Check the agent against public pool activity

Eight recently created mainnet pools were selected on 8 December 2026 at 01:54:07 UTC, before inspecting their outcomes. The selection includes PumpSwap and Meteora DAMM v2 pools. The agent received a pool account and its signature history. It chose the minute and the transaction.

An independent calculation ranked the wrapped SOL debits from finalized token balances. A separate protocol decoder checked the withdrawal event and outgoing transfers. Across the inspected records, the selected signature and amount agreed in eight of eight pools. One selected debit matched a withdrawal. Seven remained unattributed. Treating every debit as a withdrawal would have incorrectly attributed seven. Three of the eight selected minutes had full receipt coverage. A larger debit may exist outside the checked records in the other five. Two additional minutes bounded by successive pool transactions contained no successful activity.

## Inspect the selected transactions

All times are UTC on 8 December 2026. The counts show successful transactions checked in the selected minute and successful transactions listed for it in the returned index. Pools with similar token names have distinct addresses.

| Pool address | Window ended | Checked / listed | Selected debit (wrapped SOL) | Receipt |
|---|---|---:|---:|---|
| [UKrJmKr2…](https://explorer.solana.com/address/UKrJmKr23VqjKV15TSfYxAfApBbpcst3vGtFRKvHwBK) | 01:55:51 | 16 / 118 | 1.760512545 | [Cause open](https://explorer.solana.com/tx/5Jb1RNUs2PApj2dApgnBdQvosx7p1LpAhREZRWBD7xFLTF7FExSDn9X6Lvgp5NdXL5h3By2bVHhqrfoNTrU9sTqP) |
| [YLbuCCUy…](https://explorer.solana.com/address/YLbuCCUyNjdLQhGjnXNzRm5ictf17MrDV6QApcYyBKV) | 01:56:11 | 16 / 83 | 0.658559219 | [Cause open](https://explorer.solana.com/tx/QZeoDkGNJCYBZmGu3jnbGhA2DPYxS4msExDfebXz4fSQPqu3eoQScU9t92XaNMw1haXjbmensSKNP2R6Qf1pKcz) |
| [5MGYUDML…](https://explorer.solana.com/address/5MGYUDMLg9tHPaXqFnPVRUPYa1xpVmCUxT1PyrKiQp8G) | 01:56:58 | 8 / 8 | 0.000521682 | [Cause open](https://explorer.solana.com/tx/5rLZmCnG3zZj48SkND2CPzr4BP6KPWe2eommqLdYKxGPTQqxmyiBqZ12mvCyJpsBeTViBMhCbJ39JLzuVjQHwg29) |
| [BVB9Zu8P…](https://explorer.solana.com/address/BVB9Zu8Px7m8YFPyyi8eAyRZmqM3NCALfDkxKbvc8yyE) | 01:57:40 | 16 / 122 | 0.682094988 | [Cause open](https://explorer.solana.com/tx/AzuBJLQuCz1SVn4prFmUkGydKxDs8HNwoeoPrfqkwHcDZYpyTijE4iDM5GUhCvYR79GF2zCYrNJy7wVkBqZSCCF) |
| [ESzAFDnJ…](https://explorer.solana.com/address/ESzAFDnJYdZV68nSABfeMpnKSH69cZXm5N4XaChwqNYA) | 01:57:44 | 4 / 4 | 0.000378605 | [Cause open](https://explorer.solana.com/tx/5xfMrYonsG71jJZbLzgVq6E498Qo3xZw8hFvzKWncSdbG3yNVxReRGgQP4n8WPzu838BUcepBM1cBnzhwS9g2j2E) |
| [D88K1kUa…](https://explorer.solana.com/address/D88K1kUah7eVpx153PgLv3KHHAF4fa1wTtk7w4xyPydY) | 01:58:45 | 3 / 3 | 0.009776122 | [Cause open](https://explorer.solana.com/tx/5sReag4bgrBKTUHC8iAsPavdKf5HejvtDAVp7Pb7guEt3yz41CdX4q9J3u6y1NBsnjioo2RaZEJsf4reLZ9UsinJ) |
| [4BXN5uSV…](https://explorer.solana.com/address/4BXN5uSVjRsLvpCn9KruJsRNoHkoFeTuxENvZEd11g3C) | 01:59:03 | 16 / 18 | 0.246520434 | [Cause open](https://explorer.solana.com/tx/3E4KomKvJRYVr4J2ncWWZfVLs38mrD5DBnv31qtnQGB1tZnYYWEYiewdHpoRDWYzMfcYdUUiLz6b26SBswh7xKP8) |
| [BJW7Nmw5…](https://explorer.solana.com/address/BJW7Nmw5LvsDMMDftjS6jN2sreRxEGGNMKqKNz25zkUg) | 01:53:39 | 16 / 114 | 117.515584752 | [Verified withdrawal](https://explorer.solana.com/tx/2hF7tYNuVRRAnHUmevo74WZyba1SYKcg1oXXJY624b8NrEdT62KYuzcwBKuSCYgWySkVJDS2pMWjzUrq48QrA3ou) |

## Repeat a live check

In **Investigate**, choose **My pool**, paste the pool address and enter the UTC end time under **Time and review threshold**. The equivalent command for the last row is:

```sh
python3 -B -m witness pool-check --accept-terms --pool BJW7Nmw5LvsDMMDftjS6jN2sreRxEGGNMKqKNz25zkUg --end 2026-12-08T01:53:39Z
```

A new request depends on current RPC access to the historical interval. Its coverage can differ. The packaged SPX6900 and LAURA examples provide repeatable onchain checks without an archival RPC service. Historical USD valuations require an eligible CoinGecko quote.
