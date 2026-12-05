import asyncio
import logging
import httpx

from app.modules.finance.market_cache import market_cache
from app.modules.finance.market_engine import market_engine
from app.modules.finance.news_service import finance_news_service
from app.modules.finance.schemas import (
    AssetType,
    FinanceDashboardResponse,
    HeatmapTileItem,
    MarketSummaryItem,
    MoverItem,
    NewsFeedItem,
    PredictionItem,
    StockQuote,
)
from app.modules.finance.utils import (
    cache_get_json,
    cache_set_json,
    generate_llm_json_list,
)

logger = logging.getLogger("finance_dashboard")

_TOP_ASSETS = {
    "IN": [
        ("^NSEI", "NIFTY 50", "INDEX", "INR", AssetType.INDEX),
        ("^BSESN", "S&P BSE Sensex", "INDEX", "INR", AssetType.INDEX),
        ("^NSEBANK", "Nifty Bank", "INDEX", "INR", AssetType.INDEX),
        ("BTC-USD", "Bitcoin", "CRYPTO", "USD", AssetType.CRYPTO),
    ],
    "US": [
        ("^GSPC", "S&P 500", "INDEX", "USD", AssetType.INDEX),
        ("^IXIC", "NASDAQ Composite", "INDEX", "USD", AssetType.INDEX),
        ("^DJI", "Dow Jones", "INDEX", "USD", AssetType.INDEX),
        ("BTC-USD", "Bitcoin", "CRYPTO", "USD", AssetType.CRYPTO),
    ],
}

_CRYPTO_SPECS = [
    ("BTC-USD", "Bitcoin", "CRYPTO", "USD", AssetType.CRYPTO),
    ("ETH-USD", "Ethereum", "CRYPTO", "USD", AssetType.CRYPTO),
    ("SOL-USD", "Solana", "CRYPTO", "USD", AssetType.CRYPTO),
    ("XRP-USD", "XRP", "CRYPTO", "USD", AssetType.CRYPTO),
]

