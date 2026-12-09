"""Locate a pool vault movement before checking its receipt and historical USD value."""

import json
import secrets
from math import ceil
from threading import Lock
from decimal import Decimal
from time import monotonic

from . import field_cases, sources
from .chain import inspect
from .engine import ROOT, settings
from .episodes import sol_leg
from .ledger import LedgerIndex, ReadBudget, pool_layout
from .withdrawal import cached_benchmark_at
from .workspace import visitor_workspace
from .visitors import DemoError

CASE_POOLS = {
    "spx6900": "27q5HPiJ9nLpFvDUmfj9bVLmhwcZuCb2uMmR8xRLi9T3",
    "laura": "E1buNqqZjjTajVS5GZ95LwgeKWBnRfHaoux7V77kaqCu",
    **{name: info["pool"] for name, info in field_cases.FIELD_CASES.items()},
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
    if case in field_cases.FIELD_CASES:
        return field_cases.load_window(case)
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
        "before": format(Decimal(before) / UNITS, "f"),
        "after": format(Decimal(after) / UNITS, "f"),
        "debit": format(Decimal(before - after) / UNITS, "f"),
        "withdrawn": str(Decimal(leg["amount"]) / UNITS) if verified else None,
    }


class PinnedWindow:
    """Keep compact verified movements and the original index in one visitor's workspace."""

    def __init__(self, account, history, pool, threshold, end):
        self.account = account
        self.history = list(history)
        self.pool = pool
        self.threshold = threshold
        self.end = end
        self.identifier = secrets.token_urlsafe(18)
        self.lock = Lock()
        self.next_read = 0
        self.movements = {}
        self.invalid = {}
        self.index_exhausted = len(history) < PAGE
        self.extend_on_resume = False
        self.finished = None

    def extend_index(self):
        cursor = self.history[-1]["signature"]
        page = sources.rpc("getSignaturesForAddress", [self.pool, {
            "limit": PAGE, "commitment": "finalized", "before": cursor}])
        if not isinstance(page, list):
            raise sources.SourceError("The next finalized index page was unavailable")
        seen = {r["signature"] for r in self.history}
        additional = [row for row in page if row["signature"] not in seen]
        if page and not additional:
            raise sources.SourceError("The source did not advance its index cursor")
        self.history.extend(additional)
        self.index_exhausted = len(page) < PAGE
        self.extend_on_resume = False

    def run(self):
        with self.lock:
            if self.finished is not None:
                return self.finished
            wait = ceil(self.next_read - monotonic())
            if wait > 0:
                raise DemoError(429, f"Retry this window in {wait} seconds.", wait)
            if self.extend_on_resume:
                try:
                    self.extend_index()
                except SOURCE_FAILURES as exc:
                    delay = max(10, getattr(exc, "retry_after", 0))
                    self.next_read = monotonic() + delay
                    raise DemoError(503, f"The index is unavailable. Resume this window in {delay} seconds.", delay) from None
            result = investigate_pool(self.account, self.history, sources.transaction,
                                      self.pool, self.threshold, as_of=self.end, progress=self)
            coverage = result["coverage"]
            if coverage.get("end"):
                self.end = int(sources.stamp(coverage["end"]))
            continuation = result.pop("_continue", False)
            if self.extend_on_resume or continuation:
                result["resume"] = self.identifier
                result["retry_after"] = max(0, ceil(self.next_read - monotonic()))
            result["source"] = "Live finalized Solana RPC"
            result["recorded_at"] = sources.utc()
            if "resume" not in result:
                self.finished = result
            return result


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
    progress=None,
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
        result["state"] = "no_activity" if (progress.index_exhausted if progress else len(history) < PAGE) else "incomplete"
        if progress:
            progress.extend_on_resume = not progress.index_exhausted and len(history) < 512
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

    attempts = {"checked": 0, "context_checked": 0}
    deferred = False

    def check(row, counter):
        nonlocal stopped, deferred
        sig = row["signature"]
        if progress and sig in progress.movements:
            coverage[counter] += 1
            return progress.movements[sig]
        if progress and sig in progress.invalid:
            message = progress.invalid[sig]
            if message not in result["warnings"]:
                result["warnings"].append(message)
            return None
        if stopped or (progress and attempts[counter] >= LIMIT):
            deferred = True
            return None
        if clock() >= deadline:
            stopped = deferred = True
            result["warnings"].append("The receipt search reached its time budget")
            return None
        attempts[counter] += 1
        try:
            raw = fetch(sig)
        except SOURCE_FAILURES as exc:
            message = str(exc) if isinstance(exc, sources.SourceError) else "Receipt unavailable"
            if message not in result["warnings"]:
                result["warnings"].append(message)
            stopped = isinstance(exc, sources.TemporarySourceError)
            deferred = True
            if progress:
                delay = max(10, getattr(exc, "retry_after", 0))
                progress.next_read = max(progress.next_read, clock() + delay)
            return None
        try:
            item = movement(raw, row, pool, vault)
        except SOURCE_FAILURES as exc:
            message = str(exc) if isinstance(exc, sources.SourceError) else "Receipt data could not be verified"
            if message not in result["warnings"]:
                result["warnings"].append(message)
            if progress:
                progress.invalid[sig] = message
            elif counter == "checked":
                coverage["unverifiable"] = coverage.get("unverifiable", 0) + 1
            return None
        coverage[counter] += 1
        if progress:
            progress.movements[sig] = item
        return item

    for row in (recent if progress else recent[:window_limit]):
        item = check(row, "checked")
        if item and (latest is None or Decimal(item["debit"]) > Decimal(latest["debit"])):
            latest = item
        if stopped and not progress:
            break
    indexed_start = reaches or (progress.index_exhausted if progress else len(history) < PAGE)
    coverage["complete"] = coverage["checked"] == len(recent) and indexed_start
    coverage["index_covers_start"] = indexed_start
    if progress:
        progress.extend_on_resume = not indexed_start and not deferred and len(history) < 512
        coverage["unverifiable"] = sum(row["signature"] in progress.invalid for row in recent)
        result["_continue"] = deferred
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
    elif not stopped or progress:
        for row in previous[:LIMIT]:
            item = check(row, "context_checked")
            if item and item["withdrawn"] is not None and item["slot"] < latest["slot"]:
                result.update(earlier=item, state="earlier")
                break
            if stopped and not progress:
                break
    if progress:
        result["_continue"] = deferred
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
    except SOURCE_FAILURES as exc:
        if progress and isinstance(exc, sources.TemporarySourceError):
            progress.next_read = max(progress.next_read, clock() + max(20, exc.retry_after))
            result["_continue"] = True
        result["warnings"].append(
            "Historical CoinGecko price unavailable. USD threshold undetermined"
        )
    return result


