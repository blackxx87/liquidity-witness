"""Trace a triggered alert through same-mint markets and bounded signature history."""

import json
from .chain import inspect
from .episodes import closing_balance
from .sources import SourceError, TemporarySourceError, stamp


MULTIPLE_WITHDRAWALS = "Multiple independently verified withdrawals occurred in this window. The readings do not identify a single cause of the reserve change."


def _ordered(entries, start, end, creation_times, priority):
    valid = [
        h
        for h in entries
        if not h.get("err") and start - 90 < (h.get("blockTime") or 0) <= end
    ]
    valid.sort(
        key=lambda h: min(abs(h["blockTime"] - t) for t in creation_times or [end])
    )
    indexed = [h for h in valid if h["signature"] in priority]
    rest = [h for h in valid if h["signature"] not in priority]
    inside = iter([h for h in rest if h["blockTime"] > start])
    earlier = iter([h for h in rest if h["blockTime"] <= start])
    # Service both sides of a delayed market feed without letting older swaps fill the budget.
    from itertools import zip_longest

    groups = zip_longest(inside, inside, inside, earlier)
    return indexed + [h for group in groups for h in group if h is not None]


def investigate_window(
    previous,
    current,
    list_venues,
    list_signatures,
    get_receipt,
    *,
    window_index=None,
    prioritize=None,
):
    start, end = stamp(previous["t"]), stamp(current["t"])
    if start >= end:
        raise ValueError("The end of the investigation must follow its start")
    evidence = {
        "status": "unresolved",
        "candidates": [],
        "receipts": [],
        "calls": 0,
        "receipts_examined": 0,
        "reason": "The aggregate reserve decline remains open",
    }
    balances = {}
    try:
        evidence["calls"] += 1
        try:
            venues, evidence["source"] = list_venues(current["mint"])
        except SourceError as exc:
            venues = []
            evidence["market_lookup_warning"] = str(exc)
        candidates = [
            v
            for v in venues
            if v["pool"] != current["pool"]
            and v["dex"] == "pumpswap"
            and v["created"]
            and start < stamp(v["created"]) <= end
        ]
        evidence["candidates"] = candidates
        if not candidates and current.get("dex") not in (
            "pump-fun",
            "pumpswap",
            "meteora-damm-v2",
        ):
            evidence["reason"] = (
                "The available protocols and venues do not establish a route for this market. Keep the decline open."
            )
            return evidence
        evidence["calls"] += 1
        if window_index is None:
            recent, priority = list_signatures(current["pool"]) or [], set()
        else:
            recent, priority = window_index(current, start, end)
        evidence["history_count"] = len(recent)
        ordered = _ordered(
            recent, start, end, [stamp(v["created"]) for v in candidates], priority
        )
        evidence["eligible_signatures"] = len(ordered)
        evidence["indexed_signatures"] = sum(
            h["signature"] in priority for h in ordered
        )
        evidence["receipt_limit"] = 96
        lagged = None
        follow_lp = False
        for position, h in enumerate(ordered):
            if evidence["receipts"] and (
                h["blockTime"] <= start
                or (follow_lp and h["signature"] not in priority)
            ):
                continue
            if (
                position == 6
                and len(ordered) > 30
                and prioritize is not None
                and not lagged
                and not follow_lp
            ):
                rest = ordered[position:]
                preferred = prioritize(rest, current)
                if preferred:
                    ordered[position:] = sorted(
                        rest, key=lambda item: item["signature"] not in preferred
                    )
                    h = ordered[position]
                evidence["balance_priority"] = len(preferred)
            if lagged and h["blockTime"] <= start:
                continue
            if evidence["receipts_examined"] >= 96:
                evidence["receipt_limit_reached"] = True
                break
            evidence["calls"] += 1
            evidence["receipts_examined"] += 1
            try:
                raw = get_receipt(h["signature"])
            except TemporarySourceError:
                raise
            except SourceError as exc:
                evidence["missing_receipts"] = evidence.get("missing_receipts", 0) + 1
                evidence["last_missing_reason"] = str(exc)
                if "budget exhausted" in str(exc):
                    break
                continue
            r = inspect(raw)
            if r["signature"] != h["signature"] or stamp(r["t"]) != h["blockTime"]:
                continue
            if (
                r["outcome"] == "withdrawal"
                and r["pool"] == current["pool"]
                and current["mint"] in {v["mint"] for v in r["withdrawn"]}
            ):
                balance = closing_balance(raw, r)
                if balance is not None:
                    balances[r["signature"]] = balance
                if h["blockTime"] <= start:
                    lagged = r
                    continue
                evidence["receipts"].append(r)
                evidence.update(
                    status="withdrawal_in_window",
                    reason="Verified vault withdrawals occurred inside the reserve alert window; the onward destination remains unproven.",
                )
                if window_index is None:
                    break  # Legacy captures contain only the original search prefix.
                if current.get("dex") == "pumpswap" and h["signature"] in priority:
                    follow_lp = True
                    evidence["followup_scope"] = "pool LP mint"
                continue
            if (
                r["new_pool"]
                and start < h["blockTime"] <= end
                and r["curve"] == current["pool"]
                and r["mint"] == current["mint"]
                and r["base"]
                and r["base"]["from_curve"]
            ):
                evidence.update(
                    receipts=[r],
                    status="route_verified",
                    reason="The finalized transaction traces the source curve’s tokens into the new pool. Unexplained changes in total reserves stay open.",
                )
                break
        if lagged and not evidence["receipts"]:
            evidence.update(
                receipts=[lagged],
                status="withdrawal_before_window",
                reason="A real withdrawal preceded the first market reading. Its timing does not establish the cause of this interval’s decline.",
            )
        if not evidence["receipts"]:
            evidence["reason"] = (
                "No conclusive transaction was found in the inspected history. Keep the decline open."
            )
    except (SourceError, KeyError, ValueError, IndexError, TypeError) as exc:
        evidence["source_error"] = str(exc)
        if not evidence["receipts"]:
            evidence["reason"] = "Source coverage is incomplete. Keep the decline open."
        if isinstance(exc, TemporarySourceError):
            evidence["temporary"] = True
    retained = {
        r["signature"]: balances[r["signature"]]
        for r in evidence["receipts"]
        if r["signature"] in balances
    }
    if retained:
        evidence["closing_balances"] = retained
    if len(evidence["receipts"]) > 1:
        evidence["reason"] = MULTIPLE_WITHDRAWALS
    return evidence


