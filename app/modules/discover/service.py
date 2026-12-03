from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from typing import Any, Optional

import httpx
from sqlalchemy import delete, desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.discover.models import DiscoverStory
from app.modules.discover.providers.base import (
    DISCOVER_TOPICS,
    TOPIC_LABEL_MAP,
    RawDiscoverArticle,
    get_discover_provider,
)
from app.modules.discover.providers.rss_provider import (
    IST,
    build_favicon,
    fetch_article_metadata_and_excerpt,
    format_relative_time,
)
from app.modules.discover.schemas import (
    DiscoverFeedResponse,
    DiscoverMarketMiniItem,
    DiscoverSourceItem,
    DiscoverStoryDetail,
    DiscoverStoryItem,
)
from app.modules.discover.weather_service import discover_weather_service
from app.modules.finance.utils import cache_get_json, cache_set_json, generate_llm_json_list

logger = logging.getLogger("discover_service")

_SYNC_INTERVAL_SECONDS = 1200
_STORY_RETENTION_DAYS = 7
_VALID_TOPICS = frozenset({"top", *{t.key for t in DISCOVER_TOPICS}})
_sync_lock = asyncio.Lock()


def _story_slug(topic: str, title: str) -> str:
    return hashlib.sha1(f"{topic}:{title.strip().lower()}".encode("utf-8")).hexdigest()[:12]


def _cluster_topic_articles(
    topic: str,
    raw_items: list[RawDiscoverArticle],
    now_utc: datetime,
    max_clusters: int = 16,
) -> list[dict[str, Any]]:
    clusters: list[dict[str, Any]] = []
    for art in sorted(raw_items, key=lambda a: a.published_at, reverse=True):
        matched = next((cl for cl in clusters if len(art.keywords & cl["keywords"]) >= 2), None)
        if matched is None:
            if len(clusters) < max_clusters:
                clusters.append({"lead": art, "articles": [art], "keywords": set(art.keywords)})
            continue

        if art.domain not in {a.domain for a in matched["articles"]} and len(matched["articles"]) < 8:
            matched["articles"].append(art)
        if not matched["lead"].image_url and art.image_url:
            matched["lead"].image_url = art.image_url
        if len(art.snippet or "") > len(matched["lead"].snippet or ""):
            matched["lead"].snippet = art.snippet

    rows: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    for cl in clusters:
        lead: RawDiscoverArticle = cl["lead"]
        slug = _story_slug(topic, lead.title)
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)

        sources = [
            DiscoverSourceItem(
                title=a.title,
                publisher=a.publisher,
                domain=a.domain,
                url=a.url,
                favicon=build_favicon(a.domain),
                snippet=a.snippet,
                published_label=a.published_label,
            ).model_dump()
            for a in cl["articles"]
        ]
        rows.append({
            "slug": slug,
            "topic": topic,
            "region": lead.region,
            "title": lead.title,
            "summary": lead.snippet or lead.title,
            "canonical_url": lead.url,
            "image_url": lead.image_url,
            "primary_publisher": lead.publisher,
            "source_count": len(sources),
            "sources_json": sources,
            "provider": lead.provider,
            "published_at": lead.published_at,
            "fetched_at": now_utc,
        })
    return rows


def _row_to_item(row: DiscoverStory, now_utc: datetime) -> DiscoverStoryItem:
    pub_dt = row.published_at.replace(tzinfo=timezone.utc) if row.published_at.tzinfo is None else row.published_at
    sources = [DiscoverSourceItem(**s) for s in (row.sources_json or []) if isinstance(s, dict)]
    return DiscoverStoryItem(
        slug=row.slug,
        topic=row.topic,
        topic_label=TOPIC_LABEL_MAP.get(row.topic, "Top"),
        title=row.title,
        summary=row.summary,
        canonical_url=row.canonical_url,
        image_url=row.image_url,
        primary_publisher=row.primary_publisher,
        source_count=max(1, row.source_count or len(sources)),
        published_label=format_relative_time(pub_dt, now_utc),
        published_at_iso=pub_dt.astimezone(timezone.utc).isoformat(),
        provider=row.provider or "rss",
        sources=sources,
    )


