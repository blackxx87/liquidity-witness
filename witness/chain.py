"""Verify Pump migration receipts using finalized instruction trees and token balances."""

from .sources import AMM, PUMP, SOL, decode58, iso

TOKEN_PROGRAMS = {
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
}
MIGRATE = bytes([155, 234, 231, 146, 236, 158, 162, 30])
MIGRATE_V2 = bytes([187, 203, 18, 31, 206, 237, 254, 41])
CREATE = bytes([233, 146, 209, 142, 207, 104, 64, 188])
WITHDRAW = bytes([183, 18, 70, 156, 148, 109, 161, 34])


def discriminator(ix):
    try:
        return decode58(ix.get("data", ""))[:8]
    except ValueError:
        return b""


def flatten(tx):
    groups = {
        g["index"]: g["instructions"] for g in tx["meta"].get("innerInstructions") or []
    }
    rows = []
    for i, ix in enumerate(tx["transaction"]["message"]["instructions"]):
        rows.append((1, ix))
        rows.extend((x.get("stackHeight") or 0, x) for x in groups.get(i, []))
    return rows


def children(rows, index):
    depth = rows[index][0]
    end = index + 1
    while end < len(rows) and rows[end][0] > depth:
        end += 1
    return range(index + 1, end)


def token_balances(tx, when):
    keys = tx["transaction"]["message"]["accountKeys"]
    return {
        keys[b["accountIndex"]]["pubkey"]: b
        for b in tx["meta"].get(when + "TokenBalances") or []
    }


def transfer(ix):
    if ix.get("programId") not in TOKEN_PROGRAMS:
        return None
    parsed = ix.get("parsed", {})
    if parsed.get("type") not in {"transfer", "transferChecked"}:
        return None
    info = parsed["info"]
    return (
        info["source"],
        info["destination"],
        int(info.get("amount", info.get("tokenAmount", {}).get("amount", 0))),
        info.get("mint"),
    )


def opaque_movement(ix, account):
    if ix.get("programId") not in TOKEN_PROGRAMS or transfer(ix):
        return False
    parsed = ix.get("parsed") or {}
    if parsed.get("type") in {
        "initializeImmutableOwner",
        "initializeAccount",
        "initializeAccount2",
        "initializeAccount3",
        "getAccountDataSize",
        "closeAccount",
        "approve",
        "revoke",
    }:
        return False
    info = parsed.get("info", {})
    return account in ix.get("accounts", []) or account in [
        v for v in info.values() if isinstance(v, str)
    ]


def retained(rows, start, vault, mint, seed, ending):
    # Of the first deposit, how much must / could remain when fungible units mix?
    low = high = total = seed
    for _, ix in rows[start + 1 :]:
        if opaque_movement(ix, vault):
            return None
        leg = transfer(ix)
        if not leg or leg[0] == leg[1]:
            continue
        src, dst, amount, asset = leg
        if vault not in (src, dst):
            continue
        if asset and asset != mint:
            return None
        if dst == vault:
            total += amount
        else:
            if amount > total:
                return None
            total -= amount
            low = max(0, low - amount)
            high = min(high, total)
    return [low, high] if total == ending else None


METEORA = "cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG"
METEORA_AUTHORITY = "HLnpSz9h2S4hiLQ43rnSD9XkcUThA7B8hQMKmDaiTLcC"
REMOVE = {
    bytes([80, 85, 209, 72, 24, 206, 177, 108]),
    bytes([10, 51, 61, 35, 112, 105, 24, 85]),
}
LIQUIDITY_EVENT = bytes.fromhex("e445a52e51cb9a1d") + bytes(
    [197, 171, 78, 127, 224, 211, 87, 13]
)


