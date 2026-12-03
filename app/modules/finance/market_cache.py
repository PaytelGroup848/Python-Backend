"""
app/modules/finance/market_cache.py
Enterprise Redis Market Micro-Cache Layer
Manages smart, market-aware TTL caching for sub-10ms quote response latency.
"""

import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from app.db.redis_client import redis_client
from app.modules.finance.schemas import StockQuote, MarketStatus

logger = logging.getLogger("market_cache")

# Timezone definitions
IST = timezone(timedelta(hours=5, minutes=30))
US_EASTERN = ZoneInfo("America/New_York")

# Local in-memory fallback cache: key -> (serialized_quote, expire_epoch)
_LOCAL_MEMORY_CACHE: dict[str, tuple[str, float]] = {}

_US_EXCHANGES = {"NASDAQ", "NYSE", "US", "SNP", "DJI", "NMS", "NYQ", "ASE", "PCX"}
_CRYPTO_EXCHANGES = {"CRYPTO", "CCC", "CCY"}


class MarketCache:
    """
    Tiered caching system (Redis primary + Local Memory fail-safe).
    Automatically adapts TTL based on Indian stock exchange trading windows.
    """

    CACHE_PREFIX = "market:quote:"
    STALE_PREFIX = "market:quote:last:"

    @classmethod
    def get_ist_now(cls) -> datetime:
        """Returns current wall-clock time in Indian Standard Time (IST)."""
        return datetime.now(timezone.utc).astimezone(IST)

    @classmethod
    def compute_market_status_and_ttl(cls, exchange: str = "NSE") -> tuple[MarketStatus, int]:
        """
        Calculates whether the target exchange is currently active and assigns optimal TTL.
        Supports 24/7 Crypto, US equities (ET 09:30-16:00), and NSE/BSE (IST 09:15-15:30).
        """
        ex = (exchange or "NSE").upper()

        if ex in _CRYPTO_EXCHANGES:
            return MarketStatus.OPEN, 30

        if ex in _US_EXCHANGES:
            now_et = datetime.now(timezone.utc).astimezone(US_EASTERN)
            if now_et.weekday() in (5, 6):
                return MarketStatus.CLOSED, 43200
            mins = now_et.hour * 60 + now_et.minute
            if 4 * 60 <= mins < 9 * 60 + 30:
                return MarketStatus.PRE_MARKET, 45
            if 9 * 60 + 30 <= mins <= 16 * 60:
                return MarketStatus.OPEN, 30
            if 16 * 60 < mins <= 20 * 60:
                return MarketStatus.AFTER_HOURS, 120
            return MarketStatus.CLOSED, 900

        now_ist = cls.get_ist_now()
        weekday = now_ist.weekday()  # 0 = Monday, 6 = Sunday

        # Weekend: Market Closed
        if weekday in (5, 6):
            return MarketStatus.CLOSED, 43200  # 12 hours TTL

        time_minutes = now_ist.hour * 60 + now_ist.minute

        # Pre-market session: 09:00 - 09:15 IST
        if 9 * 60 <= time_minutes < 9 * 60 + 15:
            return MarketStatus.PRE_MARKET, 30

        # Regular Trading Session: 09:15 - 15:30 IST
        if 9 * 60 + 15 <= time_minutes <= 15 * 60 + 30:
            return MarketStatus.OPEN, 25

        # Post-market hours (15:31 onwards or before 09:00 on weekdays)
        return MarketStatus.CLOSED, 900

    @classmethod
    async def get_cached_quote(cls, symbol: str, allow_stale: bool = False) -> Optional[StockQuote]:
        """
        Fetches normalized quote from Redis (or local in-memory fallback).
        When allow_stale=True, falls back to the last-known good snapshot marked is_stale=True.
        """
        sym = symbol.upper()
        cache_key = f"{cls.STALE_PREFIX if allow_stale else cls.CACHE_PREFIX}{sym}"
        try:
            cached_data = await redis_client.get(cache_key)
            if cached_data:
                quote = StockQuote(**json.loads(cached_data))
                if allow_stale:
                    quote.is_stale = True
                return quote
        except Exception as exc:
            logger.debug(f"Redis cache lookup failed for {symbol}: {exc}")

        if allow_stale:
            return None

        # 2. Secondary: In-Memory L1 Cache Check
        now_epoch = datetime.now(timezone.utc).timestamp()
        if cache_key in _LOCAL_MEMORY_CACHE:
            raw_str, expire_epoch = _LOCAL_MEMORY_CACHE[cache_key]
            if now_epoch < expire_epoch:
                try:
                    return StockQuote(**json.loads(raw_str))
                except Exception:
                    pass
            else:
                _LOCAL_MEMORY_CACHE.pop(cache_key, None)

        return None

    @classmethod
    async def set_cached_quote(
        cls,
        quote: StockQuote,
        ttl_seconds: Optional[int] = None,
        cache_symbol: Optional[str] = None,
    ) -> None:
        """
        Stores quote in Redis and local memory with market-aware TTL, plus a 24h stale backup.
        """
        sym = (cache_symbol or quote.symbol).upper()
        cache_key = f"{cls.CACHE_PREFIX}{sym}"
        stale_key = f"{cls.STALE_PREFIX}{sym}"
        if ttl_seconds is None:
            _, ttl_seconds = cls.compute_market_status_and_ttl(quote.exchange)

        json_payload = quote.model_dump_json()

        # 1. Set in Redis
        try:
            await redis_client.set(cache_key, json_payload, ex=ttl_seconds)
            await redis_client.set(stale_key, json_payload, ex=86400)
        except Exception as exc:
            logger.debug(f"Redis cache set failed for {sym}: {exc}")

        # 2. Set in Local Memory Fallback
        now_epoch = datetime.now(timezone.utc).timestamp()
        _LOCAL_MEMORY_CACHE[cache_key] = (json_payload, now_epoch + ttl_seconds)


market_cache = MarketCache()