_SECTOR_UNIVERSE: dict[str, list[tuple[str, str, str, str, AssetType, str]]] = {
    "IN": [
        ("INFY.NS", "Infosys Limited", "NSE", "INR", AssetType.EQUITY, "Technology"),
        ("TCS.NS", "Tata Consultancy Services", "NSE", "INR", AssetType.EQUITY, "Technology"),
        ("HCLTECH.NS", "HCL Technologies", "NSE", "INR", AssetType.EQUITY, "Technology"),
        ("HDFCBANK.NS", "HDFC Bank Limited", "NSE", "INR", AssetType.EQUITY, "Financials"),
        ("ICICIBANK.NS", "ICICI Bank Limited", "NSE", "INR", AssetType.EQUITY, "Financials"),
        ("SBIN.NS", "State Bank of India", "NSE", "INR", AssetType.EQUITY, "Financials"),
        ("BAJFINANCE.NS", "Bajaj Finance", "NSE", "INR", AssetType.EQUITY, "Financials"),
        ("RELIANCE.NS", "Reliance Industries", "NSE", "INR", AssetType.EQUITY, "Energy & Infra"),
        ("LT.NS", "Larsen & Toubro", "NSE", "INR", AssetType.EQUITY, "Energy & Infra"),
        ("NTPC.NS", "NTPC Limited", "NSE", "INR", AssetType.EQUITY, "Energy & Infra"),
        ("M&M.NS", "Mahindra & Mahindra", "NSE", "INR", AssetType.EQUITY, "Auto"),
        ("MARUTI.NS", "Maruti Suzuki", "NSE", "INR", AssetType.EQUITY, "Auto"),
        ("BAJAJ-AUTO.NS", "Bajaj Auto", "NSE", "INR", AssetType.EQUITY, "Auto"),
        ("ITC.NS", "ITC Limited", "NSE", "INR", AssetType.EQUITY, "Consumer & Pharma"),
        ("SUNPHARMA.NS", "Sun Pharma", "NSE", "INR", AssetType.EQUITY, "Consumer & Pharma"),
        ("TITAN.NS", "Titan Company", "NSE", "INR", AssetType.EQUITY, "Consumer & Pharma"),
    ],
    "US": [
        ("AAPL", "Apple Inc.", "NASDAQ", "USD", AssetType.EQUITY, "Technology"),
        ("NVDA", "NVIDIA Corp.", "NASDAQ", "USD", AssetType.EQUITY, "Technology"),
        ("MSFT", "Microsoft Corp.", "NASDAQ", "USD", AssetType.EQUITY, "Technology"),
        ("GOOGL", "Alphabet Inc.", "NASDAQ", "USD", AssetType.EQUITY, "Technology"),
        ("AMZN", "Amazon.com Inc.", "NASDAQ", "USD", AssetType.EQUITY, "Consumer & Cloud"),
        ("META", "Meta Platforms", "NASDAQ", "USD", AssetType.EQUITY, "Consumer & Cloud"),
        ("TSLA", "Tesla Inc.", "NASDAQ", "USD", AssetType.EQUITY, "Consumer & Cloud"),
        ("NFLX", "Netflix Inc.", "NASDAQ", "USD", AssetType.EQUITY, "Consumer & Cloud"),
        ("JPM", "JPMorgan Chase", "NYSE", "USD", AssetType.EQUITY, "Financials"),
        ("V", "Visa Inc.", "NYSE", "USD", AssetType.EQUITY, "Financials"),
        ("MA", "Mastercard Inc.", "NYSE", "USD", AssetType.EQUITY, "Financials"),
        ("UNH", "UnitedHealth Group", "NYSE", "USD", AssetType.EQUITY, "Healthcare"),
        ("LLY", "Eli Lilly", "NYSE", "USD", AssetType.EQUITY, "Healthcare"),
        ("JNJ", "Johnson & Johnson", "NYSE", "USD", AssetType.EQUITY, "Healthcare"),
        ("XOM", "Exxon Mobil", "NYSE", "USD", AssetType.EQUITY, "Energy"),
        ("CVX", "Chevron Corp.", "NYSE", "USD", AssetType.EQUITY, "Energy"),
    ],
}

_WATCHLIST_SYMBOLS = {
    "IN": {"INFY.NS", "HDFCBANK.NS", "RELIANCE.NS", "TCS.NS", "ICICIBANK.NS"},
    "US": {"AAPL", "NVDA", "MSFT", "GOOGL", "TSLA"},
}

_DASH_SEMAPHORE = asyncio.Semaphore(12)


async def _safe_quote(
    spec: tuple[str, str, str, str, AssetType],
    include_history: bool = True,
) -> StockQuote | None:
    symbol, name, exchange, currency, asset_type = spec
    async with _DASH_SEMAPHORE:
        return await market_engine.get_quote(
            symbol=symbol,
            display_name=name,
            exchange=exchange,
            currency=currency,
            asset_type=asset_type,
            include_history=include_history,
        )


def _derive_sentiment(top_assets: list[StockQuote]) -> str:
    equities = [q for q in top_assets if q.asset_type == AssetType.INDEX]
    if not equities:
        return "Neutral Sentiment"
    avg = sum(q.percent_change for q in equities) / len(equities)
    if avg >= 0.45:
        return "Bullish Sentiment"
    if avg <= -0.45:
        return "Bearish Sentiment"
    return "Uncertain Sentiment"


def _to_mover(q: StockQuote) -> MoverItem:
    return MoverItem(
        symbol=q.symbol,
        name=q.name,
        exchange=q.exchange,
        currency=q.currency,
        current_price=q.current_price,
        change=q.change,
        percent_change=q.percent_change,
        is_positive=q.is_positive,
    )


