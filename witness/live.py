"""Live investigations and local, transactionally ordered pool observations."""

import json
import os
import sqlite3
import sys
import time
from contextlib import contextmanager, closing
from contextvars import ContextVar
from decimal import Decimal as D
from pathlib import Path

from .chain import inspect
from .episodes import group_episodes
from .search import MULTIPLE_WITHDRAWALS, investigate_window
from .ledger import LedgerIndex, ReadBudget
from .engine import evaluate, market_signal, replay_series, settings, stamp
from .sources import (
    SourceError,
    address,
    money,
    pool,
    related_pools,
    rpc,
    sample,
    sol_price,
    transaction,
)


visitor_workspace = ContextVar("visitor_workspace", default=None)


def db_path():
    return (
        Path(os.environ.get("WITNESS_DATA_DIR", Path.home() / ".liquidity-witness"))
        / "observations.sqlite3"
    )


@contextmanager
def storage_guard(database):
    """Serialize macOS SQLite users across threads and processes on removable volumes."""
    if sys.platform != "darwin":
        yield
        return
    import fcntl

    # A stable companion file avoids depending on a removable filesystem's DB inode.
    # Closing the descriptor releases the lock, including after process termination.
    with database.with_suffix(".lock").open("ab") as guard:
        deadline = time.monotonic() + 8
        while True:
            try:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise sqlite3.OperationalError(
                        "Local watch storage is busy"
                    ) from None
                time.sleep(0.025)
        yield


@contextmanager
def database_connection():
    workspace = visitor_workspace.get()
    if workspace is not None:
        with workspace.connection() as database:
            yield database
        return
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with storage_guard(path), closing(sqlite3.connect(path, timeout=8)) as database:
        yield database


@contextmanager
def connect():
    with database_connection() as c, c:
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
    fresh = sample(address(pool_id))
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
    """Claim one due investigation, preserving its original evidence window across restarts."""
    if visitor_workspace.get() is None and not db_path().is_file():
        return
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
    return {
        "signal": signal,
        "receipt": r,
        "decisions": {m: evaluate(case, r, cfg, m) for m in (cfg["rule"], "proof")}
        if signal["active"]
        else {},
        "action": "review" if signal["active"] else "quiet",
    }


def flow_bounds(origin, other, deposit, route="mixed"):
    if (
        any(
            isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 10**12
            for v in (origin, other, deposit)
        )
        or deposit > origin + other
    ):
        raise ValueError(
            "Use non-negative whole units and a deposit within the available balance"
        )
    if route not in ("mixed", "source", "independent"):
        raise ValueError("Unknown funding route")
    lo = max(0, deposit - other)
    hi = min(origin, deposit)
    if route == "source":
        if deposit > origin:
            raise ValueError("The source account cannot fund this transfer")
        lo = hi = deposit
    if route == "independent":
        if deposit > other:
            raise ValueError("The independent account cannot fund this transfer")
        lo = hi = 0
    return {
        "origin": origin,
        "other": other,
        "deposit": deposit,
        "minimum": lo,
        "maximum": hi,
        "unexplained_min": origin - hi,
        "unexplained_max": origin - lo,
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
