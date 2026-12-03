from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class DiscoverTopicMeta(BaseModel):
    key: str
    label: str
    description: str


class DiscoverSourceItem(BaseModel):
    title: str
    publisher: str
    domain: str
    url: str
    favicon: str
    snippet: str = ""
    published_label: str = ""


class DiscoverStoryItem(BaseModel):
    slug: str
    topic: str
    topic_label: str
    title: str
    summary: str
    canonical_url: str
    image_url: Optional[str] = None
    primary_publisher: str
    source_count: int = 1
    published_label: str
    published_at_iso: str
    provider: str = "rss"
    sources: list[DiscoverSourceItem] = Field(default_factory=list)


class DiscoverStoryDetail(DiscoverStoryItem):
    summary_paragraphs: list[str] = Field(default_factory=list)
    article_excerpt: str = ""


class WeatherDayForecast(BaseModel):
    date_iso: str
    day_name: str
    temp_max_c: float
    temp_min_c: float
    weather_code: int
    condition: str


class DiscoverWeatherResponse(BaseModel):
    city: str
    country: str = ""
    latitude: float
    longitude: float
    temp_c: float
    temp_max_c: float
    temp_min_c: float
    weather_code: int
    condition: str
    forecast: list[WeatherDayForecast] = Field(default_factory=list)


class DiscoverMarketMiniItem(BaseModel):
    symbol: str
    name: str
    currency: str
    current_price: float
    change: float
    percent_change: float
    is_positive: bool
    history_prices: list[float] = Field(default_factory=list)


class DiscoverFeedResponse(BaseModel):
    topic: str
    topics_filter: list[str] = Field(default_factory=list)
    updated_at_label: str
    provider: str = "rss"
    featured: Optional[DiscoverStoryItem] = None
    stories: list[DiscoverStoryItem] = Field(default_factory=list)
    topics: list[DiscoverTopicMeta] = Field(default_factory=list)
    weather: Optional[DiscoverWeatherResponse] = None
    market_outlook: list[DiscoverMarketMiniItem] = Field(default_factory=list)
