"""Read-only market and transaction adapters with explicit provenance."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from decimal import Decimal

SOL = "So11111111111111111111111111111111111111112"
PUMP = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
AMM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
GT = "https://api.geckoterminal.com/api/v2"
CG = "https://api.coingecko.com/api/v3"
PRO = "https://pro-api.coingecko.com/api/v3"


MARKET_CREDIT = {"text": "Powered by CoinGecko API", "url": "https://www.coingecko.com/en/api/"}


class SourceError(ValueError):
    pass


class TemporarySourceError(SourceError):
    """A read-only request may be retried after the provider's delay."""

    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = max(0, retry_after)


def retry_delay(value):
    if not value:
        return 0
    if value.isdigit():
        return int(value)
    try:
        return max(
            0,
            (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds(),
        )
    except (TypeError, ValueError, OverflowError):
        return 0


def stamp(s):
    if not isinstance(s, str) or len(s) > 64:
        raise ValueError("A date and time with timezone is required")
    v = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if v.tzinfo is None:
        raise ValueError("Observations require a timezone")
    return v.timestamp()


def utc():
    return (
        datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )


def iso(epoch):
    return (
        datetime.fromtimestamp(epoch, timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def decode58(value):
    if not isinstance(value, str) or len(value) > 2000 or not value:
        raise ValueError("Invalid base58 value")
    number = 0
    for char in value:
        if char not in ALPHABET:
            raise ValueError("Invalid base58 character")
        number = number * 58 + ALPHABET.index(char)
    return bytes(len(value) - len(value.lstrip("1"))) + number.to_bytes(
        (number.bit_length() + 7) // 8, "big"
    )


def address(value, size=32):
    if (
        not isinstance(value, str)
        or not 32 <= len(value) <= (88 if size == 64 else 44)
        or len(decode58(value)) != size
    ):
        raise SourceError(
            "Enter a valid Solana "
            + ("transaction signature" if size == 64 else "address")
        )
    return value


def money(value):
    try:
        d = Decimal(str(value))
        if not d.is_finite() or d < 0:
            raise ValueError
        return str(d)
    except (ArithmeticError, ValueError):
        raise SourceError(
            "The source did not return a valid non-negative amount"
        ) from None


def read(url, *, payload=None, headers=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "LiquidityWitness/1.1",
            **(headers or {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as res:
            data = res.read(6_000_001)
        if len(data) > 6_000_000:
            raise SourceError("Source response exceeded the read limit")
        return json.loads(data)
    except urllib.error.HTTPError as exc:
        if exc.code in (408, 429, 500, 502, 503, 504):
            raise TemporarySourceError(
                f"Data source returned HTTP {exc.code}",
                retry_delay(exc.headers.get("Retry-After")),
            ) from None
        raise SourceError(
            f"Data source returned HTTP {exc.code}. Try again later or use a captured case."
        ) from None
    except OSError:
        raise TemporarySourceError("Data source temporarily unavailable") from None
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SourceError(
            "Data source unavailable or returned incomplete JSON"
        ) from exc


def rpc(method, params):
    url = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    result = read(
        url, payload={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    )
    if "error" in result:
        if result["error"].get("code") in (429, -32005):
            raise TemporarySourceError("Solana RPC temporarily limited the request")
        raise SourceError(
            f"Solana RPC could not complete {method} (code {result['error'].get('code')})"
        )
    return result.get("result")


def transaction(signature):
    address(signature, 64)
    result = rpc(
        "getTransaction",
        [
            signature,
            {
                "encoding": "jsonParsed",
                "commitment": "finalized",
                "maxSupportedTransactionVersion": 1,
            },
        ],
    )
    if (
        not result
        or result["transaction"]["signatures"][0] != signature
        or not result.get("meta")
    ):
        raise SourceError("Finalized transaction data unavailable for this signature")
    return result


def cg_config():
    if os.getenv("COINGECKO_PRO_API_KEY"):
        return PRO, {"x-cg-pro-api-key": os.environ["COINGECKO_PRO_API_KEY"]}
    if os.getenv("COINGECKO_DEMO_API_KEY"):
        return CG, {"x-cg-demo-api-key": os.environ["COINGECKO_DEMO_API_KEY"]}
    return CG, {}


def pool(pool_id):
    address(pool_id)
    base, headers = cg_config()
    url = (base + "/onchain" if headers else GT) + "/networks/solana/pools/" + pool_id
    row = read(url, headers=headers)["data"]
    a = row["attributes"]
    if a.get("address") != pool_id:
        raise SourceError("Pool identity mismatch")
    rel = row["relationships"]
    return {
        "pool": pool_id,
        "name": str(a["name"]),
        "mint": rel["base_token"]["data"]["id"].split("_", 1)[1],
        "quote_mint": rel["quote_token"]["data"]["id"].split("_", 1)[1],
        "dex": rel["dex"]["data"]["id"],
        "usd": money(a["reserve_in_usd"]),
        "created": a.get("pool_created_at"),
        "t": utc(),
        "url": url,
        "attribution": MARKET_CREDIT.copy(),
    }


def sol_price():
    base, headers = cg_config()
    url = (
        base + "/simple/price?ids=solana&vs_currencies=usd&include_last_updated_at=true"
    )
    observation = read(url, headers=headers)["solana"]
    return {
        "usd": money(observation["usd"]),
        "t": iso(observation["last_updated_at"]),
        "url": url,
        "attribution": MARKET_CREDIT.copy(),
    }


def sample(pool_id):
    p = pool(pool_id)
    p["pool_read_at"] = p["t"]
    p["sol"] = sol_price()
    p["t"] = utc()
    if Decimal(p["sol"]["usd"]) <= 0:
        raise SourceError("SOL benchmark unavailable")
    return p


def related_pools(mint):
    address(mint)
    base, headers = cg_config()
    url = (
        (base + "/onchain" if headers else GT)
        + "/networks/solana/tokens/"
        + mint
        + "/pools"
    )
    rows = []
    for row in read(url, headers=headers).get("data", []):
        rel = row["relationships"]
        if rel["base_token"]["data"]["id"] != "solana_" + mint:
            continue
        a = row["attributes"]
        rows.append(
            {
                "pool": a["address"],
                "dex": rel["dex"]["data"]["id"],
                "created": a.get("pool_created_at"),
            }
        )
    return rows, url
