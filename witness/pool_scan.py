"""Locate a pool vault movement before checking its receipt and historical USD value."""

import json
from decimal import Decimal
from time import monotonic

from . import sources
from .chain import inspect
from .engine import ROOT, settings
from .episodes import sol_leg
from .ledger import LedgerIndex, ReadBudget, pool_layout
from .withdrawal import cached_benchmark_at

CASE_POOLS = {
    "spx6900": "27q5HPiJ9nLpFvDUmfj9bVLmhwcZuCb2uMmR8xRLi9T3",
    "laura": "E1buNqqZjjTajVS5GZ95LwgeKWBnRfHaoux7V77kaqCu",
}
PAGE, LIMIT = 128, 16
UNITS = Decimal(10) ** 9
SOURCE_FAILURES = (
    sources.SourceError,
    OSError,
    TypeError,
    KeyError,
    IndexError,
    ValueError,
    ArithmeticError,
)


def captured_inputs(case, pool):
    archive = json.loads((ROOT / "evidence/indexed-windows.json").read_text())[case]
    account, pages = None, []
    for query, result in archive["rpc"].items():
        method, args = json.loads(query)
        if args[0] != pool:
            continue
        if method == "getAccountInfo":
            account = result["value"]
        elif method == "getSignaturesForAddress" and result:
            pages.append(result)
    if not account or not pages:
        raise sources.SourceError(
            "Captured pool account or signature history unavailable"
        )
    rows = {row["signature"]: row for page in pages for row in page}
    history = sorted(rows.values(), key=lambda row: row["slot"], reverse=True)

    def fetch(signature):
        return json.loads(
            (
                ROOT
                / "evidence/transactions"
                / (sources.address(signature, 64) + ".json")
            ).read_text()
        )

    return account, history, fetch


def balance(rows, index):
    matches = [v for v in rows if v["accountIndex"] == index]
    if len(matches) != 1 or matches[0]["mint"] != sources.SOL:
        raise sources.SourceError("Wrapped SOL vault balance missing or ambiguous")
    value = matches[0]["uiTokenAmount"]
    atoms = value["amount"]
    if (
        value["decimals"] != 9
        or not isinstance(atoms, str)
        or not atoms.isascii()
        or not atoms.isdecimal()
    ):
        raise sources.SourceError("Invalid wrapped SOL amount")
    return int(atoms)


def movement(tx, row, pool, vault):
    if (
        tx["transaction"]["signatures"][0] != row["signature"]
        or tx["slot"] != row["slot"]
        or tx["blockTime"] != row["blockTime"]
        or tx["meta"]["err"] is not None
    ):
        raise sources.SourceError("Finalized receipt differs from the pool index")
    keys = [
        k["pubkey"] if isinstance(k, dict) else k
        for k in tx["transaction"]["message"]["accountKeys"]
    ]
    if pool not in keys:
        raise sources.SourceError("Pool missing from indexed receipt")
    if vault not in keys:
        return None
    idx = keys.index(vault)
    before = balance(tx["meta"]["preTokenBalances"], idx)
    after = balance(tx["meta"]["postTokenBalances"], idx)
    if before <= after:
        return None
    receipt = inspect(tx)
    leg = sol_leg(receipt)
    verified = (
        receipt.get("outcome") == "withdrawal"
        and receipt.get("pool") == pool
        and leg is not None
        and leg["vault"] == vault
    )
    return {
        "signature": row["signature"],
        "slot": row["slot"],
        "t": sources.iso(row["blockTime"]),
        "before": str(Decimal(before) / UNITS),
        "after": str(Decimal(after) / UNITS),
        "debit": str(Decimal(before - after) / UNITS),
        "withdrawn": str(Decimal(leg["amount"]) / UNITS) if verified else None,
    }


