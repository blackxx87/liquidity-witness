"""Live investigations and local, transactionally ordered pool observations."""

import json
import time
from contextlib import contextmanager
from .workspace import visitor_workspace
from decimal import Decimal as D

from .chain import inspect
from .episodes import group_episodes
from .search import MULTIPLE_WITHDRAWALS, investigate_window
from .ledger import LedgerIndex, ReadBudget
from .engine import evaluate, market_signal, replay_series, settings, stamp
from .sources import (
    MARKET_CREDIT,
    SourceError,
    TemporarySourceError,
    address,
    money,
    pool,
    related_pools,
    rpc,
    sample,
    sol_price,
    transaction,
)


class SampleUnavailable(TemporarySourceError):
    """The market read failed before an observation was saved."""


@contextmanager
def connect():
    with visitor_workspace.get().connection() as c, c:
        # Commit schema initialization and the caller's operation together.
        c.execute("BEGIN IMMEDIATE")
        c.execute(
            "CREATE TABLE IF NOT EXISTS samples(pool TEXT,t TEXT,data TEXT,PRIMARY KEY(pool,t))"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS incidents(pool TEXT,t TEXT,data TEXT,PRIMARY KEY(pool,t))"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS investigation_jobs(pool TEXT,t TEXT,tries INTEGER NOT NULL,due REAL NOT NULL,PRIMARY KEY(pool,t))"
        )
        yield c


def observe(pool_id, values):
    cfg = settings(values)
    try:
        fresh = sample(address(pool_id))
    except TemporarySourceError as exc:
        raise SampleUnavailable(str(exc), exc.retry_after) from exc
    with connect() as c:
        c.execute(
            "INSERT OR IGNORE INTO samples VALUES(?,?,?)",
            (pool_id, fresh["t"], json.dumps(fresh)),
        )
        latest = c.execute(
            "SELECT data FROM samples WHERE pool=? ORDER BY t DESC LIMIT 2", (pool_id,)
        ).fetchall()
    current = json.loads(latest[0][0])
    result = {
        "config": cfg,
        "observation": current,
        "previous": None,
        "signal": None,
        "action": "baseline",
        "reason": "First observation saved. Sample again after the market feed updates.",
    }
    if len(latest) < 2:
        return result
    previous = json.loads(latest[1][0])
    result["previous"] = previous
    if D(previous["usd"]) == 0:
        return {
            **result,
            "action": "observe",
            "reason": "Previous reserves were zero. A percentage drop is undefined.",
        }
    signal = market_signal(previous, current, cfg)
    result.update(
        signal=signal,
        action="review" if signal["active"] else "observe",
        reason="Reserve movement crossed both thresholds"
        if signal["active"]
        else "Reserve movement is below the configured thresholds",
    )
    if not signal["active"]:
        return result
    # The venue's creation time is decisive for an alleged opening inside this window.
    # No inference about the cause of the drop follows merely from an older pool.
    result["investigation"] = investigate(previous, current)
    result["reason"] = result["investigation"]["reason"]
    with connect() as c:
        inserted = c.execute(
            "INSERT OR IGNORE INTO incidents VALUES(?,?,?)",
            (pool_id, current["t"], json.dumps(result)),
        )
        if inserted.rowcount and result["investigation"].get("temporary"):
            c.execute(
                "INSERT OR IGNORE INTO investigation_jobs VALUES (?,?,0,?)",
                (
                    pool_id,
                    current["t"],
                    time.time()
                    + max(45, result["investigation"].get("retry_after", 0)),
                ),
            )
        return json.loads(
            c.execute(
                "SELECT data FROM incidents WHERE pool=? AND t=?",
                (pool_id, current["t"]),
            ).fetchone()[0]
        )


