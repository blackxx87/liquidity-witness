"""Select an aggregate reserve alert from source observations before requesting receipts."""

from decimal import Decimal

from . import live, sources
from .engine import market_signal, settings

HORIZONS = (1, 5)


def lookup_window(first, last):
    current = dict(last)
    try:
        metadata = sources.pool(last["pool"])
        if metadata["mint"] != last["mint"]:
            raise sources.SourceError(
                "Pool mint differs from the imported observations"
            )
        current.update(dex=metadata["dex"], quote_mint=metadata["quote_mint"])
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return {
            "status": "unresolved",
            "receipts": [],
            "source_error": str(exc),
            "reason": "Current market identity could not be confirmed. Keep the alert open.",
        }
    return live.investigate(first, current)


def scan_observations(rows, values, *, search=lookup_window):
    cfg = settings(values)
    imported = live.import_watch(rows, cfg)
    points = imported["readings"]
    best, highest = None, None
    eligible = []
    windows = measurable = 0
    for i, end in enumerate(points):
        for horizon in HORIZONS:
            if i < horizon:
                continue
            start = points[i - horizon]
            signal = market_signal(start, end, cfg)
            windows += 1
            if signal["pct"] is not None:
                measurable += 1
            if not signal["active"]:
                continue
            eligible.append((sources.stamp(start["t"]), sources.stamp(end["t"])))
            end_price = Decimal(end["sol"]["usd"])
            size = Decimal(start["usd"]) / Decimal(
                start["sol"]["usd"]
            ) * end_price - Decimal(end["usd"])
            if highest is None or size > highest:
                highest = size
                best = (start, end, signal)
    result = {
        "pool": points[0]["pool"],
        "origin": imported["origin"],
        "windows": windows,
        "measurable": measurable,
        "eligible": len(eligible),
        "overlaps": [],
        "selected": None,
        "investigation": None,
    }
    if best:
        start, end, signal = best
        result["selected"] = {
            "start": start["t"],
            "end": end["t"],
            "drop": signal["pct"],
            "size": signal["size"],
        }
        result["investigation"] = search(start, end)
        lo, hi = sources.stamp(start["t"]), sources.stamp(end["t"])
        for receipt in result["investigation"].get("receipts", []):
            if (
                receipt.get("outcome") != "withdrawal"
                or receipt.get("pool") != result["pool"]
            ):
                continue
            event = sources.stamp(receipt["t"])
            for a, b in eligible:
                if (a, b) == (lo, hi) or max(lo, a) >= min(hi, b):
                    continue
                result["overlaps"].append(
                    {
                        "signature": receipt["signature"],
                        "start": sources.iso(a),
                        "end": sources.iso(b),
                        "inside": a < event <= b,
                    }
                )
    return result