def scan_pool(options):
    result = _scan_pool(options)
    return {**result, "handoff": field_cases.operator_handoff(result)}


def _scan_pool(options):
    workspace = visitor_workspace.get()
    if "resume" in options:
        token = options["resume"]
        if not isinstance(token, str) or set(options) != {"resume"} or not workspace:
            raise ValueError("Expected a saved window in this workspace")
        with workspace.lock:
            progress = workspace.scans.get(token)
        if progress is None:
            raise DemoError(410, "This window is no longer in your session. Start a new investigation.")
        return progress.run()
    case = options.get("case", "own")
    threshold = settings({"material": options.get("material", 1000)})["material"]
    if case not in (*CASE_POOLS, "own"):
        raise ValueError("Choose a supported pool investigation")
    pool = CASE_POOLS[case] if case != "own" else sources.address(options.get("pool"))
    end = options.get("end")
    as_of = int(sources.stamp(end)) if end else None
    if as_of is not None and (as_of < 0 or as_of > int(sources.stamp(sources.utc()))):
        raise ValueError("Choose a past UTC time")
    published = field_cases.FIELD_CASES.get(case)
    if published:
        moment = options.get("moment", "event")
        if moment not in ("event", "before"):
            raise ValueError("Choose the published event or the previous second")
        if as_of is None:
            as_of = published["end"] - int(moment == "before")
        elif as_of not in (published["end"], published["end"] - 1):
            raise ValueError("Choose My pool to investigate a different UTC window.")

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
            if workspace and history:
                progress = PinnedWindow(account, history, pool, threshold, as_of)
                result = progress.run()
                if result.get("resume"):
                    with workspace.lock:
                        if len(workspace.scans) >= 4:
                            del workspace.scans[next(iter(workspace.scans))]
                        workspace.scans[progress.identifier] = progress
                return result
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
        if as_of is not None:
            result["requested_end"] = sources.iso(as_of)
        if isinstance(exc, sources.TemporarySourceError):
            result["retry_after"] = ceil(max(10, exc.retry_after))
    if published:
        result["field_case"] = published["name"]
    if published and as_of == published["end"]:
        comparison = {
            "study": field_cases.STUDY,
            "reference": published["reference"],
            "kind": published["reference_kind"],
            "end": sources.iso(published["end"]),
        }
        if result.get("vault"):
            try:
                cited = fetch(published["reference"])
                keys = [
                    k["pubkey"] if isinstance(k, dict) else k
                    for k in cited["transaction"]["message"]["accountKeys"]
                ]
                if (
                    cited["transaction"]["signatures"][0] == published["reference"]
                    and cited["blockTime"] == as_of
                    and cited["meta"]["err"] is None
                    and pool in keys
                ):
                    idx = keys.index(result["vault"])
                    pre = balance(cited["meta"]["preTokenBalances"], idx)
                    post = balance(cited["meta"]["postTokenBalances"], idx)
                    comparison.update(
                        before=format(Decimal(pre) / UNITS, "f"),
                        after=format(Decimal(post) / UNITS, "f"),
                        net_change=format(Decimal(post - pre) / UNITS, "f"),
                    )
            except SOURCE_FAILURES:
                result["warnings"].append(
                    "Balances for the publication's separate reference could not be verified."
                )
        result["publication"] = comparison
    return {**result, "source": origin, "recorded_at": sources.utc()}
