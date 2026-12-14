"""Deterministic alert policy comparison on time-bounded evidence."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import hashlib
import itertools
import json
from pathlib import Path

from .chain import inspect
from .episodes import group_episodes
from .sources import SOL, stamp
from .search import archived_investigation

ROOT = Path(__file__).resolve().parent.parent
RULES = {
    "mention": "Successful migration call",
    "identity": "Matching new pool",
    "funded": "Time, identity and initial funding",
    "proof": "Time, identity and retained funds",
}
DEFAULT = {"rule": "mention", "drop": 15, "floor": 90, "material": 1000}
CHECKS = {"identity", "window", "origin", "coverage"}


def settings(values):
    if not isinstance(values, dict):
        raise ValueError("Expected a rule configuration")
    result = dict(DEFAULT)
    if set(values) - set(DEFAULT) - {"checks"}:
        raise ValueError("Unknown rule setting")
    result.update(values)
    if result["rule"] not in (*RULES, "custom"):
        raise ValueError("Choose a supported rule")
    checks = result.get("checks", ["identity", "window"])
    if (
        not isinstance(checks, list)
        or any(not isinstance(x, str) or x not in CHECKS for x in checks)
        or len(set(checks)) != len(checks)
    ):
        raise ValueError("Unknown or duplicate clearance condition")
    result["checks"] = checks
    for key, lo, hi in (
        ("drop", 1, 100),
        ("floor", 1, 100),
        ("material", 0, 1_000_000_000),
    ):
        num = result[key]
        if isinstance(num, bool) or not isinstance(num, int) or not lo <= num <= hi:
            raise ValueError(f"{key} must be a whole number from {lo} to {hi}")
    return result


def market_signal(a, b, config):
    if (a["pool"], a["mint"]) != (b["pool"], b["mint"]) or stamp(a["t"]) >= stamp(
        b["t"]
    ):
        raise ValueError(
            "Two ordered observations of the same pool and mint are required"
        )
    for observation in (a, b):
        age = stamp(observation["t"]) - stamp(observation["sol"]["t"])
        if not 0 <= age <= 7200:
            raise ValueError(
                "SOL reference price is stale or lies after the pool observation"
            )
    ar, br = D(a["usd"]), D(b["usd"])
    pa, pb = D(a["sol"]["usd"]), D(b["sol"]["usd"])
    if min(pa, pb) <= 0 or min(ar, br) < 0:
        raise ValueError(
            "Non-negative reserves and positive SOL benchmarks are required"
        )
    if ar == 0:
        return {
            "active": False,
            "pct": None,
            "size": None,
            "raw_pct": None,
            "threshold_results": None,
            "before": a,
            "after": b,
        }
    # Compare the USD-valued pools in a common SOL numeraire, then price the difference at time B.
    size = (ar / pa - br / pb) * pb
    pct = (1 - (br / pb) / (ar / pa)) * 100
    threshold_results = {
        "drop": {"value": str(pct.normalize()), "met": pct >= config["drop"]},
        "material": {"value": str(size.normalize()), "met": size >= config["material"]},
    }
    return {
        "active": threshold_results["drop"]["met"] and threshold_results["material"]["met"],
        "threshold_results": threshold_results,
        "pct": round(float(pct), 2),
        "size": round(float(size), 2),
        "raw_pct": round(float(100 * (1 - br / ar)), 2),
        "before": a,
        "after": b,
    }


def read_dataset():
    folder = ROOT / "evidence"
    cases = json.loads((folder / "cases.json").read_text())
    hashes = json.loads((folder / "integrity.json").read_text())
    for name, digest in hashes.items():
        blob = (folder / name).read_bytes()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError(f"Evidence integrity check failed for {name}")
    reports = {}
    for row in cases:
        sig = row["signature"]
        if sig not in reports:
            path = folder / "transactions" / (sig + ".json")
            reports[sig] = inspect(json.loads(path.read_text()))
        if sig != reports[sig]["signature"]:
            raise ValueError("Evidence signature mismatch")
    return cases, reports


def field_replay(values, key="strk"):
    cfg = settings(values)
    if key == "strk":
        samples = json.loads((ROOT / "evidence" / "field.json").read_text())
        return replay_series(samples, cfg)
    incidents = json.loads((ROOT / "evidence" / "field-incidents.json").read_text())
    if key not in incidents:
        raise ValueError("Unknown captured watch")
    record = incidents[key]
    result = replay_series(record["samples"], cfg)
    if "comparison" in record:
        result["comparison"] = record["comparison"]
    if "window_audit" in record:
        result["window_audit"] = record["window_audit"]
    a, b = record["samples"][-2:]
    scan = archived_investigation(ROOT / "evidence", key, a, b)
    result["search"] = {k: v for k, v in scan.items() if k != "receipts"}
    if result["readings"][-1]["state"] == "Open alert":
        rows = [{"previous": a, "observation": b, "investigation": scan}]
        for other_key, other in incidents.items():
            first, last = other["samples"][-2:]
            if (
                other_key != key
                and last["pool"] == b["pool"]
                and market_signal(first, last, cfg)["active"]
            ):
                rows.append(
                    {
                        "previous": first,
                        "observation": last,
                        "investigation": archived_investigation(
                            ROOT / "evidence", other_key, first, last
                        ),
                    }
                )
        result["episodes"] = group_episodes(rows, focus=(stamp(a["t"]), stamp(b["t"])))
    if not scan["receipts"]:
        return result
    receipt = scan["receipts"][0]
    inside = stamp(a["t"]) < stamp(receipt["t"]) <= stamp(b["t"])
    anchors = [
        s
        for s in record["samples"]
        if stamp(s["t"]) <= stamp(receipt["t"])
        and stamp(s["sol"]["t"]) <= stamp(receipt["t"])
    ]
    if anchors:
        anchor = anchors[-1]["sol"]
        wrapped = next(
            (v for v in receipt.get("withdrawn", []) if v["mint"] == SOL), None
        )
        if wrapped and stamp(receipt["t"]) - stamp(anchor["t"]) <= 7200:
            units = D(wrapped["amount"]) / (D(10) ** wrapped["decimals"])
            result["wsol_leg"] = {
                "units": str(units),
                "usd": str(units * D(anchor["usd"])),
                "benchmark": anchor,
            }
    result.update(
        receipt=receipt,
        inside_window=inside,
        offset_seconds=round(stamp(receipt["t"]) - stamp(a["t"])),
        window_triggered=result["readings"][-1]["state"] == "Open alert",
    )
    return result


def replay_series(samples, cfg):
    readings = []
    alerts = 0
    for index, s in enumerate(samples):
        movement = market_signal(samples[index - 1], s, cfg) if index else None
        active = bool(movement and movement["active"])
        alerts += int(active)
        state = "Open alert" if active else ("Observing" if index else "Baseline")
        if movement and movement["pct"] is None:
            state = "Zero baseline"
        readings.append(
            {
                **s,
                "state": state,
                "movement": movement
                and {"pct": movement["pct"], "size": movement["size"]},
            }
        )
    first = samples[0]
    return {
        "origin": first.get("origin", "User-supplied observations"),
        "name": first["name"],
        "alerts": alerts,
        "readings": readings,
        "pool_url": first["url"],
        "price_url": first["sol"]["url"],
    }


def ratio(leg):
    return (
        100 * D(leg["lower"]) / D(leg["initial"])
        if leg and int(leg["initial"])
        else None
    )


def curve_signal(receipt, price, cfg):
    before, after = map(D, receipt["curve_lamports"])
    age = stamp(receipt["t"]) - stamp(price["t"])
    if not 0 <= age <= 7200 or before <= 0 or D(price["usd"]) <= 0:
        raise ValueError(
            "A timely SOL benchmark and positive curve balance are required"
        )
    change = before - after
    size = change * D(price["usd"]) / 10**9
    pct = change / before * 100
    return {
        "active": pct >= cfg["drop"] and size >= cfg["material"],
        "pct": round(float(pct), 2),
        "size": round(float(size), 2),
        "before_sol": str(before / 10**9),
        "after_sol": str(after / 10**9),
        "price": price,
    }


def evaluate(case, receipt, config, mode):
    yes = "accept"
    no = "open"
    matched = case["pool"] == receipt["pool"] and case["mint"] == receipt["mint"]
    if case["kind"] == "market" and stamp(receipt["t"]) > stamp(
        case["samples"][1]["t"]
    ):
        return no, "This receipt was not available at the end of the observation window"
    if case.get("window") and stamp(receipt["t"]) > stamp(case["window"][1]):
        return no, "This receipt was not available when the review ended"
    if receipt["outcome"] == "withdrawal":
        if not matched:
            return no, "The withdrawal belongs to a different pool or mint"
        return (
            no,
            "Two vault-to-recipient transfers verify a withdrawal. This receipt cannot clear a reserve-loss alert.",
        )
    if not receipt["attempt"] or not receipt["success"]:
        return no, "The receipt contains no successful supported migration"
    if mode == "mention":
        return yes, "A supported migration instruction returned successfully"
    if mode == "custom":
        gates = set(config["checks"])
        if "identity" in gates and not (matched and receipt["new_pool"]):
            return no, "Your identity condition requires a matching newly created pool"
        if "window" in gates and case["kind"] == "market":
            a, b = case["samples"]
            if not stamp(a["t"]) < stamp(receipt["t"]) <= stamp(b["t"]):
                return (
                    no,
                    "The pool was created outside the observed reserve-drop window",
                )
        if (
            "window" in gates
            and case.get("window")
            and stamp(receipt["t"]) < stamp(case["window"][0])
        ):
            return no, "The receipt predates the requested review window"
        if "origin" in gates and not (
            receipt["base"] and receipt["base"]["from_curve"]
        ):
            return no, "Your source condition requires a traced base-token transfer"
        if "coverage" in gates:
            if case["kind"] == "market":
                return no, "The receipt does not allocate the aggregate reserve decline"
            if not receipt["quote"] or receipt["quote_mint"] != SOL:
                return no, "Comparable quote custody evidence is unavailable"
            pct = ratio(receipt["quote"])
            if case["kind"] == "curve":
                if (
                    not receipt.get("curve_lamports")
                    or receipt["curve"] != case["curve"]
                ):
                    return no, "The source curve debit could not be verified"
                before, after = map(D, receipt["curve_lamports"])
                if before <= after:
                    return no, "The source curve has no net debit"
                pct = 100 * D(receipt["quote"]["lower"]) / (before - after)
            if pct < config["floor"]:
                return (
                    no,
                    f"Verified SOL coverage is {pct:.2f}%, below your {config['floor']}% floor",
                )
        return (
            yes,
            "The successful instruction met every enabled condition in your rule",
        )
    if not receipt["new_pool"] or not matched:
        return no, "A new pool with the required address and mint was not established"
    if mode == "identity":
        return yes, "The migration created this exact pool and mint"
    if case.get("window") and stamp(receipt["t"]) < stamp(case["window"][0]):
        return no, "The receipt predates the requested review window"
    if case["kind"] == "market":
        start, end = case["samples"]
        when = stamp(receipt["t"])
        if not stamp(start["t"]) < when <= stamp(end["t"]):
            return no, "The pool was created outside the observed reserve-drop window"
        # An opening deposit alone cannot allocate a later decline in aggregate USD reserves.
        return (
            no,
            "Opening this pool does not account for the observed change in its aggregate reserves",
        )
    if not receipt["base"] or not receipt["base"]["from_curve"]:
        return (
            no,
            "The base-token transfer from the source curve is not fully attributable",
        )
    if not receipt["quote"] or receipt["quote_mint"] != SOL:
        return no, "Wrapped SOL custody could not be reconciled to finalized balances"
    if mode == "funded":
        if case["kind"] == "curve":
            before, after = map(D, receipt["curve_lamports"])
            if (
                receipt["curve"] != case["curve"]
                or before <= after
                or 100 * D(receipt["quote"]["initial"])
                < (before - after) * config["floor"]
            ):
                return no, "The initial funding cannot cover the specified curve debit"
        return (
            yes,
            "The matching pool received the initial deposit; later vault movements are outside this rule",
        )
    if case["kind"] == "curve":
        before, after = map(D, receipt["curve_lamports"])
        if before <= after or receipt["curve"] != case["curve"]:
            return no, "The receipt does not match the source curve debit"
        percent = min(D(100), 100 * D(receipt["quote"]["lower"]) / (before - after))
        if percent < config["floor"]:
            return (
                no,
                f"The destination retained SOL covering only {percent:.2f}% of the source balance drop",
            )
        return (
            yes,
            f"The verified replacement covers {percent:.2f}% of the source SOL drop",
        )
    percent = ratio(receipt["quote"])
    if percent < config["floor"]:
        return (
            no,
            f"Only {percent:.2f}% of the opening SOL deposit is guaranteed to remain",
        )
    return (
        yes,
        f"The source transfer is verified and at least {percent:.2f}% of the opening SOL deposit remains",
    )


def assess(case, receipt, cfg, mode):
    signal = market_signal(*case["samples"], cfg) if case["kind"] == "market" else None
    if case["kind"] == "curve":
        signal = curve_signal(receipt, case["price"], cfg)
    if signal and not signal["active"]:
        return {
            "decision": "quiet",
            "reason": "The reserve move is below your alert thresholds",
            "correct": None,
            "expected": "quiet",
            "signal": signal,
        }
    decision, reason = evaluate(case, receipt, cfg, mode)
    ref = case["reference"]
    expected = (
        "accept"
        if ref["eligible"] and D(ref["retained_min_pct"]) >= cfg["floor"]
        else "open"
    )
    return {
        "decision": decision,
        "reason": reason,
        "expected": expected,
        "correct": decision == expected,
        "signal": signal,
    }


def score(results):
    checked = [x for x in results if x["decision"] != "quiet"]
    return {
        "tested": len(checked),
        "quiet": len(results) - len(checked),
        "false_clear": sum(
            x["decision"] == "accept" and x["expected"] == "open" for x in checked
        ),
        "unnecessary_open": sum(
            x["decision"] == "open" and x["expected"] == "accept" for x in checked
        ),
        "valid_open": sum(x["expected"] == "open" for x in checked),
        "valid_accept": sum(x["expected"] == "accept" for x in checked),
        "correct": sum(x["correct"] is True for x in checked),
    }


def learn(cases, reports, cfg):
    """Exhaust the small policy language. Only the discovery partition is visible here."""
    subset = [c for c in cases if c["split"] == "discovery"]
    origin = next(
        c for c in subset if c["kind"] == "opening" and c["reference"]["eligible"]
    )
    verified = reports[origin["signature"]]
    # Explicit counterfactuals are training constraints, never counted as real held-out events.
    other = next(c for c in subset if c["mint"] != origin["mint"])
    t = datetime.fromtimestamp(stamp(verified["t"]), timezone.utc)
    later = [(t + timedelta(hours=h)).isoformat() for h in (1, 2)]
    controls = [
        (
            "different_pool",
            {**origin, "pool": other["pool"], "mint": other["mint"]},
            verified,
        ),
        ("older_receipt", {**origin, "window": later}, verified),
        (
            "source_unproved",
            origin,
            {**verified, "base": {**verified["base"], "from_curve": False}},
        ),
    ]
    predicates = ("identity", "window", "origin", "coverage")
    options = []
    for length in range(len(predicates) + 1):
        for subset_checks in itertools.combinations(predicates, length):
            trial = {**cfg, "checks": list(subset_checks)}
            real = score(
                [assess(c, reports[c["signature"]], trial, "custom") for c in subset]
            )
            bad_controls = sum(
                evaluate(c, r, trial, "custom")[0] == "accept" for _, c, r in controls
            )
            cost = (
                real["false_clear"] + bad_controls,
                real["unnecessary_open"],
                length,
            )
            options.append((cost, list(subset_checks)))
    cost, checks = min(options, key=lambda item: item[0])
    return {**cfg, "checks": checks}, {
        "examined": len(options),
        "checks": checks,
        "generated_controls": [name for name, _, _ in controls],
        "discovery_cases": len(subset),
        "selection_order": [
            "incorrect clearances including controls",
            "unnecessary open alerts",
            "number of conditions",
        ],
    }


def run_lab(cases, reports, values):
    cfg = settings(values)
    rules = dict(RULES)
    if cfg["rule"] == "custom":
        rules["custom"] = "Your custom conditions"
    learned, search = learn(cases, reports, cfg)
    rules["learned"] = "Fitted rule · " + " + ".join(search["checks"])
    rows = []
    for c in cases:
        r = reports[c["signature"]]
        outcomes = {
            mode: assess(
                c,
                r,
                learned if mode == "learned" else cfg,
                "custom" if mode == "learned" else mode,
            )
            for mode in rules
        }
        rows.append({"id": c["id"], "case": c, "receipt": r, "outcomes": outcomes})

    def group(split, mode):
        return score(
            [row["outcomes"][mode] for row in rows if row["case"]["split"] == split]
        )

    selected = "learned"
    # Only discovery cases may guide the proposed rule or determine the featured counterexample.
    picks = [
        r
        for r in rows
        if r["case"]["split"] == "discovery"
        and r["outcomes"][cfg["rule"]]["correct"] is False
    ]
    focus = (
        picks[0]["id"]
        if picks
        else next(
            (
                r["id"]
                for r in rows
                if r["case"]["split"] == "discovery"
                and r["outcomes"][cfg["rule"]]["decision"] != "quiet"
            ),
            rows[0]["id"],
        )
    )
    same_receipt = sum(
        r["case"]["split"] == "holdout"
        and r["case"]["kind"] in ("curve", "opening")
        and r["outcomes"][cfg["rule"]]["expected"] == "accept"
        and all(
            r["outcomes"][m]["decision"] == "accept" for m in (cfg["rule"], selected)
        )
        for r in rows
    )
    return {
        "config": cfg,
        "selected": selected,
        "search": search,
        "rules": rules,
        "focus": focus,
        "counterexample": bool(picks),
        "same_receipt": same_receipt,
        "discovery": {m: group("discovery", m) for m in rules},
        "holdout": {m: group("holdout", m) for m in rules},
        "rows": rows,
    }