def resume_due(*, before_retry=None):
    """Claim one due investigation, preserving the original window within this session."""
    now = time.time()
    with connect() as c:
        row = c.execute(
            "SELECT j.pool,j.t,j.tries,i.data FROM investigation_jobs j JOIN incidents i ON i.pool=j.pool AND i.t=j.t WHERE j.due<=? ORDER BY j.due LIMIT 1",
            (now,),
        ).fetchone()
        if not row:
            return
        if before_retry is not None:
            before_retry()
        pool_id, t, tries, data = row
        # A terminated process releases this lease without consuming a completed attempt.
        lease = now + 300
        c.execute(
            "UPDATE investigation_jobs SET due=? WHERE pool=? AND t=?",
            (lease, pool_id, t),
        )
    result = json.loads(data)
    updated = investigate(result["previous"], result["observation"])
    prior = result["investigation"]
    if prior.get("status") == "withdrawal_in_window" and prior.get("receipts"):
        if updated["status"] in ("unresolved", "withdrawal_before_window"):
            updated.update(
                status=prior["status"],
                receipts=prior["receipts"],
                reason=prior["reason"],
            )
        elif updated["status"] == "withdrawal_in_window":
            by_signature = {
                r["signature"]: r for r in prior["receipts"] + updated["receipts"]
            }
            updated["receipts"] = list(by_signature.values())
            if len(by_signature) > 1:
                updated["reason"] = MULTIPLE_WITHDRAWALS
    attempts = result.setdefault("previous_investigations", [])
    attempts.append(result["investigation"])
    result.update(investigation=updated, reason=updated["reason"])
    with connect() as c:
        owner = c.execute(
            "SELECT due FROM investigation_jobs WHERE pool=? AND t=?", (pool_id, t)
        ).fetchone()
        if not owner or owner[0] != lease:
            return
        c.execute(
            "UPDATE incidents SET data=? WHERE pool=? AND t=?",
            (json.dumps(result), pool_id, t),
        )
        if updated.get("temporary") and tries + 1 < 2:
            c.execute(
                "UPDATE investigation_jobs SET due=?,tries=? WHERE pool=? AND t=?",
                (
                    time.time() + max(90, updated.get("retry_after", 0)),
                    tries + 1,
                    pool_id,
                    t,
                ),
            )
        else:
            c.execute(
                "DELETE FROM investigation_jobs WHERE pool=? AND t=?", (pool_id, t)
            )


