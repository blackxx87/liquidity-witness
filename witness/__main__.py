"""Command-line interface for judge replay, public-source checks and pool monitoring."""

import argparse
import json
import sqlite3
import sys
import time
from .engine import CHECKS, RULES, field_replay, read_dataset, run_lab
from .live import inspect_live, investigate
from .demo import run_local
from .watch_client import end_shared_watch, watch_client
from .withdrawal import verify_withdrawal
from .pool_scan import CASE_POOLS, scan_pool
from .sources import SourceError, TemporarySourceError, address, stamp

CAPTURE_WAIT_LIMIT = 120


def capture_with_retry(client, params):
    for backoff in (5, 10, None):
        try:
            return client.post("/api/pool", params)
        except TemporarySourceError as exc:
            if backoff is None or exc.retry_after > CAPTURE_WAIT_LIMIT:
                raise
            wait = max(backoff, exc.retry_after)
            print(f"Liquidity Witness: {exc}. Retry in {wait:g} seconds.", file=sys.stderr)
            time.sleep(wait)


def scheduled_watch(client, params, args):
    completed = 0
    for index in range(args.samples):
        wait = args.interval
        try:
            result = capture_with_retry(client, params)
        except TemporarySourceError as exc:
            if exc.retry_after > CAPTURE_WAIT_LIMIT:
                raise SourceError(f"Provider requested a {exc.retry_after:g}-second pause. "
                                  "Resume the watch after that delay.") from exc
            wait = max(wait, exc.retry_after)
            print(f"Liquidity Witness: skipped sample {index + 1} of {args.samples}: {exc}.",
                  file=sys.stderr)
        else:
            completed += 1
            print(json.dumps(result, ensure_ascii=False), flush=True)
        if index + 1 < args.samples:
            time.sleep(wait)
    if not completed:
        raise SourceError("No scheduled observations were saved.")
    if args.attach:
        if completed < 2:
            raise SourceError("Need two successful captures in this run before attaching a receipt.")
        result = client.post("/api/attach", {**params, "signature": args.attach})
        print(json.dumps(result, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(prog="python3 -m witness", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    ui = sub.add_parser("ui")
    ui.add_argument("--port", type=int, default=8774)
    ui.add_argument("--open", action="store_true")
    demo = sub.add_parser("demo", help="Open an isolated workspace for each visitor")
    demo.add_argument("--port", type=int, default=8775)
    demo.add_argument("--open", action="store_true")
    lab = sub.add_parser("audit")
    lab.add_argument("--rule", choices=[*RULES, "custom"], default="mention")
    lab.add_argument(
        "--checks", nargs="*", choices=sorted(CHECKS), default=["identity", "window"]
    )
    lab.add_argument("--floor", type=int, default=90)
    replay = sub.add_parser("replay")
    replay.add_argument(
        "--case",
        choices=[
            "rpow",
            "torplug",
            "strk",
            "pistacio",
            "qsol",
            "laura",
            "spx6900",
            "spx6900-short",
        ],
        default="rpow",
    )
    for a in (lab, replay):
        a.add_argument("--drop", type=int, default=15)
        a.add_argument("--material", type=int, default=1000)
    query = sub.add_parser(
        "investigate", help="Find finalized evidence from a pool, mint and UTC window"
    )
    query.add_argument("pool")
    query.add_argument("mint")
    query.add_argument("dex", choices=("pump-fun", "pumpswap", "meteora-damm-v2"))
    query.add_argument("start")
    query.add_argument("end")
    scan = sub.add_parser("pool-check", help="Find a vault debit using only the pool address")
    target = scan.add_mutually_exclusive_group(required=True)
    target.add_argument("--case", choices=CASE_POOLS)
    target.add_argument("--pool")
    scan.add_argument("--material", type=int, default=1000)
    scan.add_argument("--end", help="Optional UTC end of the one-minute search window")
    proof = sub.add_parser("withdrawal", help="Check the real SPX6900 withdrawal at its historical SOL/USD price")
    proof.add_argument("--material", type=int, default=1000)
    tx = sub.add_parser("inspect")
    tx.add_argument("signature")
    watch = sub.add_parser("watch")
    watch.add_argument("pool")
    watch.add_argument("--samples", type=int, default=2)
    watch.add_argument("--interval", type=float, default=65)
    watch.add_argument("--drop", type=int, default=15)
    watch.add_argument("--material", type=int, default=1000)
    attach = sub.add_parser("attach")
    attach.add_argument("pool")
    attach.add_argument("signature")
    attach.add_argument("--drop", type=int, default=15)
    attach.add_argument("--material", type=int, default=1000)
    watch.add_argument("--attach", metavar="SIGNATURE", help="Compare a receipt with the final two observations")
    watch.add_argument("--workbench", type=int, metavar="PORT", help="Keep the watch in a running local workbench")
    attach.add_argument("--workbench", type=int, default=8774, metavar="PORT")
    close = sub.add_parser("end-watch", help="Erase the watch shared between CLI commands")
    close.add_argument("--workbench", type=int, default=8774, metavar="PORT")
    for command in (watch, attach, query, scan, proof, tx):
        command.add_argument("--accept-terms", action="store_true",
                             help="Accept the bundled web/terms.html for this live investigation; read web/privacy.html")
    args = p.parse_args()
    if hasattr(args, "accept_terms") and not args.accept_terms:
        p.error("Read web/terms.html and web/privacy.html, then supply --accept-terms for live investigations.")
    if args.command in ("demo", "ui"):
        run_local(args.port, args.open)
        return
    if args.command == "audit":
        z = run_lab(
            *read_dataset(),
            {
                k: getattr(args, k)
                for k in ("rule", "drop", "floor", "material", "checks")
            },
        )
        result = {
            k: z[k]
            for k in (
                "config",
                "selected",
                "focus",
                "search",
                "same_receipt",
                "discovery",
                "holdout",
            )
        }
    elif args.command == "pool-check":
        if args.case:
            read_dataset()
        result = scan_pool({"case": args.case or "own", "pool": args.pool, "material": args.material, "end": args.end})
    elif args.command == "withdrawal":
        read_dataset()
        result = verify_withdrawal({"material": args.material})
    elif args.command == "replay":
        read_dataset()
        result = field_replay({"drop": args.drop, "material": args.material}, args.case)
    elif args.command == "investigate":
        if stamp(args.start) >= stamp(args.end):
            raise ValueError("Start must be earlier than end")
        result = investigate(
            {"t": args.start},
            {
                "pool": address(args.pool),
                "mint": address(args.mint),
                "dex": args.dex,
                "t": args.end,
            },
        )
    elif args.command == "inspect":
        result = inspect_live(args.signature)
    elif args.command == "end-watch":
        result = end_shared_watch(args.workbench)
    elif args.command == "attach":
        with watch_client(args.workbench, resume_only=True) as client:
            result = client.post("/api/attach", {"pool": args.pool, "signature": args.signature,
                                 "config": {"drop": args.drop, "material": args.material}})
    else:
        if not 1 <= args.samples <= 1000 or not 10 <= args.interval < 1800:
            raise ValueError("Choose 1–1000 samples and an interval of 10 to 1799 seconds.")
        if args.attach and args.samples < 2:
            raise ValueError("Attaching a receipt needs at least two samples.")
        params = {"pool": args.pool, "config": {"drop": args.drop, "material": args.material}}
        with watch_client(args.workbench) as client:
            scheduled_watch(client, params, args)
        return
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
        print(f"Liquidity Witness: {exc}", file=sys.stderr)
        sys.exit(1)
