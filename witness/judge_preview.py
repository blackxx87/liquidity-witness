"""Build the public receipt preview from the same replay used by the workbench."""

import argparse
from datetime import datetime
from html import escape
from pathlib import Path
from shutil import copyfile
from string import Template

from .engine import ROOT
from .field_cases import replay_observed_alert

WORKBENCH = "https://liquidity-witness-judge.onrender.com"


def utc_label(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d %b %Y, %H:%M:%S")


def build(destination):
    alert = replay_observed_alert()
    if alert["status"] != "withdrawal_in_window" or len(alert["proofs"]) != 1:
        raise ValueError("The featured alert must resolve to one verified withdrawal")
    proof, = alert["proofs"]
    values = {
        "workbench": WORKBENCH,
        "withdrawn": proof["withdrawn"],
        "remaining": proof["remaining"],
        "pool": alert["end"]["pool"],
        "vault": proof["vault"],
        "signature": proof["signature"],
        "start": alert["start"]["t"],
        "start_label": utc_label(alert["start"]["t"]),
        "end": alert["end"]["t"],
        "end_label": utc_label(alert["end"]["t"]),
        "time": proof["time"],
        "time_label": utc_label(proof["time"]),
        "slot": str(proof["slot"]),
    }
    web = ROOT / "web"
    (destination / "brand").mkdir(parents=True, exist_ok=True)
    for asset in (
        "style.css", "brand/manrope.woff2", "brand/Manrope-OFL.txt",
        "brand/vertrix-logo-flat.svg", "brand/vertrix-symbol.svg",
    ):
        copyfile(web / asset, destination / asset)
    page = Template((web / "judge-preview.html").read_text(encoding="utf-8"))
    (destination / "index.html").write_text(
        page.substitute({key: escape(value) for key, value in values.items()}),
        encoding="utf-8",
    )
    (destination / "solana-receipt.json").write_bytes(
        (ROOT / "evidence" / "transactions" / (proof["signature"] + ".json")).read_bytes()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
