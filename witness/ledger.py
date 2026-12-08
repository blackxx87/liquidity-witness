"""Bounded, read-only indexes for finding liquidity events by pool and time."""

import base64
import binascii
import time
from .chain import METEORA
from .sources import ALPHABET, AMM, SourceError, TemporarySourceError

PAGE = 256
MAX_PAGES = 4
DENSE_PAGES = 10
POOL_TAG = bytes([241, 154, 109, 4, 17, 177, 109, 188])


class ReadBudget:
    def __init__(self, *, clock=time.monotonic, sleep=time.sleep):
        self.clock, self.sleep = clock, sleep
        self.end = clock() + 150
        self.calls = 0
        self.retries = 0
        self.blocked_until = {}
        self.retry_after = 0

    def read(self, source, callback, *args, optional=False):
        for attempt in range(3):
            if self.calls >= 126 or self.clock() >= self.end:
                raise SourceError("Investigation read or time budget exhausted")
            wait = self.blocked_until.get(source, 0) - self.clock()
            if wait > 0:
                if self.clock() + wait + 1 >= self.end:
                    self.retry_after = max(self.retry_after, wait)
                    raise TemporarySourceError(
                        "Provider requested a longer pause", wait
                    )
                self.sleep(wait)
            self.calls += 1
            try:
                return callback(*args)
            except TemporarySourceError as exc:
                delay = max(exc.retry_after, (4, 12, 30)[attempt])
                self.blocked_until[source] = self.clock() + delay
                if (
                    optional
                    or attempt == 2
                    or self.retries >= 3
                    or self.clock() + delay + 1 >= self.end
                ):
                    self.retry_after = max(self.retry_after, delay)
                    raise
                self.retries += 1


def pubkey(raw):
    value = int.from_bytes(raw, "big")
    digits = ""
    while value:
        value, digit = divmod(value, 58)
        digits = ALPHABET[digit] + digits
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + digits


def pool_layout(value):
    if not isinstance(value, dict):
        return {}
    owner = value.get("owner")
    if owner not in (AMM, METEORA):
        return {}
    try:
        data, encoding = value["data"]
        raw = base64.b64decode(data, validate=True)
        if encoding != "base64" or not raw.startswith(POOL_TAG):
            return {}
        start, count = (43, 5) if owner == AMM else (168, 4)
        if len(raw) < start + count * 32:
            return {}
        keys = [pubkey(raw[n : n + 32]) for n in range(start, start + count * 32, 32)]
        return {"mints": keys[:2], "lp": keys[2] if owner == AMM else None, "vaults": keys[-2:]}
    except (KeyError, ValueError, TypeError, binascii.Error):
        return {}


def pool_accounts(value, current):
    layout = pool_layout(value)
    if not layout or current["mint"] not in layout["mints"] or (
        current.get("quote_mint") and current["quote_mint"] not in layout["mints"]
    ):
        return {}
    return {"lp": layout["lp"], "vaults": layout["vaults"]}