def history(pool_id):
    with connect() as c:
        rows = c.execute(
            "SELECT data FROM incidents WHERE pool=? ORDER BY t DESC LIMIT 10",
            (address(pool_id),),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def saved_episodes(pool_id, *, focus=None):
    with connect() as c:
        rows = c.execute(
            "SELECT data FROM incidents WHERE pool=? ORDER BY t DESC",
            (address(pool_id),),
        ).fetchall()
    return group_episodes(
        (json.loads(row[0]) for row in rows),
        limit=10 if focus is None else None,
        focus=focus,
    )


def investigate(
    previous, current, *, rpc_read=None, venue_read=None, receipt_read=None, budget=None
):
    budget = budget or ReadBudget()
    ledger = LedgerIndex(
        lambda method, params: budget.read("Solana", rpc_read or rpc, method, params)
    )

    def venues(mint):
        return budget.read(
            "CoinGecko",
            venue_read or related_pools,
            mint,
            optional=current.get("dex") in ("pump-fun", "pumpswap", "meteora-damm-v2"),
        )

    def receipt(signature):
        return budget.read("Solana", receipt_read or transaction, signature)

    result = investigate_window(
        previous,
        current,
        venues,
        None,
        receipt,
        window_index=ledger.window,
        prioritize=ledger.prioritize_debits,
    )
    if result.get("source"):
        result["attribution"] = MARKET_CREDIT.copy()
    result.update(
        calls=budget.calls,
        retries=budget.retries,
        history_limited=ledger.truncated,
        blocks_screened=ledger.screened_slots,
    )
    if ledger.notes:
        result["index_notes"] = ledger.notes
    if result["status"] == "unresolved" and budget.retry_after:
        result.update(temporary=True, retry_after=budget.retry_after)
    return result


def inspect_live(signature, values=None):
    r = inspect(transaction(address(signature, 64)))
    return enrich(r, settings(values or {}))


def enrich(r, cfg):
    result = {"receipt": r, "market": None, "benchmark": None, "warnings": []}
    if r["pool"]:
        try:
            market = pool(r["pool"])
            if market["mint"] == r["mint"] and market["quote_mint"] == r["quote_mint"]:
                result["market"] = market
            else:
                result["warnings"].append(
                    "Pool identity does not match the instruction accounts"
                )
        except (SourceError, KeyError, TypeError) as exc:
            result["warnings"].append("Market lookup unavailable: " + str(exc))
    try:
        result["benchmark"] = sol_price()
    except (SourceError, KeyError, TypeError) as exc:
        result["warnings"].append("Current SOL reference unavailable: " + str(exc))
    case = {"pool": r["pool"], "mint": r["mint"], "kind": "opening"}
    result["finding"] = evaluate(case, r, cfg, "proof")
    result["comparison"] = evaluate(case, r, cfg, cfg["rule"])
    result["coverage_floor"] = cfg["floor"]
    return result


def compare_own(pool_id, signature, values):
    cfg = settings(values)
    address(pool_id)
    with connect() as c:
        rows = c.execute(
            "SELECT data FROM samples WHERE pool=? ORDER BY t DESC LIMIT 2", (pool_id,)
        ).fetchall()
    if len(rows) != 2:
        raise SourceError(
            "Capture two observations of this pool before attaching a receipt"
        )
    samples = [json.loads(row[0]) for row in reversed(rows)]
    signal = market_signal(*samples, cfg)
    r = inspect(transaction(address(signature, 64)))
    case = {
        "kind": "market",
        "pool": pool_id,
        "mint": samples[0]["mint"],
        "samples": samples,
    }
    receipt_window = assess_receipt_window(samples, r)
    return {
        "signal": signal,
        "thresholds": {"drop": cfg["drop"], "material": cfg["material"]},
        "receipt_window": receipt_window,
        "attribution": MARKET_CREDIT.copy(),
        "receipt": r,
        "decisions": {m: evaluate(case, r, cfg, m) for m in (cfg["rule"], "proof")}
        if signal["active"]
        else {},
        "action": "review" if signal["active"] else "quiet",
    }


def assess_receipt_window(samples, receipt):
    """Compare receipt time and identity with a reserve window, without claiming cause."""
    start, end = samples
    receipt_time = stamp(receipt["t"])
    start_time, end_time = stamp(start["t"]), stamp(end["t"])
    inside_window = start_time < receipt_time <= end_time
    pool_match = receipt.get("pool") == end["pool"]
    mint_match = receipt.get("mint") == end["mint"]
    identity_known = receipt.get("pool") is not None and receipt.get("mint") is not None

    reasons = []
    if receipt_time <= start_time:
        reasons.append("The receipt predates the observation window.")
    elif receipt_time > end_time:
        reasons.append("The receipt occurred after the observation window.")
    if not identity_known:
        reasons.append("The receipt does not identify a pool and token that can be compared.")
    else:
        if not pool_match:
            reasons.append("The receipt belongs to a different pool.")
        if not mint_match:
            reasons.append("The receipt concerns a different token.")
    if not receipt.get("success"):
        reasons.append("The transaction did not complete successfully.")

    if not inside_window:
        status = "outside_window"
    elif not identity_known:
        status = "identity_unverified"
    elif not (pool_match and mint_match):
        status = "different_identity"
    elif not receipt.get("success"):
        status = "failed_transaction"
    elif receipt.get("outcome") == "withdrawal":
        status = "verified_withdrawal_in_window"
        reasons.append(
            "A verified withdrawal matches this pool and token inside the window; "
            "it supports review but does not by itself explain the full aggregate reserve change."
        )
    else:
        status = "matching_receipt_in_window"
        reasons.append(
            "Pool, token, and timing match; this receipt alone does not establish the cause "
            "of an aggregate reserve change."
        )

    return {
        "status": status,
        "inside_window": inside_window,
        "pool_match": pool_match,
        "mint_match": mint_match,
        "window_start": start["t"],
        "window_end": end["t"],
        "reasons": reasons,
    }


def import_watch(rows, values):
    if not isinstance(rows, list) or not 2 <= len(rows) <= 20:
        raise ValueError("Import 2–20 consecutive observations")
    normalized = []
    for row in rows:
        token = address(row["mint"])
        venue = address(row["pool"])
        dt = row["t"]
        bench = row["sol"]
        stamp(dt)
        stamp(bench["t"])
        normalized.append(
            {
                "pool": venue,
                "mint": token,
                "name": str(row["name"])[:100],
                "usd": money(row["usd"]),
                "t": dt,
                "url": "",
                "sol": {
                    "usd": money(bench["usd"]),
                    "t": bench["t"],
                    "url": "",
                },
            }
        )
    result = replay_series(normalized, settings(values))
    if all(row.get("origin") == "Synthetic market inputs" for row in rows):
        result["origin"] = "Imported synthetic scenario"
    return result