async def _fetch_cached_summaries(
    market: str,
    top_assets: list[StockQuote],
    news_items: list[NewsFeedItem],
    ttl_seconds: int = 180,
    force_refresh: bool = False,
) -> list[MarketSummaryItem]:
    cache_key = f"finance:summary:{market}"
    if not force_refresh:
        cached = await cache_get_json(cache_key)
        if cached:
            return [MarketSummaryItem(**item) for item in cached]

    try:
        quote_lines = "\n".join(
            f"- {q.name} ({q.currency}): {'₹' if q.currency == 'INR' else '$'}{q.current_price:,.2f} ({q.percent_change:+.2f}%)"
            for q in top_assets
        )
        news_ctx = "\n".join(f"- [{n.source}] {n.title}" for n in news_items[:6])
        prompt = (
            "Return ONLY a JSON array of 4 concise market summary items with keys "
            '"headline" (under 10 words) and "summary" (1-2 factual sentences grounded strictly in the live numbers and headlines below). '
            "Use exact currency symbols shown (₹ for INR stocks, $ for USD/Bitcoin).\n"
            f"Market data:\n{quote_lines}\nRecent headlines:\n{news_ctx}"
        )
        parsed = await generate_llm_json_list(prompt, temperature=0.3)
        items = [MarketSummaryItem.model_validate(i) for i in parsed[:5]]
        if items:
            await cache_set_json(cache_key, [i.model_dump() for i in items], ttl_seconds)
            return items
    except Exception as exc:
        logger.warning("Finance summary generation fallback: %s", exc)

    return [
        MarketSummaryItem(
            headline=f"{q.name} at {'₹' if q.currency == 'INR' else '$'}{q.current_price:,.2f} ({q.percent_change:+.2f}%)",
            summary=f"{q.name} moved {q.change:+.2f} points in the latest session ({q.timestamp_ist}).",
        )
        for q in top_assets[:3]
    ]


async def _fetch_predictions() -> list[PredictionItem]:
    cache_key = "finance:predictions"
    cached = await cache_get_json(cache_key)
    if cached:
        return [PredictionItem(**i) for i in cached]

    try:
        import json
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(
                "https://gamma-api.polymarket.com/markets",
                params={"active": "true", "closed": "false", "limit": 4, "order": "volume24hr", "ascending": "false"},
            )
            if resp.status_code == 200:
                items: list[PredictionItem] = []
                for m in resp.json()[:4]:
                    prices = m.get("outcomePrices")
                    if isinstance(prices, str):
                        prices = json.loads(prices)
                    yes_pct = int(round(float(prices[0]) * 100)) if prices else 50
                    vol = float(m.get("volumeNum") or m.get("volume") or 0)
                    vol_label = f"${vol/1e6:.1f}M vol" if vol >= 1e6 else f"${vol/1e3:.0f}K vol"
                    slug = m.get("slug") or ""
                    items.append(
                        PredictionItem(
                            question=str(m.get("question", ""))[:110],
                            yes_pct=yes_pct,
                            volume_label=vol_label,
                            url=f"https://polymarket.com/event/{slug}" if slug else "",
                        )
                    )
                if items:
                    await cache_set_json(cache_key, [i.model_dump() for i in items], 300)
                    return items
    except Exception as exc:
        logger.debug("Prediction feed unavailable: %s", exc)
    return []