class LedgerIndex:
    """Use a finalized slot after the window to jump over unrelated later activity."""

    def __init__(self, rpc):
        self.rpc = rpc
        self.anchor = None
        self.truncated = False
        self.notes = []
        self.keys = {}
        self.screened_slots = 0

    def _block_at(self, slot):
        slots = self.rpc("getBlocks", [slot, slot + 12, {"commitment": "finalized"}])
        if not slots:
            raise SourceError("No confirmed slot near the time cursor")
        when = self.rpc("getBlockTime", [slots[0]])
        if not isinstance(when, int):
            raise SourceError("Archive has no block time for this range")
        return slots[0], when

    def time_cursor(self, end):
        if self.anchor is not None:
            return self.anchor
        top = self.rpc("getSlot", [{"commitment": "finalized"}])
        now = self.rpc("getBlockTime", [top])
        if not now or now <= end:
            return None
        high, high_time = top, now
        low = max(0, high - int((high_time - end) * 3) - 128)
        for _ in range(5):
            low, low_time = self._block_at(low)
            if low_time <= end:
                break
            low = max(0, low - max(128, 2 * (high - low)))
        else:
            raise SourceError("Historic window is outside the available time cursor")
        for _ in range(15):
            if high - low < 12:
                break
            estimate = low + int(
                (end - low_time) * (high - low) / max(1, high_time - low_time)
            )
            guess = min(high - 12, max(low + 1, estimate))
            pivot, when = self._block_at(guess)
            if pivot >= high:
                break
            if when > end:
                high, high_time = pivot, when
            else:
                low, low_time = pivot, when
        block = self.rpc(
            "getBlock",
            [
                high,
                {
                    "encoding": "json",
                    "transactionDetails": "signatures",
                    "rewards": False,
                    "commitment": "finalized",
                    "maxSupportedTransactionVersion": 1,
                },
            ],
        )
        if (
            not block
            or not block.get("signatures")
            or not block.get("blockTime")
            or block["blockTime"] <= end
        ):
            raise SourceError("Archive could not anchor the end of this window")
        self.anchor = block["signatures"][0]
        return self.anchor

    def history(self, account, start, end):
        before = None
        rows = {}
        limit = PAGE
        page_budget = MAX_PAGES
        for n in range(DENSE_PAGES):
            options = {"limit": limit, "commitment": "finalized"}
            if before:
                options["before"] = before
            page = self.rpc("getSignaturesForAddress", [account, options]) or []
            if not isinstance(page, list):
                raise SourceError("Invalid signature history")
            for item in page:
                if item.get("signature"):
                    rows[item["signature"]] = item
            if not page or len(page) < limit:
                break
            times = [v["blockTime"] for v in page if v.get("blockTime")]
            if times and min(times) < start - 90:
                break
            if times and min(times) <= end and max(times) >= start - 90:
                # Busy launches can contain thousands of failed attempts between two real trades.
                # Increase the page size before abandoning a densely sampled time range.
                if sum(h.get("err") is not None for h in page) * 2 >= len(page):
                    limit = 1000
                    page_budget = DENSE_PAGES
            if n + 1 >= page_budget:
                self.truncated = True
                break
            before = page[-1]["signature"]
            if n == 0 and times and min(times) > end:
                try:
                    before = self.time_cursor(end) or before
                except SourceError as exc:
                    self.notes.append(str(exc))
        else:
            self.truncated = True
        return list(rows.values())

    def prioritize_debits(self, entries, current):
        """Use block account summaries as a ranking hint, then verify full transactions."""
        from collections import Counter

        slots = Counter(h["slot"] for h in entries if h.get("slot") is not None)
        wanted = {h["signature"] for h in entries}
        priority = set()
        vaults = self.keys.get("vaults", [])
        if not vaults and current.get("dex") != "pump-fun":
            return priority
        for slot, _ in slots.most_common(6):
            try:
                block = self.rpc(
                    "getBlock",
                    [
                        slot,
                        {
                            "encoding": "jsonParsed",
                            "transactionDetails": "accounts",
                            "rewards": False,
                            "commitment": "finalized",
                            "maxSupportedTransactionVersion": 1,
                        },
                    ],
                )
            except SourceError as exc:
                self.notes.append(str(exc))
                break
            if not isinstance(block, dict):
                break
            self.screened_slots += 1
            for item in block.get("transactions", []):
                tx = item["transaction"]
                sig = tx["signatures"][0]
                meta = item.get("meta") or {}
                if sig not in wanted or meta.get("err"):
                    continue
                keys = [
                    k["pubkey"] if isinstance(k, dict) else k
                    for k in tx.get("accountKeys", [])
                ]
                if vaults:
                    balances = []
                    for stage in ("preTokenBalances", "postTokenBalances"):
                        balances.append(
                            {
                                keys[b["accountIndex"]]: int(
                                    b["uiTokenAmount"]["amount"]
                                )
                                for b in meta.get(stage) or []
                                if b["accountIndex"] < len(keys)
                            }
                        )
                    before, after = balances
                    if all(
                        v in before and v in after and after[v] < before[v]
                        for v in vaults
                    ):
                        priority.add(sig)
                elif current["pool"] in keys:
                    index = keys.index(current["pool"])
                    before, after = (
                        meta.get("preBalances", []),
                        meta.get("postBalances", []),
                    )
                    if (
                        len(before) > index
                        and len(after) > index
                        and before[index] > 0
                        and 2 * after[index] < before[index]
                    ):
                        priority.add(sig)
        return priority

    def window(self, current, start, end):
        priority = set()
        if current.get("dex") in ("pumpswap", "meteora-damm-v2"):
            try:
                raw = self.rpc(
                    "getAccountInfo",
                    [
                        current["pool"],
                        {"encoding": "base64", "commitment": "finalized"},
                    ],
                )
                keys = pool_accounts(
                    raw.get("value") if isinstance(raw, dict) else None, current
                )
            except SourceError as exc:
                keys = {}
                self.notes.append(str(exc))
        else:
            keys = {}
        # Swaps normally touch both vaults, but do not burn or mint the pool LP token.
        # Its history therefore provides a stronger index than an unfiltered pool timeline.
        self.keys = keys
        special = []
        if keys.get("lp"):
            try:
                special = self.history(keys["lp"], start, end)
                priority = {v["signature"] for v in special}
            except SourceError as exc:
                self.notes.append(str(exc))
        try:
            rows = self.history(current["pool"], start, end)
        except SourceError as exc:
            if not special:
                raise
            rows = []
            self.notes.append(str(exc))
        if (
            keys.get("vaults")
            and not keys.get("lp")
            and not any(start - 90 < (r.get("blockTime") or 0) <= end for r in rows)
        ):
            for vault in keys["vaults"]:
                try:
                    rows.extend(self.history(vault, start, end))
                except SourceError as exc:
                    self.notes.append(str(exc))
        return list({r["signature"]: r for r in rows + special}.values()), priority
