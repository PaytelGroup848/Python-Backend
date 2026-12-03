from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.modules.discover.schemas import DiscoverTopicMeta

DISCOVER_TOPICS: tuple[DiscoverTopicMeta, ...] = (
    DiscoverTopicMeta(
        key="tech_science",
        label="Tech & Science",
        description="Breakthroughs in AI, engineering, space, and scientific research",
    ),
    DiscoverTopicMeta(
        key="business",
        label="Business",
        description="Markets, corporate earnings, policy, and global economy",
    ),
    DiscoverTopicMeta(
        key="arts_culture",
        label="Arts & Culture",
        description="Design, literature, heritage, exhibitions, and cultural commentary",
    ),
    DiscoverTopicMeta(
        key="sports",
        label="Sports",
        description="Live tournaments, cricket, football, and major sporting events",
    ),
    DiscoverTopicMeta(
        key="entertainment",
        label="Entertainment",
        description="Cinema, streaming releases, music, and creator spotlights",
    ),
)

TOPIC_LABEL_MAP: dict[str, str] = {
    "top": "Top",
    **{t.key: t.label for t in DISCOVER_TOPICS},
}


@dataclass
class RawDiscoverArticle:
    topic: str
    title: str
    url: str
    publisher: str
    domain: str
    published_at: datetime
    published_label: str
    snippet: str
    image_url: str | None = None
    region: str = "IN"
    keywords: set[str] = field(default_factory=set)
    provider: str = "rss"


class DiscoverNewsProvider(Protocol):
    """Uniform contract allowing RSS or licensed commercial API providers to be swapped cleanly."""

    provider_name: str

    async def fetch_all_topics(self) -> dict[str, list[RawDiscoverArticle]]:
        ...


def get_discover_provider() -> DiscoverNewsProvider:
    """Selects active Discover news provider from environment configuration."""
    selected = os.getenv("DISCOVER_NEWS_PROVIDER", "rss").strip().lower()
    if selected == "rss":
        from app.modules.discover.providers.rss_provider import RssDiscoverProvider

        return RssDiscoverProvider()
    # Clean fallback to official RSS until an additional provider key is configured
    from app.modules.discover.providers.rss_provider import RssDiscoverProvider

    return RssDiscoverProvider()