def investigate_pool(
    account,
    history,
    fetch,
    pool,
    threshold,
    *,
    as_of=None,
    window_limit=LIMIT,
    price=cached_benchmark_at,
    clock=monotonic,
):
    result = {
        "pool": pool,
        "threshold": threshold,
        "state": "incomplete",
        "priority": "Undetermined",
        "selected": None,
        "earlier": None,
        "benchmark": None,
        "usd": None,
        "warnings": [],
        "coverage": {
            "indexed": 0,
            "window": 0,
            "checked": 0,
            "context_checked": 0,
            "complete": False,
        },
    }
    layout = pool_layout(account)
    if not layout or layout["mints"].count(sources.SOL) != 1:
        result["state"] = "unsupported"
        return result
    vault = layout["vaults"][layout["mints"].index(sources.SOL)]
    result["vault"] = vault
    if not isinstance(history, list):
        raise sources.SourceError("Invalid signature index")
    latest = None
    seen, rows = set(), []
    for row in history:
        if (
            not isinstance(row, dict)
            or type(row.get("slot")) is not int
            or "err" not in row
        ):
            raise sources.SourceError("Incomplete pool index")
        signature = sources.address(row["signature"], 64)
        if row["err"] is not None or signature in seen:
            continue
        if type(row.get("blockTime")) is not int:
            raise sources.SourceError("Missing finalized timestamp")
        rows.append(row)
        seen.add(signature)
    coverage = result["coverage"]
    coverage["indexed"] = len(history)
    if not rows and as_of is None:
        result["state"] = "no_activity" if len(history) < PAGE else "incomplete"
        return result
    rows.sort(key=lambda row: (row["blockTime"], row["slot"]), reverse=True)
    end = as_of if as_of is not None else rows[0]["blockTime"]
    start = end - 60
    recent = [r for r in rows if start < r["blockTime"] <= end]
    previous = [r for r in rows if start - 120 < r["blockTime"] <= start]
    reaches = any(
        type(r.get("blockTime")) is int and r["blockTime"] <= start for r in history
    )
    coverage.update(start=sources.iso(start), end=sources.iso(end), window=len(recent))
    deadline = clock() + 40
    stopped = False

    def check(row, counter):
        nonlocal stopped
        if clock() >= deadline:
            stopped = True
            result["warnings"].append("The receipt search reached its time budget")
            return None
        try:
            item = movement(fetch(row["signature"]), row, pool, vault)
            coverage[counter] += 1
            return item
        except SOURCE_FAILURES as exc:
            message = (
                str(exc)
                if isinstance(exc, sources.SourceError)
                else "A receipt or its vault balances could not be verified"
            )
            if message not in result["warnings"]:
                result["warnings"].append(message)
            stopped = isinstance(exc, sources.TemporarySourceError)
            return None

    for row in recent[:window_limit]:
        item = check(row, "checked")
        if item and (
            latest is None or Decimal(item["debit"]) > Decimal(latest["debit"])
        ):
            latest = item
        if stopped:
            break
    coverage["complete"] = coverage["checked"] == len(recent) and (
        len(history) < PAGE or reaches
    )
    if not latest:
        if coverage["complete"]:
            result.update(state="quiet", priority="No debit observed")
        return result
    result.update(selected=latest, state="unattributed")
    if latest["withdrawn"] is not None:
        result["state"] = (
            "matched"
            if Decimal(latest["withdrawn"]) == Decimal(latest["debit"])
            else "partial_match"
        )
    elif not stopped:
        for row in previous[:LIMIT]:
            item = check(row, "context_checked")
            if item and item["withdrawn"] is not None and item["slot"] < latest["slot"]:
                result.update(earlier=item, state="earlier")
                break
            if stopped:
                break
    try:
        quote = price(int(sources.stamp(latest["t"])))
        value = Decimal(latest["debit"]) * Decimal(quote["usd"])
        result.update(
            benchmark=quote,
            usd=str(value),
            priority=(
                "Review threshold reached"
                if value >= threshold
                else "Below review threshold"
            ),
        )
    except SOURCE_FAILURES:
        result["warnings"].append(
            "Historical CoinGecko price unavailable. USD threshold undetermined"
        )
    return result


def scan_pool(options):
    case = options.get("case", "own")
    threshold = settings({"material": options.get("material", 1000)})["material"]
    if case not in (*CASE_POOLS, "own"):
        raise ValueError("Choose a supported pool investigation")
    pool = CASE_POOLS[case] if case != "own" else sources.address(options.get("pool"))
    end = options.get("end")
    as_of = int(sources.stamp(end)) if end else None
    if as_of is not None and (as_of < 0 or as_of > int(sources.stamp(sources.utc()))):
        raise ValueError("Choose a past UTC time")
    origin = (
        "Captured finalized RPC records"
        if case != "own"
        else "Live finalized Solana RPC"
    )
    try:
        if case in CASE_POOLS:
            account, history, fetch = captured_inputs(case, pool)
            upper = max(
                row["blockTime"] for row in history if type(row.get("blockTime")) is int
            )
            if as_of is not None and as_of > upper:
                raise sources.SourceError(
                    "Recorded example ends at " + sources.iso(upper)
                )
        else:
            account = sources.rpc(
                "getAccountInfo",
                [pool, {"encoding": "base64", "commitment": "finalized"}],
            )["value"]
            if account is None:
                raise sources.SourceError("Pool account unavailable on mainnet")
            params = {"limit": PAGE, "commitment": "finalized"}
            history = sources.rpc("getSignaturesForAddress", [pool, params])
            if (
                as_of is not None
                and len(history) == PAGE
                and (history[-1].get("blockTime") or 0) >= as_of
            ):
                budget = ReadBudget()
                index = LedgerIndex(
                    lambda method, args: budget.read(
                        "Solana", sources.rpc, method, args
                    )
                )
                anchor = index.time_cursor(as_of)
                if anchor:
                    history = budget.read(
                        "Solana",
                        sources.rpc,
                        "getSignaturesForAddress",
                        [pool, {**params, "before": anchor}],
                    )
            fetch = sources.transaction
        result = investigate_pool(
            account,
            history,
            fetch,
            pool,
            threshold,
            as_of=as_of,
            window_limit=512 if case in CASE_POOLS else LIMIT,
        )
    except SOURCE_FAILURES as exc:
        reason = (
            str(exc)
            if isinstance(exc, sources.SourceError)
            else "Source data unavailable or incomplete"
        )
        result = {
            "pool": pool,
            "state": "incomplete",
            "threshold": threshold,
            "priority": "Undetermined",
            "warnings": [reason],
            "selected": None,
            "coverage": {},
        }
    return {**result, "source": origin}