async def _load_market_outlook() -> list[DiscoverMarketMiniItem]:
    cached = await cache_get_json("discover:market_outlook:v1")
    if isinstance(cached, list) and cached:
        return [DiscoverMarketMiniItem(**item) for item in cached]

    items: list[DiscoverMarketMiniItem] = []
    try:
        from app.modules.finance.dashboard_service import finance_dashboard_service

        dashes = await asyncio.gather(
            finance_dashboard_service.get_dashboard("US"),
            finance_dashboard_service.get_dashboard("IN"),
            return_exceptions=True,
        )
        picks = [asset for d in dashes if not isinstance(d, BaseException) and d for asset in (d.top_assets or [])[:2]]
        for a in picks[:4]:
            items.append(DiscoverMarketMiniItem(
                symbol=a.symbol,
                name=a.name,
                currency=a.currency,
                current_price=a.current_price,
                change=a.change,
                percent_change=a.percent_change,
                is_positive=a.is_positive,
                history_prices=[float(p.price) for p in (a.history_points or [])[-16:]],
            ))
        if items:
            await cache_set_json("discover:market_outlook:v1", [i.model_dump() for i in items], 300)
    except Exception as exc:
        logger.debug("Market outlook widget skipped: %s", exc)
    return items


class DiscoverService:
    """Persisted multi-topic Discover aggregator with RSS/paid provider adapter."""

    async def sync_from_provider(self, db: AsyncSession) -> int:
        async with _sync_lock:
            now_utc = datetime.now(timezone.utc)
            grouped = await get_discover_provider().fetch_all_topics()
            all_rows = [
                row
                for topic, raw_articles in grouped.items()
                if raw_articles
                for row in _cluster_topic_articles(topic, raw_articles, now_utc)
            ]
            if not all_rows:
                return 0

            for row in all_rows:
                stmt = (
                    pg_insert(DiscoverStory)
                    .values(**row, summary_paragraphs_json=[])
                    .on_conflict_do_update(
                        index_elements=[DiscoverStory.slug],
                        set_={
                            "summary": row["summary"],
                            "canonical_url": row["canonical_url"],
                            "image_url": row["image_url"] or DiscoverStory.image_url,
                            "primary_publisher": row["primary_publisher"],
                            "source_count": row["source_count"],
                            "sources_json": row["sources_json"],
                            "provider": row["provider"],
                            "published_at": row["published_at"],
                            "fetched_at": row["fetched_at"],
                        },
                    )
                )
                await db.execute(stmt)

            cutoff = now_utc - timedelta(days=_STORY_RETENTION_DAYS)
            await db.execute(delete(DiscoverStory).where(DiscoverStory.published_at < cutoff))
            await db.commit()
            return len(all_rows)

    async def _ensure_fresh_stories(self, db: AsyncSession) -> None:
        latest = (
            await db.execute(select(DiscoverStory.fetched_at).order_by(desc(DiscoverStory.fetched_at)).limit(1))
        ).scalar_one_or_none()
        if latest is not None:
            ts = latest.replace(tzinfo=timezone.utc) if latest.tzinfo is None else latest
            if (datetime.now(timezone.utc) - ts).total_seconds() < _SYNC_INTERVAL_SECONDS:
                return
        await self.sync_from_provider(db)

    async def get_feed(
        self,
        db: AsyncSession,
        topic: str = "top",
        topics_filter: Optional[list[str]] = None,
        limit: int = 18,
        city: Optional[str] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ) -> DiscoverFeedResponse:
        norm_topic = topic.strip().lower() if topic.strip().lower() in _VALID_TOPICS else "top"
        clean_interests = [
            t.strip().lower()
            for t in (topics_filter or [])
            if t.strip().lower() in _VALID_TOPICS and t.strip().lower() != "top"
        ]
        safe_limit = max(4, min(limit, 36))

        await self._ensure_fresh_stories(db)
        now_utc = datetime.now(timezone.utc)

        if norm_topic == "top":
            stmt = select(DiscoverStory).order_by(desc(DiscoverStory.published_at)).limit(safe_limit * 3)
            if clean_interests:
                stmt = (
                    select(DiscoverStory)
                    .where(DiscoverStory.topic.in_(["top", *clean_interests]))
                    .order_by(desc(DiscoverStory.published_at))
                    .limit(safe_limit * 2)
                )
        else:
            stmt = (
                select(DiscoverStory)
                .where(DiscoverStory.topic == norm_topic)
                .order_by(desc(DiscoverStory.published_at))
                .limit(safe_limit + 4)
            )

        rows = list((await db.execute(stmt)).scalars().all())
        if norm_topic == "top" and clean_interests:
            rows.sort(key=lambda r: (1 if r.topic in clean_interests else 0, r.published_at), reverse=True)

        deduped: list[DiscoverStoryItem] = []
        seen_titles: set[str] = set()
        for row in rows:
            t_key = row.title.strip().lower()[:70]
            if t_key not in seen_titles:
                seen_titles.add(t_key)
                deduped.append(_row_to_item(row, now_utc))
                if len(deduped) >= safe_limit + 1:
                    break

        hero_idx = next((i for i, s in enumerate(deduped) if s.image_url), 0)
        featured = deduped[hero_idx] if deduped else None
        stories = [s for i, s in enumerate(deduped) if i != hero_idx][:safe_limit]

        weather, market_outlook = await asyncio.gather(
            discover_weather_service.get_weather(city=city, lat=lat, lon=lon),
            _load_market_outlook(),
        )

        return DiscoverFeedResponse(
            topic=norm_topic,
            topics_filter=clean_interests,
            updated_at_label=f"Updated {now_utc.astimezone(IST).strftime('%d %b %Y, %H:%M IST')}",
            provider=get_discover_provider().provider_name,
            featured=featured,
            stories=stories,
            topics=list(DISCOVER_TOPICS),
            weather=weather,
            market_outlook=market_outlook,
        )

    async def get_story_detail(self, db: AsyncSession, slug: str) -> Optional[DiscoverStoryDetail]:
        clean_slug = slug.strip()
        if not clean_slug:
            return None

        cache_key = f"discover:story:{clean_slug}"
        cached = await cache_get_json(cache_key)
        if isinstance(cached, dict):
            return DiscoverStoryDetail(**cached)

        row = (await db.execute(select(DiscoverStory).where(DiscoverStory.slug == clean_slug).limit(1))).scalar_one_or_none()
        if row is None:
            await self.sync_from_provider(db)
            row = (await db.execute(select(DiscoverStory).where(DiscoverStory.slug == clean_slug).limit(1))).scalar_one_or_none()
        if row is None:
            return None

        base_item = _row_to_item(row, datetime.now(timezone.utc))
        paragraphs = list(row.summary_paragraphs_json or [])
        article_excerpt = row.summary or ""

        if not paragraphs:
            async with httpx.AsyncClient(
                timeout=8.0,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (compatible; PatwatoliDiscoverBot/1.0)"},
            ) as client:
                og_img, extracted_paras = await fetch_article_metadata_and_excerpt(client, row.canonical_url)

            if og_img and not base_item.image_url:
                base_item.image_url = row.image_url = og_img
            if extracted_paras:
                article_excerpt = " ".join(extracted_paras[:2])

            paragraphs = await self._build_story_paragraphs(base_item, extracted_paras)
            row.summary_paragraphs_json = paragraphs
            await db.commit()

        detail = DiscoverStoryDetail(**base_item.model_dump(), summary_paragraphs=paragraphs, article_excerpt=article_excerpt)
        await cache_set_json(cache_key, detail.model_dump(), 1800)
        return detail

    @staticmethod
    async def _build_story_paragraphs(item: DiscoverStoryItem, extracted_paras: list[str]) -> list[str]:
        clean_paras = extracted_paras[:3] if extracted_paras else []
        try:
            source_lines = "\n".join(f"- [{s.publisher}] {s.title}" for s in item.sources[:6])
            snippet_lines = "\n".join(f"- {s.snippet}" for s in item.sources[:4] if s.snippet)
            excerpt_lines = "\n".join(f"- {p}" for p in clean_paras)
            prompt = (
                "Write a neutral, factual 2-paragraph news brief strictly grounded in the headlines, snippets, and excerpts below. "
                "Do not invent dates, figures, or quotes not present below. Return ONLY a JSON array of 2 strings.\n"
                f"Headline: {item.title}\nSources:\n{source_lines}\nSnippets:\n{snippet_lines}\nPublisher Excerpts:\n{excerpt_lines}"
            )
            parsed = await generate_llm_json_list(prompt, temperature=0.2)
            paras = [str(p).strip() for p in parsed[:3] if str(p).strip()]
            if paras:
                return paras
        except Exception as exc:
            logger.debug("Discover story brief synthesis fallback for %s: %s", item.slug, exc)

        if clean_paras:
            return clean_paras
        publishers = ", ".join(s.publisher for s in item.sources[:4] if s.publisher) or item.primary_publisher
        return [item.summary or item.title, f"Reported by {publishers}. Open the original publisher link below for full coverage."]


discover_service = DiscoverService()
