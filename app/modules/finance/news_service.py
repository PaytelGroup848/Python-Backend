import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import html
import logging
import re
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import httpx

from app.modules.finance.schemas import NewsArticleDetail, NewsFeedItem, NewsSourceItem
from app.modules.finance.utils import (
    cache_get_json,
    cache_set_json,
    generate_llm_json_list,
)

logger = logging.getLogger("finance_news")

IST = timezone(timedelta(hours=5, minutes=30))
MAX_ARTICLE_AGE_SECONDS = 72 * 3600  # Drop articles older than 72 hours

_STOPWORDS = {
    "the", "and", "for", "are", "was", "were", "with", "from", "into", "over",
    "amid", "after", "before", "that", "this", "says", "said", "will", "could",
    "stock", "stocks", "share", "shares", "market", "markets", "india", "indian",
    "today", "latest", "news", "report", "reports", "live", "update", "updates",
    "highlights", "why", "what", "how",
}

_BLOCKED_DOMAINS = {
    "facebook.com", "m.facebook.com", "instagram.com", "x.com", "twitter.com",
    "youtube.com", "tiktok.com", "reddit.com", "pinterest.com",
}

_PROMO_MARKERS = (
    "simplify the complexities",
    "kwala intel",
    "sponsored",
    "advertisement",
    "partnered content",
)

_FINANCE_KEYWORDS = (
    "nifty", "sensex", "bse", "nse", "sebi", "rbi", "rupee", "gdp", "inflation",
    "repo", "ipo", "fpi", "fii", "dii", "stock", "stocks", "share", "shares",
    "market", "markets", "equity", "equities", "rally", "slump", "tumble", "plunge",
    "surge", "earning", "earnings", "profit", "revenue", "brokerage", "target",
    "fed", "nasdaq", "dow", "s&p", "treasury", "yield", "bond", "bank", "banks",
    "reliance", "tcs", "infosys", "hdfc", "icici", "adani", "tata", "lic", "mcx",
    "nvidia", "apple", "microsoft", "tesla", "crude", "oil", "gold", "crypto",
    "bitcoin", "rate", "tariff", "investors", "benchmark", "index",
)

_DIRECT_PUBLISHER_FEEDS: dict[str, list[tuple[str, str, str]]] = {
    "IN": [
        (
            "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
            "The Economic Times",
            "economictimes.indiatimes.com",
        ),
        (
            "https://www.thehindubusinessline.com/markets/feeder/default.rss",
            "BusinessLine",
            "thehindubusinessline.com",
        ),
    ],
    "US": [],
}

_RSS_QUERIES: dict[str, list[tuple[str, str]]] = {
    "IN": [
        ("(site:moneycontrol.com+OR+site:kotakneo.com)+stock+market+OR+nifty+when:2d", "hl=en-IN&gl=IN&ceid=IN:en"),
        ("NIFTY+Sensex+stock+market+India+when:2d", "hl=en-IN&gl=IN&ceid=IN:en"),
        ("Reliance+TCS+Infosys+HDFC+Bank+NSE+when:2d", "hl=en-IN&gl=IN&ceid=IN:en"),
    ],
    "US": [
        ("S%26P+500+Nasdaq+Dow+Wall+Street+when:2d", "hl=en-US&gl=US&ceid=US:en"),
        ("Nvidia+Apple+Microsoft+Tesla+earnings+when:2d", "hl=en-US&gl=US&ceid=US:en"),
        ("Federal+Reserve+inflation+treasury+yields+when:2d", "hl=en-US&gl=US&ceid=US:en"),
    ],
}

_YF_IMAGE_TICKERS = {
    "IN": ("RELIANCE.NS", "INFY.NS", "HDFCBANK.NS"),
    "US": ("^GSPC", "NVDA", "AAPL"),
}


@dataclass
class _RawArticle:
    title: str
    url: str
    publisher: str
    domain: str
    published_ts: float
    published_label: str
    snippet: str
    image_url: str | None
    keywords: set[str]


def _extract_domain(url: str) -> str:
    try:
        host = urlparse(url).hostname or ""
        return re.sub(r"^www\.", "", host, flags=re.IGNORECASE)
    except Exception:
        return ""


def _build_favicon(domain: str) -> str:
    return f"https://www.google.com/s2/favicons?domain={domain}&sz=32" if domain else ""


def _strip_html(raw: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))
    return " ".join(clean.split())[:260]


