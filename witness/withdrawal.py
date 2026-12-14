"""Value the verified wrapped SOL transfer using a historical benchmark for its UTC hour."""
import json
from collections import OrderedDict
from threading import Event, Lock
from time import monotonic
from datetime import datetime, timezone
from decimal import Decimal

from .chain import inspect
from .engine import ROOT, settings
from .episodes import closing_balance, sol_leg
from .sources import MARKET_CREDIT, SourceError, TemporarySourceError, cg_config, money, read, transaction, utc
from .workspace import visitor_workspace

SIGNATURE = "5ozro55vq7TRe3ML1ofN622vHZcy1wmpfL19U9z52CdbzaWSAAGEmH3ovHMQ7H9RXEvJKaPJoKAvKV6idJ5cBPQt"
POOL = "27q5HPiJ9nLpFvDUmfj9bVLmhwcZuCb2uMmR8xRLi9T3"


def benchmark_at(epoch):
    base, headers = cg_config()
    hour = epoch - epoch % 3600
    url = (base + "/coins/solana/market_chart/range?vs_currency=usd&interval=hourly"
           + f"&from={hour - 3600}&to={epoch}")
    response = read(url, headers=headers)
    if not isinstance(response, dict) or not isinstance(response.get("prices"), list):
        raise SourceError("Historical price response unavailable")
    values = {Decimal(money(point[1])) for point in response["prices"]
              if isinstance(point, list) and len(point) == 2
              and type(point[0]) is int and point[0] == hour * 1000}
    if len(values) != 1 or min(values) <= 0:
        raise SourceError("A single positive CoinGecko observation at the event's UTC hour is required")
    return {
        "usd": str(values.pop()), "t": datetime.fromtimestamp(hour, timezone.utc).isoformat(timespec="seconds"),
        "interval": "hourly", "age_seconds": epoch - hour, "retrieved_at": utc(),
        "url": url, "attribution": MARKET_CREDIT.copy(),
    }


class HistoricalQuotes:
    """Share recent successful reads only for the exact provider and event second."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.lock = Lock()
        self.quotes = OrderedDict()
        self.pending = {}
        self.cooldowns = {}

    def expire(self):
        with self.lock:
            now = self.clock()
            for key in [k for k, (until, _) in self.quotes.items() if until <= now]:
                del self.quotes[key]

    def get(self, provider, epoch, fetch):
        key = (provider, epoch)
        with self.lock:
            now = self.clock()
            saved = self.quotes.get(key)
            if saved and saved[0] > now:
                self.quotes.move_to_end(key)
                return dict(saved[1])
            retry_at = self.cooldowns.get(provider, 0)
            if retry_at > now:
                raise TemporarySourceError("Price provider temporarily unavailable", retry_at - now)
            waiting = self.pending.get(key)
            if waiting is None:
                self.pending[key] = Event()
        if waiting is not None:
            waiting.wait(timeout=13)
            with self.lock:
                saved = self.quotes.get(key)
                if saved and saved[0] > self.clock():
                    return dict(saved[1])
            raise TemporarySourceError("Concurrent historical price lookup unavailable")
        try:
            quote = fetch(epoch)
            with self.lock:
                self.quotes[key] = (self.clock() + 300, dict(quote))
                self.quotes.move_to_end(key)
                if len(self.quotes) > 128:
                    self.quotes.popitem(last=False)
            return quote
        except TemporarySourceError as exc:
            with self.lock:
                delay = max(20, exc.retry_after)
                self.cooldowns[provider] = max(self.cooldowns.get(provider, 0), self.clock() + delay)
            raise
        finally:
            with self.lock:
                self.pending.pop(key).set()


_quotes = HistoricalQuotes()


def cached_benchmark_at(epoch):
    provider = cg_config()[0]
    key = (provider, epoch)
    workspace = visitor_workspace.get()
    if workspace is None:
        return _quotes.get(provider, epoch, benchmark_at)
    with workspace.lock:
        if key in workspace.decision_quotes:
            return dict(workspace.decision_quotes[key])
    quote = _quotes.get(provider, epoch, benchmark_at)
    with workspace.lock:
        if key not in workspace.decision_quotes and len(workspace.decision_quotes) >= 256:
            raise SourceError("This workspace has reached its historical observation limit")
        return dict(workspace.decision_quotes.setdefault(key, quote))


def verify_withdrawal(values):
    threshold = settings(values)["material"]
    warnings = []
    try:
        raw = transaction(SIGNATURE)
        origin = "Solana mainnet RPC"
    except (SourceError, KeyError, TypeError, IndexError) as exc:
        raw = json.loads((ROOT / "evidence" / "transactions" / (SIGNATURE + ".json")).read_text())
        origin = "Packaged finalized Solana record"
        warnings.append(f"Live receipt lookup unavailable ({exc})")
    receipt = inspect(raw)
    leg = sol_leg(receipt)
    closing = closing_balance(raw, receipt)
    if receipt["signature"] != SIGNATURE or receipt["pool"] != POOL or receipt["outcome"] != "withdrawal" or not leg or not closing:
        raise SourceError("Withdrawal and closing vault balance could not be verified")
    scale = Decimal(10) ** leg["decimals"]
    units = Decimal(leg["amount"]) / scale
    result = {
        "signature": SIGNATURE, "pool": POOL, "source": origin, "t": receipt["t"],
        "slot": raw["slot"], "recorded_at": utc(),
        "units": str(units), "ending": str(Decimal(closing["amount"]) / scale),
        "threshold": threshold, "benchmark": None, "value": None,
        "decision": "USD threshold unresolved", "warnings": warnings,
    }
    try:
        price = cached_benchmark_at(raw["blockTime"])
    except (SourceError, KeyError, TypeError, ArithmeticError, ValueError) as exc:
        warnings.append(f"Historical CoinGecko benchmark unavailable ({exc})")
        return result
    value = units * Decimal(price["usd"])
    result.update(benchmark=price, value=str(value), decision=(
        "Review the withdrawal" if value >= threshold else "Below the review threshold"))
    return result