def archived_investigation(folder, key, previous, current, *, index_archive=None):
    if index_archive is not None or key in ("pistacio", "qsol", "laura", "spx6900", "spx6900-short"):
        from .live import investigate

        archive = index_archive
        if archive is None:
            archive = json.loads((folder / "indexed-windows.json").read_text())[key]

        def rpc_read(method, params):
            entry = json.dumps([method, params], sort_keys=True, separators=(",", ":"))
            if entry not in archive["rpc"]:
                raise SourceError("RPC query is outside the captured index")
            return archive["rpc"][entry]

        def venue_read(mint):
            if mint != current["mint"] or "venues" not in archive:
                raise SourceError(archive.get("venue_error", "Uncaptured venue"))
            return archive["venues"]

        from .ledger import ReadBudget

        # Preserve recorded backoff and request ordering without making replay users wait.
        elapsed = [0.0]
        attempts = {}
        budget = ReadBudget(
            clock=lambda: elapsed[0],
            sleep=lambda delay: elapsed.__setitem__(0, elapsed[0] + delay),
        )

        def receipt_read(sig):
            attempts[sig] = attempts.get(sig, 0) + 1
            failure = (
                archive.get("receipt_errors", {}).get(sig, {}).get(str(attempts[sig]))
            )
            if failure:
                raise TemporarySourceError(failure[0], failure[1])
            if sig not in archive["transactions"]:
                raise SourceError("Transaction is outside the captured index")
            return json.loads((folder / "transactions" / (sig + ".json")).read_text())

        return investigate(
            previous,
            current,
            rpc_read=rpc_read,
            venue_read=venue_read,
            receipt_read=receipt_read,
            budget=budget,
        )
    archive = json.loads((folder / "search-windows.json").read_text())[key]

    def venues(mint):
        if mint != archive["mint"]:
            raise SourceError("Mint is outside this captured search")
        return archive["venues"], archive["venues_url"]

    def signatures(pool):
        if pool != archive["history_pool"]:
            raise SourceError("Pool is outside this captured history")
        return archive["history"]

    def receipt(signature):
        if signature not in archive["transactions"]:
            raise SourceError("Transaction was outside the captured search")
        return json.loads((folder / "transactions" / (signature + ".json")).read_text())

    return investigate_window(previous, current, venues, signatures, receipt)