def withdrawal(tx, rows, report):
    candidates = [
        i
        for i, (_, ix) in enumerate(rows)
        if (ix.get("programId") == AMM and discriminator(ix) == WITHDRAW)
        or (ix.get("programId") == METEORA and discriminator(ix) in REMOVE)
    ]
    if not report["success"] or len(candidates) != 1:
        return report
    n = candidates[0]
    ix = rows[n][1]
    accounts = ix.get("accounts", [])
    meteora = ix["programId"] == METEORA
    if len(accounts) < (15 if meteora else 11):
        return report
    if meteora:
        pool, position = accounts[1:3]
        if accounts[0] != METEORA_AUTHORITY or accounts[14] != METEORA:
            return report
        mints, vaults, destinations = accounts[7:9], accounts[5:7], accounts[3:5]
        owner = METEORA_AUTHORITY
    else:
        pool = owner = accounts[0]
        mints, vaults, destinations = accounts[3:5], accounts[9:11], accounts[6:8]
    before = token_balances(tx, "pre")
    legs = []
    for mint, vault, dest in zip(mints, vaults, destinations):
        balance = before.get(vault, {})
        if balance.get("owner") != owner or balance.get("mint") != mint:
            return report
        moved = [transfer(rows[i][1]) for i in children(rows, n)]
        matching = [
            x for x in moved if x and x[:2] == (vault, dest) and x[3] in (None, mint)
        ]
        if len(matching) != 1 or matching[0][2] <= 0:
            return report
        legs.append(
            {
                "mint": mint,
                "vault": vault,
                "recipient": dest,
                "amount": str(matching[0][2]),
                "decimals": balance["uiTokenAmount"]["decimals"],
            }
        )
    if meteora:
        # Anchor event-CPI layout: discriminator, pool, position, owner, two u64 amounts.
        matching_events = []
        for j in children(rows, n):
            child = rows[j][1]
            if child.get("programId") != METEORA:
                continue
            raw = decode58(child.get("data", ""))
            if raw.startswith(LIQUIDITY_EVENT) and len(raw) >= 128:
                matching_events.append(raw)
        if len(matching_events) != 1:
            return report
        event = matching_events[0]
        amounts = [
            int.from_bytes(event[offset : offset + 8], "little")
            for offset in (112, 120)
        ]
        if (
            event[16:48] != decode58(pool)
            or event[48:80] != decode58(position)
            or amounts != [int(x["amount"]) for x in legs]
        ):
            return report
    base, quote = reversed(mints) if mints[0] == SOL else mints
    protocol = "Meteora DAMM v2" if meteora else "PumpSwap"
    return {
        **report,
        "outcome": "withdrawal",
        "pool": pool,
        "mint": base,
        "quote_mint": quote,
        "withdrawn": legs,
        "protocol": protocol,
        "reason": f"Finalized {protocol} withdrawal paid both assets out of the pool vaults",
    }


