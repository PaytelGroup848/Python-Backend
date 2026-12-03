from datetime import datetime, timezone
import pytest

from app.db.database import AsyncSessionLocal, engine
from app.modules.discover.providers.base import (
    DISCOVER_TOPICS,
    RawDiscoverArticle,
    get_discover_provider,
)
from app.modules.discover.providers.rss_provider import is_safe_public_http_url
from app.modules.discover.service import _cluster_topic_articles, discover_service
from app.modules.discover.weather_service import discover_weather_service


def test_discover_provider_and_clustering():
    provider = get_discover_provider()
    assert provider.provider_name == "rss"
    assert [t.key for t in DISCOVER_TOPICS] == [
        "tech_science",
        "business",
        "arts_culture",
        "sports",
        "entertainment",
    ]

    assert is_safe_public_http_url("http://127.0.0.1:8000/secret") is False
    assert is_safe_public_http_url("file:///etc/passwd") is False

    now = datetime.now(timezone.utc)
    raw = [
        RawDiscoverArticle(
            topic="tech_science",
            title="ISRO launches next-gen orbital observation satellite from Sriharikota",
            url="https://example.org/story-a",
            publisher="Publisher A",
            domain="example.org",
            published_at=now,
            published_label="5m ago",
            snippet="Short snippet.",
            image_url=None,
            keywords={"isro", "launches", "orbital", "observation", "satellite", "sriharikota"},
        ),
        RawDiscoverArticle(
            topic="tech_science",
            title="ISRO satellite mission lifts off from Sriharikota orbital launchpad",
            url="https://example.net/story-b",
            publisher="Publisher B",
            domain="example.net",
            published_at=now,
            published_label="6m ago",
            snippet="Longer detailed snippet from a second independent publisher covering the launch.",
            image_url="https://example.net/cover.jpg",
            keywords={"isro", "satellite", "mission", "sriharikota", "orbital", "launchpad"},
        ),
    ]
    rows = _cluster_topic_articles("tech_science", raw, now)
    assert len(rows) == 1
    assert rows[0]["source_count"] == 2
    assert rows[0]["image_url"] == "https://example.net/cover.jpg"


@pytest.mark.asyncio
async def test_discover_weather_and_persisted_feed():
    weather = await discover_weather_service.get_weather("New Delhi")
    assert weather is not None
    assert weather.city
    assert len(weather.forecast) >= 3

    try:
        async with AsyncSessionLocal() as db:
            feed = await discover_service.get_feed(db=db, topic="top", limit=12, city="New Delhi")
            assert feed.provider == "rss"
            assert feed.featured is not None
            assert len(feed.stories) >= 4
            assert len(feed.topics) == 5

            detail = await discover_service.get_story_detail(db=db, slug=feed.featured.slug)
            assert detail is not None
            assert detail.canonical_url.startswith("http")
            assert len(detail.summary_paragraphs) >= 1
    finally:
        await engine.dispose()