def _title_keywords(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", title.lower())
    return {w for w in words if w not in _STOPWORDS}


def _slug_for_title(title: str) -> str:
    return hashlib.sha1(title.strip().lower().encode("utf-8")).hexdigest()[:12]


def _format_relative_or_ist(dt: datetime, now_utc: datetime) -> str:
    diff_sec = max(0, int((now_utc - dt.astimezone(timezone.utc)).total_seconds()))
    if diff_sec < 3600:
        mins = max(1, diff_sec // 60)
        return f"{mins}m ago"
    if diff_sec < 24 * 3600:
        return f"{diff_sec // 3600}h ago"
    return dt.astimezone(IST).strftime("%d %b, %H:%M IST")


def _is_valid_fresh_article(title: str, domain: str, pub_ts: float, now_ts: float) -> bool:
    if not title or len(title) < 15:
        return False
    if domain in _BLOCKED_DOMAINS:
        return False
    low = title.lower()
    if any(marker in low for marker in _PROMO_MARKERS):
        return False
    if not any(kw in low for kw in _FINANCE_KEYWORDS):
        return False
    if pub_ts <= 0 or (now_ts - pub_ts) > MAX_ARTICLE_AGE_SECONDS:
        return False
    return True


async def _fetch_rss_feed(
    client: httpx.AsyncClient,
    url: str,
    now_utc: datetime,
    default_publisher: str | None = None,
    default_domain: str | None = None,
) -> list[_RawArticle]:
    """Parses direct publisher RSS or Google News RSS XML into normalized fresh articles."""
    items: list[_RawArticle] = []
    now_ts = now_utc.timestamp()
    try:
        resp = await client.get(url)
        if resp.status_code != 200 or not resp.text:
            return items
        root = ET.fromstring(resp.text)
        for el in root.findall("./channel/item")[:14]:
            raw_title = (el.findtext("title") or "").strip()
            link = (el.findtext("link") or "").strip()
            pub_date = (el.findtext("pubDate") or "").strip()
            desc = _strip_html(el.findtext("description") or "")
            source_el = el.find("source")
            publisher = (
                source_el.text.strip()
                if source_el is not None and source_el.text
                else (default_publisher or "Market News")
            )
            source_home = source_el.attrib.get("url", "") if source_el is not None else ""
            domain = _extract_domain(source_home) or default_domain or _extract_domain(link)
            title = (
                raw_title.rsplit(" - ", 1)[0].strip()
                if default_publisher is None and " - " in raw_title
                else raw_title
            )
            if not link or not pub_date:
                continue

            try:
                dt = parsedate_to_datetime(pub_date)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                pub_ts = dt.timestamp()
                pub_lbl = _format_relative_or_ist(dt, now_utc)
            except Exception:
                continue

            if not _is_valid_fresh_article(title, domain, pub_ts, now_ts):
                continue

            enc = el.find("enclosure")
            media = el.find("{http://search.yahoo.com/mrss/}content")
            img_url = (
                (enc.attrib.get("url") if enc is not None else None)
                or (media.attrib.get("url") if media is not None else None)
            )
            if img_url and not str(img_url).startswith(("http://", "https://")):
                img_url = None

            items.append(
                _RawArticle(
                    title=title[:150],
                    url=link,
                    publisher=publisher[:40],
                    domain=domain,
                    published_ts=pub_ts,
                    published_label=pub_lbl,
                    snippet=desc,
                    image_url=img_url,
                    keywords=_title_keywords(title),
                )
            )
    except Exception as exc:
        logger.debug("RSS fetch failed for %s: %s", url, exc)
    return items


def _fetch_yf_news_batch_sync(symbols: tuple[str, ...], now_utc: datetime) -> list[_RawArticle]:
    items: list[_RawArticle] = []
    now_ts = now_utc.timestamp()
    try:
        import yfinance as yf
        for sym in symbols:
            raw_news = getattr(yf.Ticker(sym), "news", None) or []
            for entry in raw_news[:4]:
                content = entry.get("content") if isinstance(entry.get("content"), dict) else entry
                title = (content.get("title") or "").strip()
                link = (
                    (content.get("canonicalUrl") or {}).get("url")
                    or (content.get("clickThroughUrl") or {}).get("url")
                    or content.get("link")
                    or ""
                )
                publisher = (
                    (content.get("provider") or {}).get("displayName")
                    or entry.get("publisher")
                    or "Yahoo Finance"
                )
                domain = _extract_domain(str(link)) or "finance.yahoo.com"
                pub_raw = str(content.get("pubDate") or "").strip()
                if not pub_raw:
                    continue
                try:
                    dt = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    pub_ts = dt.timestamp()
                    pub_lbl = _format_relative_or_ist(dt, now_utc)
                except Exception:
                    continue

                if not _is_valid_fresh_article(title, domain, pub_ts, now_ts):
                    continue

                thumb = content.get("thumbnail") or entry.get("thumbnail")
                img = None
                if isinstance(thumb, dict):
                    res = thumb.get("resolutions") or []
                    if res:
                        img = res[-1].get("url") or res[0].get("url")
                    elif thumb.get("originalUrl"):
                        img = thumb.get("originalUrl")

                items.append(
                    _RawArticle(
                        title=title[:150],
                        url=str(link),
                        publisher=str(publisher)[:40],
                        domain=domain,
                        published_ts=pub_ts,
                        published_label=pub_lbl,
                        snippet=_strip_html(str(content.get("summary") or "")),
                        image_url=img,
                        keywords=_title_keywords(title),
                    )
                )
    except Exception:
        pass
    return items


def _cluster_articles(
    raw_items: list[_RawArticle],
    now_ts: float,
    max_clusters: int = 15,
) -> list[tuple[NewsFeedItem, list[str]]]:
    """Groups newest-first articles covering the same story into multi-source clusters."""
    # Sort strictly newest-first so every cluster's lead headline is the latest available report
    ordered = sorted(raw_items, key=lambda a: a.published_ts, reverse=True)
    clusters: list[dict] = []

    for art in ordered:
        matched = None
        for cl in clusters:
            overlap = len(art.keywords & cl["keywords"])
            if overlap >= 2:
                matched = cl
                break

        source_obj = NewsSourceItem(
            title=art.title,
            publisher=art.publisher,
            domain=art.domain,
            url=art.url,
            favicon=_build_favicon(art.domain),
        )

        if matched is not None:
            matched["keywords"] |= art.keywords
            if art.domain not in matched["seen_domains"]:
                matched["seen_domains"].add(art.domain)
                matched["sources"].append(source_obj)
            if art.snippet and art.snippet not in matched["snippets"]:
                matched["snippets"].append(art.snippet)
            # Attach photo only when image-bearing report shares strong topic overlap (>=3 tokens)
            if not matched["image_url"] and art.image_url and len(art.keywords & matched["lead_keywords"]) >= 3:
                matched["image_url"] = art.image_url
        else:
            clusters.append(
                {
                    "lead": art,
                    "lead_keywords": set(art.keywords),
                    "keywords": set(art.keywords),
                    "seen_domains": {art.domain},
                    "sources": [source_obj],
                    "snippets": [art.snippet] if art.snippet else [],
                    "image_url": art.image_url,
                }
            )

    # Prioritize stories from last 24h first, then multi-source breadth, then latest timestamp
    clusters.sort(
        key=lambda c: (
            1 if (now_ts - c["lead"].published_ts) <= 24 * 3600 else 0,
            len(c["sources"]),
            c["lead"].published_ts,
        ),
        reverse=True,
    )

    result: list[tuple[NewsFeedItem, list[str]]] = []
    for cl in clusters[:max_clusters]:
        lead: _RawArticle = cl["lead"]
        sources: list[NewsSourceItem] = cl["sources"][:8]
        item = NewsFeedItem(
            slug=_slug_for_title(lead.title),
            title=lead.title,
            url=lead.url,
            source=lead.publisher,
            published_label=lead.published_label,
            image_url=cl["image_url"],
            source_count=len(sources),
            sources=sources,
        )
        result.append((item, cl["snippets"][:6]))
    return result


class FinanceNewsService:
    """Handles clustered finance news feeds and on-demand in-app brief synthesis."""

    async def get_news(self, market: str = "IN", force_refresh: bool = False) -> list[NewsFeedItem]:
        mkt = "US" if market.upper() == "US" else "IN"
        cache_key = f"finance:news:{mkt}"
        cluster_key = f"finance:news:clusters:{mkt}"

        if not force_refresh:
            cached = await cache_get_json(cache_key)
            if cached:
                return [NewsFeedItem(**i) for i in cached]

        now_utc = datetime.now(timezone.utc)
        direct_specs = _DIRECT_PUBLISHER_FEEDS.get(mkt, [])
        query_urls = [
            f"https://news.google.com/rss/search?q={q}&{loc}"
            for q, loc in _RSS_QUERIES[mkt]
        ]

        async with httpx.AsyncClient(
            timeout=4.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            rss_batches = await asyncio.gather(
                *[
                    _fetch_rss_feed(client, url, now_utc, pub, dom)
                    for url, pub, dom in direct_specs
                ],
                *[_fetch_rss_feed(client, url, now_utc) for url in query_urls],
            )

        try:
            yf_items = await asyncio.wait_for(
                asyncio.to_thread(_fetch_yf_news_batch_sync, _YF_IMAGE_TICKERS[mkt], now_utc),
                timeout=4.0,
            )
        except Exception:
            yf_items = []

        combined: list[_RawArticle] = []
        seen_titles: set[str] = set()
        for batch in [*rss_batches, yf_items]:
            for art in batch:
                key = art.title.lower()[:55]
                if key not in seen_titles:
                    seen_titles.add(key)
                    combined.append(art)

        clustered = _cluster_articles(combined, now_ts=now_utc.timestamp(), max_clusters=15)
        feed_items = [pair[0] for pair in clustered]
        cluster_meta = {
            pair[0].slug: {"item": pair[0].model_dump(), "snippets": pair[1], "market": mkt}
            for pair in clustered
        }

        if feed_items:
            await cache_set_json(cache_key, [i.model_dump() for i in feed_items], 600)
            await cache_set_json(cluster_key, cluster_meta, 86400)
        return feed_items

    async def get_article_detail(self, slug: str, market: str = "IN") -> NewsArticleDetail | None:
        clean_slug = slug.strip()
        if not clean_slug:
            return None

        article_cache_key = f"finance:article:{clean_slug}"
        cached_art = await cache_get_json(article_cache_key)
        if cached_art:
            return NewsArticleDetail(**cached_art)

        entry = None
        markets_to_check = ["IN", "US"] if market.upper() == "IN" else ["US", "IN"]
        for mkt in markets_to_check:
            parsed = await cache_get_json(f"finance:news:clusters:{mkt}")
            if parsed and clean_slug in parsed:
                entry = parsed[clean_slug]
                break

        if entry is None:
            await self.get_news(market)
            refreshed = await cache_get_json(
                f"finance:news:clusters:{'US' if market.upper() == 'US' else 'IN'}"
            )
            if refreshed:
                entry = refreshed.get(clean_slug)

        if not entry:
            return None

        item = NewsFeedItem(**entry["item"])
        snippets: list[str] = entry.get("snippets") or []
        mkt = entry.get("market") or market.upper()

        paragraphs = await self._synthesize_brief(item, snippets)
        detail = NewsArticleDetail(
            slug=item.slug,
            market=mkt,
            title=item.title,
            summary_paragraphs=paragraphs,
            published_label=item.published_label,
            image_url=item.image_url,
            source_count=item.source_count,
            sources=item.sources,
        )

        await cache_set_json(article_cache_key, detail.model_dump_json(), 1800)
        return detail

    @staticmethod
    async def _synthesize_brief(item: NewsFeedItem, snippets: list[str]) -> list[str]:
        try:
            source_lines = "\n".join(
                f"- [{s.publisher}] {s.title}" for s in item.sources[:6]
            )
            snippet_lines = "\n".join(f"- {sn}" for sn in snippets[:4] if sn)
            prompt = (
                "Write a neutral, factual 2-paragraph news brief summarizing ONLY the headlines and snippets below. "
                "Do not invent figures, dates, or quotes not present below. "
                "Return ONLY a JSON array of 2 strings (one per paragraph).\n"
                f"Lead headline: {item.title}\n"
                f"Sources:\n{source_lines}\n"
                f"Snippets:\n{snippet_lines}"
            )
            parsed = await generate_llm_json_list(prompt, temperature=0.2)
            paras = [str(p).strip() for p in parsed[:3] if str(p).strip()]
            if paras:
                return paras
        except Exception as exc:
            logger.warning("News brief synthesis fallback for %s: %s", item.slug, exc)

        fallback_lines = [s.title for s in item.sources[:3] if s.title]
        joined = ". ".join(fallback_lines) if fallback_lines else item.title
        return [
            f"{joined}.",
            f"Covered by {item.source_count} publisher(s) including {', '.join(s.publisher for s in item.sources[:4])}. Open the source cards below to read full publisher coverage.",
        ]


finance_news_service = FinanceNewsService()