def inspect(tx):
    meta = tx["meta"]
    rows = flatten(tx)
    found = [
        (i, ix, discriminator(ix))
        for i, (_, ix) in enumerate(rows)
        if ix.get("programId") == PUMP and discriminator(ix) in (MIGRATE, MIGRATE_V2)
    ]
    report = {
        "signature": tx["transaction"]["signatures"][0],
        "slot": tx["slot"],
        "t": iso(tx["blockTime"]),
        "outcome": "unsupported",
        "success": meta["err"] is None,
        "attempt": bool(found),
        "new_pool": False,
        "pool": None,
        "curve": None,
        "mint": None,
        "quote_mint": None,
        "base": None,
        "quote": None,
        "reason": "No supported Pump migration instruction was decoded",
    }
    if not found:
        return withdrawal(tx, rows, report)
    if len(found) != 1:
        return {
            **report,
            "reason": "Multiple migration instructions need separate attribution",
        }
    i, ix, code = found[0]
    a = ix.get("accounts", [])
    if len(a) < 19:
        return {**report, "reason": "Incomplete protocol account list"}
    if code == MIGRATE:
        mint, quote, curve, source, pool, bridge, base_vault, quote_vault = (
            a[2],
            a[14],
            a[3],
            a[4],
            a[9],
            a[11],
            a[17],
            a[18],
        )
    else:
        mint, quote, curve, source, pool, bridge, base_vault, quote_vault = (
            a[2],
            a[3],
            a[4],
            a[5],
            a[10],
            a[12],
            a[17],
            a[18],
        )
    report.update(pool=pool, curve=curve, mint=mint, quote_mint=quote)
    keys = [k["pubkey"] for k in tx["transaction"]["message"]["accountKeys"]]
    if (
        quote == SOL
        and curve in keys
        and meta.get("preBalances")
        and meta.get("postBalances")
    ):
        idx = keys.index(curve)
        report["curve_lamports"] = [
            str(meta["preBalances"][idx]),
            str(meta["postBalances"][idx]),
        ]
    if not report["success"]:
        return {
            **report,
            "outcome": "failed",
            "reason": "The finalized transaction failed",
        }
    creations = [
        n
        for n in children(rows, i)
        if rows[n][1].get("programId") == AMM and discriminator(rows[n][1]) == CREATE
    ]
    if not creations:
        logged = any(
            "bonding curve already migrated" in log_line.lower()
            for log_line in meta.get("logMessages") or []
        )
        return {
            **report,
            "outcome": "already_migrated" if logged else "incomplete",
            "reason": "The curve was already migrated. This call created no new pool"
            if logged
            else "A matching pool creation could not be established",
        }
    if len(creations) != 1:
        return {**report, "reason": "Ambiguous pool creation"}
    n = creations[0]
    ca = rows[n][1].get("accounts", [])
    if len(ca) < 11 or (ca[0], ca[3], ca[4], ca[6], ca[9], ca[10]) != (
        pool,
        mint,
        quote,
        bridge,
        base_vault,
        quote_vault,
    ):
        return {**report, "reason": "Creation accounts do not match the migration"}
    pre = token_balances(tx, "pre")
    post = token_balances(tx, "post")
    if not meta.get("preBalances") or meta["preBalances"][keys.index(pool)] != 0:
        return {
            **report,
            "reason": "Pool did not have a verified empty starting account",
        }
    report.update(
        new_pool=True,
        outcome="created",
        reason="This finalized migration created the pool reported in its receipt",
    )
    # Limit the base-source assertion to a clean bridge with only one inflow and one outflow.
    legs = [(j, transfer(v)) for j, (_, v) in enumerate(rows)]
    bridge_legs = [(j, leg) for j, leg in legs if leg and bridge in leg[:2]]
    scoped = set(children(rows, i))
    for label, vault, asset, staging in (
        ("base", base_vault, mint, bridge),
        ("quote", quote_vault, quote, ca[7]),
    ):
        b = post.get(vault)
        if (
            not b
            or b.get("owner") != pool
            or b["mint"] != asset
            or vault in pre
            or meta["preBalances"][keys.index(vault)] != 0
        ):
            continue
        credits = [
            (j, leg)
            for j, leg in legs
            if leg
            and j in children(rows, n)
            and leg[:2] == (staging, vault)
            and leg[3] in (None, asset)
        ]
        if len(credits) != 1:
            continue
        j, leg = credits[0]
        seed = leg[2]
        if seed <= 0 or any(l0 and vault in l0[:2] for k, l0 in legs if k < j):
            continue
        ending = int(b["uiTokenAmount"]["amount"])
        bounds = retained(rows, j, vault, asset, seed, ending)
        if bounds is None:
            continue
        report[label] = {
            "mint": asset,
            "vault": vault,
            "initial": str(seed),
            "ending": str(ending),
            "lower": str(bounds[0]),
            "upper": str(bounds[1]),
            "decimals": b["uiTokenAmount"]["decimals"],
        }
        if label == "base":
            origin = pre.get(source, {})
            clean = (
                len(bridge_legs) == 2
                and bridge_legs[0][0] in scoped
                and bridge_legs[0][0] < j
                and bridge_legs[0][1][:3] == (source, bridge, seed)
                and bridge_legs[1][0] == j
                and origin.get("mint") == asset
                and origin.get("owner") == curve
                and bridge not in pre
                and meta["preBalances"][keys.index(bridge)] == 0
                and not any(opaque_movement(v, bridge) for _, v in rows)
            )
            report[label]["from_curve"] = clean
    return report
