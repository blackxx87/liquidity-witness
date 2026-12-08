"""Group saved observation windows by the finalized transaction on the observed pool."""

import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from .sources import SOL, SourceError, address, stamp

EVIDENCE = Path(__file__).resolve().parent.parent / "evidence"


def sol_leg(receipt):
    return next(
        (leg for leg in receipt.get("withdrawn", []) if leg["mint"] == SOL), None
    )


def closing_balance(raw, receipt):
    """Read the post-transaction balance of the exact wrapped SOL vault, if present."""
    leg = sol_leg(receipt)
    if not leg or raw.get("transaction", {}).get("signatures", [])[:1] != [
        receipt["signature"]
    ]:
        return None
    keys = raw["transaction"]["message"]["accountKeys"]
    matches = []
    for row in raw["meta"].get("postTokenBalances") or []:
        if not isinstance(row, dict):
            return None
        index = row.get("accountIndex")
        if type(index) is not int or not 0 <= index < len(keys):
            continue
        key = keys[index]
        if (key.get("pubkey") if isinstance(key, dict) else key) == leg["vault"]:
            matches.append(row)
    if len(matches) != 1 or matches[0].get("mint") != SOL:
        return None
    units = matches[0].get("uiTokenAmount") or {}
    if not isinstance(units, dict):
        return None
    amount = units.get("amount")
    if (
        units.get("decimals") == leg["decimals"] == 9
        and isinstance(amount, str)
        and amount.isascii()
        and amount.isdecimal()
    ):
        return {"vault": leg["vault"], "amount": amount}
    return None


@lru_cache(maxsize=1)
def captured_audits():
    records = json.loads((EVIDENCE / "field-incidents.json").read_text())
    audits = {}
    for record in records.values():
        if "window_audit" in record:
            a, b = record["samples"][-2:]
            audits[(b["pool"], stamp(a["t"]), stamp(b["t"]))] = record["window_audit"]
    return audits


def captured_balance(receipt):
    try:
        sig = address(receipt["signature"], 64)
    except SourceError:
        return None
    path = EVIDENCE / "transactions" / (sig + ".json")
    if path.is_file():
        return closing_balance(json.loads(path.read_text()), receipt)
    return None


def pool_receipts(row):
    pool = row["observation"]["pool"]
    receipts, balances = {}, {}
    attempts = [*row.get("previous_investigations", []), row.get("investigation", {})]
    for attempt in attempts:
        for r in attempt.get("receipts", []):
            withdrawal = r.get("outcome") == "withdrawal" and r.get("pool") == pool
            migration = (
                r.get("new_pool")
                and r.get("curve") == pool
                and (r.get("base") or {}).get("from_curve")
            )
            if r.get("success") and (withdrawal or migration):
                receipts[r["signature"]] = r
        balances.update(attempt.get("closing_balances", {}))
    return receipts, balances


def window_evidence(row, receipt, count):
    a, b = row["previous"]["t"], row["observation"]["t"]
    start, end = stamp(a), stamp(b)
    scan = row.get("investigation", {})
    window = {
        "start": a,
        "end": b,
        "duration": round(end - start),
        "reason": scan.get("reason") or row.get("reason", ""),
        "examined": scan.get("receipts_examined"),
        "attempts": 1 + len(row.get("previous_investigations", [])),
        "partial": any(
            scan.get(k)
            for k in (
                "temporary",
                "history_limited",
                "receipt_limit_reached",
                "missing_receipts",
                "source_error",
            )
        ),
        "receipt_count": count,
        "timing": "unresolved",
        "before_usd": row["previous"].get("usd"),
        "after_usd": row["observation"].get("usd"),
    }
    if receipt:
        t = stamp(receipt["t"])
        if t == start:
            timing = "at_start"
        elif t < start:
            timing = "before"
        elif t > end:
            timing = "after"
        else:
            timing = "inside"
        window["timing"] = timing
        window["offset_seconds"] = round(t - (end if t > end else start))
    audit = captured_audits().get((row["observation"]["pool"], start, end))
    if audit:
        window["audit"] = audit
    return window


def sol_units(amount):
    value = format(Decimal(amount).scaleb(-9), "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def summarize(episode, balance):
    receipt, windows = episode["receipt"], episode["windows"]
    if not receipt:
        return "Cause remains open", windows[0]["reason"]
    if receipt["outcome"] != "withdrawal":
        return (
            "Verified migration to a new pool",
            "The transaction traces tokens from the source curve to the destination pool.",
        )
    leg = sol_leg(receipt)
    if any(w["timing"] == "inside" for w in windows):
        title = "Verified withdrawal"
        if leg and leg["decimals"] == 9:
            title += " of " + sol_units(leg["amount"]) + " wrapped SOL"
        details = []
        if leg and leg["decimals"] == 9:
            balance = balance or captured_balance(receipt)
            if balance and balance["vault"] == leg["vault"]:
                details.append(
                    sol_units(balance["amount"])
                    + " SOL remained in the wrapped SOL vault after the transaction."
                )
        if len(windows) > 1:
            inside = sum(w["timing"] == "inside" for w in windows)
            details.append(
                f"The withdrawal falls inside {inside} of the {len(windows)} linked windows."
            )
        elif not details:
            details.append("The withdrawal falls inside the observed interval.")
        if any(w["receipt_count"] > 1 for w in windows):
            details.append(
                "Additional verified transactions share an observation window."
            )
        return title, " ".join(details)
    w = windows[0]
    if len(windows) > 1:
        detail = "The verified withdrawal falls outside every linked interval."
    elif w["timing"] == "before":
        detail = f"The verified withdrawal preceded this window by {abs(w['offset_seconds'])} seconds."
    elif w["timing"] == "at_start":
        detail = "The withdrawal has the same timestamp as the first reading."
    else:
        detail = "The verified withdrawal followed the last reading."
    if len(windows) == 1 and "audit" in w:
        n = w["audit"]["swaps"]
        detail += f" Finalized pool history shows {n} swap{'s' if n != 1 else ''} inside the window."
    return "Cause remains open", detail


def group_episodes(rows, *, limit=None, focus=None):
    groups, funds = {}, {}
    for row in rows:
        current = row["observation"]
        receipts, balances = pool_receipts(row)
        for sig, receipt in (receipts or {None: None}).items():
            window = window_evidence(row, receipt, len(receipts))
            span = (stamp(window["start"]), stamp(window["end"]))
            key = (current["pool"], sig or span)
            if key not in groups:
                groups[key] = {
                    "pool": current["pool"],
                    "name": current.get("name") or current["pool"],
                    "signature": sig,
                    "receipt": receipt,
                    "windows": {},
                }
            groups[key]["windows"][span] = window
            if sig in balances:
                funds[key] = balances[sig]
    selected = [
        (key, e) for key, e in groups.items() if focus is None or focus in e["windows"]
    ]
    selected.sort(
        key=lambda pair: max(end for _, end in pair[1]["windows"]), reverse=True
    )
    results = []
    for key, episode in selected[:limit]:
        episode["windows"] = [
            w
            for _, w in sorted(
                episode["windows"].items(), key=lambda x: x[0][1], reverse=True
            )
        ]
        episode["headline"], episode["detail"] = summarize(episode, funds.get(key))
        results.append(episode)
    return results
