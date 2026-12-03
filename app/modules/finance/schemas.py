"""
app/modules/finance/schemas.py
Enterprise Silicon Valley Market Data Schema
Defines strict, immutable models for financial equities, indices, and quotes.
"""

from enum import Enum
from typing import Literal, Optional
from pydantic import BaseModel, Field


class MarketStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    PRE_MARKET = "PRE_MARKET"
    AFTER_HOURS = "AFTER_HOURS"


class AssetType(str, Enum):
    EQUITY = "EQUITY"
    INDEX = "INDEX"
    ETF = "ETF"
    CRYPTO = "CRYPTO"
    COMMODITY = "COMMODITY"
    CURRENCY = "CURRENCY"


class StockQuote(BaseModel):
    """
    Standardized, normalized market quote model across NSE, BSE, US & Global exchanges.
    """
    symbol: str = Field(..., description="Canonical exchange ticker (e.g. RELIANCE.NS, ^NSEI, AAPL)")
    name: str = Field(..., description="Full legal company or asset name")
    exchange: str = Field(..., description="Primary trading exchange (e.g. NSE, BSE, NASDAQ, NYSE, INDEX)")
    currency: str = Field(default="INR", description="Trading currency (e.g. INR, USD)")
    asset_type: AssetType = Field(default=AssetType.EQUITY)

    # Core Pricing Metrics
    current_price: float = Field(..., description="Last traded price (LTP)")
    previous_close: Optional[float] = None
    open_price: Optional[float] = None
    day_high: Optional[float] = None
    day_low: Optional[float] = None

    # Performance
    change: float = Field(default=0.0, description="Absolute price change from previous close")
    percent_change: float = Field(default=0.0, description="Percentage change from previous close")
    is_positive: bool = Field(default=True, description="True if price is up or unchanged")

    # Volume & Valuation
    volume: Optional[int] = None
    fifty_two_week_high: Optional[float] = None
    fifty_two_week_low: Optional[float] = None
    pe_ratio: Optional[float] = None
    market_cap: Optional[float] = None
    market_cap_formatted: Optional[str] = None

    # Temporal & Status Metadata
    market_status: MarketStatus = Field(default=MarketStatus.CLOSED)
    timestamp_ist: str = Field(..., description="Human-readable timestamp in Indian Standard Time (IST)")
    is_stale: bool = Field(default=False, description="True if data is fallback cached / offline")
    history_points: list["ChartPoint"] = Field(default_factory=list)


class ChartPoint(BaseModel):
    label: str
    price: float


class MarketSummaryItem(BaseModel):
    headline: str
    summary: str


class PredictionItem(BaseModel):
    question: str
    yes_pct: int
    volume_label: str = ""
    url: str = ""


class HeatmapTileItem(BaseModel):
    symbol: str
    name: str
    sector: str
    currency: str = "INR"
    current_price: float
    percent_change: float
    market_cap: float = 1.0
    is_positive: bool = True


class MoverItem(BaseModel):
    symbol: str
    name: str
    exchange: str
    currency: str = "INR"
    current_price: float
    change: float = 0.0
    percent_change: float = 0.0
    is_positive: bool = True


class NewsSourceItem(BaseModel):
    title: str
    publisher: str
    domain: str
    url: str
    favicon: str = ""


class NewsFeedItem(BaseModel):
    slug: str
    title: str
    url: str = ""
    source: str = "Market News"
    published_label: str = ""
    image_url: Optional[str] = None
    source_count: int = 1
    sources: list[NewsSourceItem] = Field(default_factory=list)


class NewsArticleDetail(BaseModel):
    slug: str
    market: str = "IN"
    title: str
    summary_paragraphs: list[str] = Field(default_factory=list)
    published_label: str = ""
    image_url: Optional[str] = None
    source_count: int = 1
    sources: list[NewsSourceItem] = Field(default_factory=list)


class TickerSuggestionItem(BaseModel):
    symbol: str
    name: str
    exchange: str
    currency: str = "INR"
    asset_type: AssetType = AssetType.EQUITY


class FinanceDashboardResponse(BaseModel):
    market: str = "IN"
    market_status: MarketStatus = MarketStatus.CLOSED
    sentiment: str = "Neutral Sentiment"
    updated_at_label: str = ""
    timestamp_ist: str = ""
    top_assets: list[StockQuote] = Field(default_factory=list)
    watchlist: list[StockQuote] = Field(default_factory=list)
    summaries: list[MarketSummaryItem] = Field(default_factory=list)
    predictions: list[PredictionItem] = Field(default_factory=list)
    heatmap: list[HeatmapTileItem] = Field(default_factory=list)
    gainers: list[MoverItem] = Field(default_factory=list)
    losers: list[MoverItem] = Field(default_factory=list)
    crypto_overview: list[StockQuote] = Field(default_factory=list)
    news: list[NewsFeedItem] = Field(default_factory=list)


class FinanceAskTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class FinanceAskRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1200)
    market: Literal["IN", "US"] = "IN"
    history: list[FinanceAskTurn] = Field(default_factory=list, max_length=8)
    context_hint: Optional[str] = Field(default=None, max_length=400)
