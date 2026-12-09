"""Public incident windows and a handoff for the person triaging a reserve alert."""

import gzip
import json
from decimal import Decimal
from pathlib import Path

from .sources import SourceError, address
from .search import archived_investigation
from .episodes import sol_leg

DIRECTORY = Path(__file__).resolve().parent.parent / "evidence" / "published-cases"
STUDY = "https://bitquery.io/investigations/meteora-pools-emptied"
FIELD_CASES = json.loads((DIRECTORY / "cases.json").read_text())


def load_window(key):
    with gzip.open(DIRECTORY / (key + ".json.gz"), "rt", encoding="utf-8") as f:
        window = json.load(f)

    def fetch(signature):
        try:
            return window["receipts"][address(signature, 64)]
        except KeyError:
            raise SourceError("Finalized receipt outside the saved evidence") from None

    return window["account"], window["index"], fetch


def operator_handoff(result):
    """Keep an identified cause separate from residual liquidity and USD priority."""
    selected = result.get("selected")
    if selected is None:
        if result["state"] == "unsupported":
            return {
                "action": "Check aggregate reserves",
                "next": "Use Reserve watch for this venue. Vault-level withdrawal attribution requires a supported wrapped SOL pool.",
            }
        if result["state"] == "no_activity":
            return {
                "action": "Check the activity interval",
                "next": "The available index contains no successful pool transaction. Confirm the pool address and monitoring window.",
            }
        if result["state"] == "quiet":
            return {
                "action": "Record a quiet minute",
                "next": "Continue monitoring. This window contains no verified net debit of the wrapped SOL vault.",
            }
        return {
            "action": "Keep the review open",
            "next": "Check the available time range and source coverage before assigning a cause.",
        }
    before, after = Decimal(selected["before"]), Decimal(selected["after"])
    remaining = after * 100 / before
    tiny = 0 < remaining < Decimal("0.01")
    shown = "<0.01%" if tiny else f"{remaining:.2f}%"
    gap = None
    if selected["withdrawn"] is not None:
        gap = Decimal(selected["debit"]) - Decimal(selected["withdrawn"])
    if result["state"] == "matched":
        if result["usd"] is None:
            action = "Review the verified withdrawal"
            follow = "Obtain the historical USD price to set the monetary priority."
        elif result["priority"] == "Review threshold reached":
            action = "Escalate the verified withdrawal"
            follow = "Send this receipt and the remaining SOL balance to the liquidity risk desk."
        else:
            action = "Record the below-threshold withdrawal"
            follow = "Log the receipt at the chosen USD threshold and continue monitoring the pool."
    elif result["state"] == "partial_match" and gap is not None:
        action = "Review the unmatched balance movement"
        if result["priority"] == "Review threshold reached":
            action = "Escalate the partially explained debit"
        direction = "further net debit" if gap > 0 else "offset against the withdrawal"
        follow = f"The receipt verifies {selected['withdrawn']} WSOL withdrawn. Reconcile {abs(gap):f} WSOL of {direction} before closing the alert."
    else:
        action = (
            "Escalate the unexplained debit"
            if result["priority"] == "Review threshold reached"
            else "Keep the cause open"
        )
        follow = "Investigate the unexplained amount before assigning the debit to a liquidity withdrawal."
    if remaining <= 1:
        follow += " At most 1% of the pre-transaction SOL vault balance remains. Check current exit liquidity before closing the alert."
    if not result["coverage"].get("complete"):
        follow += " Some activity in this minute remains unchecked."
    return {
        "action": action,
        "next": follow,
        "remaining": selected["after"],
        "percent": shown,
    }


def replay_observed_alert():
    folder = DIRECTORY.parent
    with gzip.open(folder / "observed-alert.json.gz", "rt", encoding="utf-8") as file:
        saved = json.load(file)
    case = saved["case"]
    evidence = archived_investigation(
        folder,
        "observed-alert",
        case["start"],
        case["end"],
        index_archive=saved["index"],
    )
    proofs = []
    if evidence["status"] == "withdrawal_in_window":
        for receipt in evidence["receipts"]:
            leg = sol_leg(receipt)
            closing = evidence.get("closing_balances", {}).get(receipt["signature"])
            if leg and closing and closing["vault"] == leg["vault"]:
                scale = Decimal(10) ** leg["decimals"]
                proofs.append(
                    {
                        "signature": receipt["signature"],
                        "slot": receipt["slot"],
                        "time": receipt["t"],
                        "vault": leg["vault"],
                        "withdrawn": format(Decimal(leg["amount"]) / scale, "f"),
                        "remaining": format(Decimal(closing["amount"]) / scale, "f"),
                    }
                )
    return {
        **case,
        "status": evidence["status"],
        "proofs": proofs,
        "reason": evidence["reason"],
    }
