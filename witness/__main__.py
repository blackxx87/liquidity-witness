"""Command-line interface for judge replay, public-source checks and pool monitoring."""

import argparse
import json
import sqlite3
import sys
import time
import webbrowser
from .engine import CHECKS, RULES, field_replay, read_dataset, run_lab
from .live import compare_own, inspect_live, observe, investigate, resume_due
from .server import serve
from .withdrawal import verify_withdrawal
from .pool_scan import CASE_POOLS, scan_pool
from .sources import address, stamp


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
    args = p.parse_args()
    if args.command == "demo":
        from .demo import run_local
        run_local(args.port, args.open)
        return
    if args.command == "ui":
        with serve(args.port) as httpd:
            url = f"http://127.0.0.1:{httpd.server_port}/"
            print("Liquidity Witness · " + url, flush=True)
            if args.open:
                webbrowser.open(url)
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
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
    elif args.command == "attach":
        result = compare_own(
            args.pool, args.signature, {"drop": args.drop, "material": args.material}
        )
    else:
        if not 1 <= args.samples <= 1000 or not 10 <= args.interval <= 86400:
            raise ValueError("Choose 1–1000 samples and a 10–86400 second interval")
        for i in range(args.samples):
            resume_due()
            print(
                json.dumps(
                    observe(args.pool, {"drop": args.drop, "material": args.material}),
                    ensure_ascii=False,
                ),
                flush=True,
            )
            if i + 1 < args.samples:
                time.sleep(args.interval)
        return
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
        print(f"Liquidity Witness: {exc}", file=sys.stderr)
        sys.exit(1)