class FinanceDashboardService:
    """Coordinates market quotes, sector heatmaps, movers, news, and AI market briefs."""

    def __init__(self) -> None:
        self._inflight_refreshes: dict[str, asyncio.Task[FinanceDashboardResponse]] = {}

    def _on_refresh_done(self, market: str, task: asyncio.Task[FinanceDashboardResponse]) -> None:
        self._inflight_refreshes.pop(market, None)
        if not task.cancelled():
            task.exception()

    def _ensure_refresh_task(self, market: str) -> asyncio.Task[FinanceDashboardResponse]:
        task = self._inflight_refreshes.get(market)
        if task is None or task.done():
            task = asyncio.create_task(self.refresh_dashboard(market))
            task.add_done_callback(lambda t: self._on_refresh_done(market, t))
            self._inflight_refreshes[market] = task
        return task

    async def get_dashboard(self, market: str = "IN", force_refresh: bool = False) -> FinanceDashboardResponse:
        mkt = "US" if market.upper() == "US" else "IN"
        if not force_refresh:
            cached = await cache_get_json(f"finance:dashboard:{mkt}")
            if cached:
                return FinanceDashboardResponse(**cached)

            stale = await cache_get_json(f"finance:dashboard:{mkt}:stale")
            if stale:
                self._ensure_refresh_task(mkt)
                return FinanceDashboardResponse(**stale)

        return await asyncio.shield(self._ensure_refresh_task(mkt))

    async def refresh_dashboard(self, market: str = "IN") -> FinanceDashboardResponse:
        mkt = "US" if market.upper() == "US" else "IN"
        cache_key = f"finance:dashboard:{mkt}"
        sector_specs = _SECTOR_UNIVERSE[mkt]
        watchlist_syms = _WATCHLIST_SYMBOLS[mkt]

        top_raw, sector_raw, crypto_raw, news_items, predictions = await asyncio.gather(
            asyncio.gather(*[_safe_quote(s) for s in _TOP_ASSETS[mkt]]),
            asyncio.gather(*[_safe_quote(s[:5], include_history=(s[0] in watchlist_syms)) for s in sector_specs]),
            asyncio.gather(*[_safe_quote(s) for s in _CRYPTO_SPECS]),
            finance_news_service.get_news(mkt, force_refresh=False),
            _fetch_predictions(),
        )

        top_assets = [q for q in top_raw if q is not None]
        crypto_overview = [q for q in crypto_raw if q is not None]

        watchlist: list[StockQuote] = []
        heatmap: list[HeatmapTileItem] = []
        sector_quotes: list[StockQuote] = []

        for spec, quote in zip(sector_specs, sector_raw):
            if quote is None:
                continue
            sector_quotes.append(quote)
            if quote.symbol in watchlist_syms:
                watchlist.append(quote)
            heatmap.append(
                HeatmapTileItem(
                    symbol=quote.symbol,
                    name=spec[1],
                    sector=spec[5],
                    currency=quote.currency,
                    current_price=quote.current_price,
                    percent_change=quote.percent_change,
                    market_cap=max(float(quote.market_cap or 1.0), 1.0),
                    is_positive=quote.is_positive,
                )
            )

        sorted_desc = sorted(sector_quotes, key=lambda q: q.percent_change, reverse=True)
        gainers = [_to_mover(q) for q in sorted_desc[:5]]
        losers = [_to_mover(q) for q in sorted(sector_quotes, key=lambda q: q.percent_change)[:5]]

        status_val, ttl = market_cache.compute_market_status_and_ttl("NSE" if mkt == "IN" else "NASDAQ")
        dash_ttl = 180 if ttl <= 60 else 900
        summaries = await _fetch_cached_summaries(
            mkt,
            top_assets,
            news_items,
            ttl_seconds=dash_ttl,
            force_refresh=False,
        )
        now_ist = market_cache.get_ist_now()

        dashboard = FinanceDashboardResponse(
            market=mkt,
            market_status=status_val,
            sentiment=_derive_sentiment(top_assets),
            updated_at_label=f"Updated {now_ist.strftime('%d %b %Y, %H:%M IST')}",
            timestamp_ist=now_ist.strftime("%d %b %Y, IST"),
            top_assets=top_assets,
            watchlist=watchlist,
            summaries=summaries,
            predictions=predictions,
            heatmap=heatmap,
            gainers=gainers,
            losers=losers,
            crypto_overview=crypto_overview,
            news=news_items,
        )

        stale_key = f"{cache_key}:stale"
        if not top_assets and not watchlist:
            stale_raw = await cache_get_json(stale_key)
            return FinanceDashboardResponse(**stale_raw) if stale_raw else dashboard

        payload_json = dashboard.model_dump_json()
        await cache_set_json(cache_key, payload_json, dash_ttl)
        await cache_set_json(stale_key, payload_json, 86400)
        return dashboard


finance_dashboard_service = FinanceDashboardService()
