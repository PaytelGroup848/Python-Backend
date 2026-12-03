from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import ipaddress
import logging
import re
import socket
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import httpx
from bs4 import BeautifulSoup

from app.modules.discover.providers.base import RawDiscoverArticle

logger = logging.getLogger("discover_rss")

IST = timezone(timedelta(hours=5, minutes=30))
MAX_ARTICLE_AGE_SECONDS = 96 * 3600

_STOPWORDS = frozenset({
    "the", "and", "for", "are", "was", "were", "with", "from", "into", "over",
    "amid", "after", "before", "that", "this", "says", "said", "will", "could",
    "what", "when", "where", "which", "while", "about", "under", "india", "indian",
    "today", "latest", "news", "report", "reports", "live", "update", "updates",
    "watch", "read", "more", "than", "their", "they", "have", "has", "been",
})

# Verified direct publisher official RSS feeds grouped by Discover topic
_TOPIC_FEEDS: dict[str, list[tuple[str, str, str, str]]] = {
    "top": [
        ("https://www.thehindu.com/news/national/feeder/default.rss", "The Hindu", "thehindu.com", "IN"),
        ("https://indianexpress.com/feed/", "Indian Express", "indianexpress.com", "IN"),
        ("https://feeds.bbci.co.uk/news/world/rss.xml", "BBC News", "bbc.com", "GLOBAL"),
    ],
    "tech_science": [
        ("https://feeds.bbci.co.uk/news/technology/rss.xml", "BBC Technology", "bbc.com", "GLOBAL"),
        ("https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "BBC Science", "bbc.com", "GLOBAL"),
        ("https://feeds.arstechnica.com/arstechnica/index", "Ars Technica", "arstechnica.com", "GLOBAL"),
        ("https://www.thehindu.com/sci-tech/feeder/default.rss", "The Hindu Sci-Tech", "thehindu.com", "IN"),
        ("https://www.livemint.com/rss/technology", "Livemint Tech", "livemint.com", "IN"),
        ("https://www.nasa.gov/rss/dyn/breaking_news.rss", "NASA", "nasa.gov", "GLOBAL"),
    ],
    "business": [
        ("https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "Economic Times", "economictimes.indiatimes.com", "IN"),
        ("https://www.thehindubusinessline.com/markets/feeder/default.rss", "BusinessLine", "thehindubusinessline.com", "IN"),
        ("https://www.livemint.com/rss/markets", "Livemint Markets", "livemint.com", "IN"),
        ("https://www.cnbc.com/id/100003114/device/rss/rss.html", "CNBC", "cnbc.com", "GLOBAL"),
    ],
    "arts_culture": [
        ("https://www.thehindu.com/entertainment/art/feeder/default.rss", "The Hindu Art", "thehindu.com", "IN"),
        ("https://indianexpress.com/section/lifestyle/art-and-culture/feed/", "Indian Express", "indianexpress.com", "IN"),
        ("https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml", "BBC Arts", "bbc.com", "GLOBAL"),
    ],
    "sports": [
        ("https://www.thehindu.com/sport/feeder/default.rss", "The Hindu Sport", "thehindu.com", "IN"),
        ("https://feeds.bbci.co.uk/sport/rss.xml", "BBC Sport", "bbc.com", "GLOBAL"),
        ("https://www.espn.com/espn/rss/news", "ESPN", "espn.com", "GLOBAL"),
    ],
    "entertainment": [
        ("https://www.thehindu.com/entertainment/movies/feeder/default.rss", "The Hindu Cinema", "thehindu.com", "IN"),
        ("https://variety.com/feed/", "Variety", "variety.com", "GLOBAL"),
        ("https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml", "BBC Entertainment", "bbc.com", "GLOBAL"),
    ],
}

_ATOM_NS = "{http://www.w3.org/2005/Atom}"


def extract_domain(url: str) -> str:
    try:
        return re.sub(r"^www\.", "", urlparse(url).hostname or "", flags=re.IGNORECASE)
    except Exception:
        return ""


def build_favicon(domain: str) -> str:
    return f"https://www.google.com/s2/favicons?domain={domain}&sz=32" if domain else ""


def is_safe_public_http_url(url: str) -> bool:
    """Rejects non-HTTP schemes and private/loopback/link-local targets before outbound fetches."""
    if not url or not url.startswith(("http://", "https://")):
        return False
    try:
        host = (urlparse(url).hostname or "").strip().lower()
        if not host or host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}:
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
            return all(ipaddress.ip_address(info[4][0]).is_global for info in infos[:3])
    except Exception:
        return False


def format_relative_time(dt: datetime, now_utc: datetime) -> str:
    diff_sec = max(0, int((now_utc - dt.astimezone(timezone.utc)).total_seconds()))
    if diff_sec < 3600:
        return f"{max(1, diff_sec // 60)}m ago"
    if diff_sec < 86400:
        hours = diff_sec // 3600
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    return dt.astimezone(IST).strftime("%d %b, %H:%M IST")


def _clean_html_excerpt(raw: str, max_len: int = 320) -> str:
    clean = " ".join(re.sub(r"<[^>]+>", " ", html.unescape(raw or "")).split())
    return clean[: max_len - 1].rsplit(" ", 1)[0] + "…" if len(clean) > max_len else clean


def _title_keywords(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", title.lower()) if w not in _STOPWORDS}


def _extract_image(el: ET.Element, raw_desc: str) -> str | None:
    for child in el:
        if child.tag.endswith(("enclosure", "content", "thumbnail")):
            url = (child.attrib.get("url") or "").strip()
            if url.startswith(("http://", "https://")):
                return url
    match = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', raw_desc or "", flags=re.IGNORECASE)
    return match.group(1) if match else None


def _parse_pub_date(raw_date: str) -> datetime | None:
    if not raw_date:
        return None
    for parser in (parsedate_to_datetime, lambda v: datetime.fromisoformat(v.replace("Z", "+00:00"))):
        try:
            dt = parser(raw_date)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except Exception:
            continue
    return None


def _parse_feed_entries(
    xml_text: str,
    topic: str,
    publisher: str,
    domain: str,
    region: str,
    provider_name: str,
    now_utc: datetime,
) -> list[RawDiscoverArticle]:
    """Parses RSS 2.0 or Atom feed XML through one normalized entry pipeline."""
    root = ET.fromstring(xml_text)
    rss_items = root.findall("./channel/item")[:14]
    nodes = rss_items or root.findall(f"{_ATOM_NS}entry")[:14]
    is_atom = not rss_items
    now_ts = now_utc.timestamp()

    articles: list[RawDiscoverArticle] = []
    for el in nodes:
        if is_atom:
            title = html.unescape((el.findtext(f"{_ATOM_NS}title") or "").strip())
            link_el = el.find(f"{_ATOM_NS}link")
            link = (link_el.attrib.get("href") or "").strip() if link_el is not None else ""
            raw_desc = el.findtext(f"{_ATOM_NS}summary") or el.findtext(f"{_ATOM_NS}content") or ""
            pub_raw = (el.findtext(f"{_ATOM_NS}updated") or el.findtext(f"{_ATOM_NS}published") or "").strip()
        else:
            title = html.unescape((el.findtext("title") or "").strip())
            link = (el.findtext("link") or "").strip()
            raw_desc = el.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or el.findtext("description") or ""
            pub_raw = (el.findtext("pubDate") or "").strip()

        pub_dt = _parse_pub_date(pub_raw)
        if not title or len(title) < 16 or not link.startswith(("http://", "https://")) or not pub_dt:
            continue
        if (now_ts - pub_dt.timestamp()) > MAX_ARTICLE_AGE_SECONDS:
            continue

        articles.append(
            RawDiscoverArticle(
                topic=topic,
                title=title[:220],
                url=link,
                publisher=publisher,
                domain=extract_domain(link) or domain,
                published_at=pub_dt,
                published_label=format_relative_time(pub_dt, now_utc),
                snippet=_clean_html_excerpt(raw_desc) or title,
                image_url=_extract_image(el, raw_desc),
                region=region,
                keywords=_title_keywords(title),
                provider=provider_name,
            )
        )
    return articles


async def fetch_article_metadata_and_excerpt(client: httpx.AsyncClient, url: str) -> tuple[str | None, list[str]]:
    """Safely fetches OpenGraph image and clean publisher lead paragraphs."""
    if not await asyncio.to_thread(is_safe_public_http_url, url):
        return None, []
    try:
        resp = await client.get(url, timeout=6.0)
        if resp.status_code != 200 or not resp.text:
            return None, []
        soup = BeautifulSoup(resp.text[:150_000], "html.parser")

        og_img = None
        for attr, key in (("property", "og:image"), ("name", "twitter:image")):
            tag = soup.find("meta", attrs={attr: key})
            candidate = str(tag["content"]).strip() if tag and tag.get("content") else ""
            if candidate.startswith(("http://", "https://")):
                og_img = candidate
                break

        paragraphs: list[str] = []
        container = soup.find("article") or soup.find("main") or soup
        for p in container.find_all("p"):
            txt = " ".join(p.get_text(" ", strip=True).split())
            if len(txt) < 65:
                continue
            low = txt.lower()
            if any(noise in low for noise in ("cookie", "subscribe", "sign in", "all rights reserved", "advertisement")):
                continue
            paragraphs.append(txt[:480])
            if len(paragraphs) >= 3:
                break

        return og_img, paragraphs
    except Exception:
        return None, []


class RssDiscoverProvider:
    """Official publisher RSS/Atom provider for zero-cost Discover feeds."""

    provider_name = "rss"

    async def _fetch_feed(
        self,
        client: httpx.AsyncClient,
        topic: str,
        feed_url: str,
        publisher: str,
        domain: str,
        region: str,
        now_utc: datetime,
    ) -> list[RawDiscoverArticle]:
        try:
            resp = await client.get(feed_url)
            if resp.status_code != 200 or not resp.text:
                return []
            return _parse_feed_entries(resp.text, topic, publisher, domain, region, self.provider_name, now_utc)
        except Exception as exc:
            logger.debug("RSS feed fetch skipped (%s): %s", publisher, exc)
            return []

    async def fetch_all_topics(self) -> dict[str, list[RawDiscoverArticle]]:
        now_utc = datetime.now(timezone.utc)
        grouped: dict[str, list[RawDiscoverArticle]] = {k: [] for k in _TOPIC_FEEDS}

        async with httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; PatwatoliDiscoverBot/1.0)"},
        ) as client:
            jobs = [
                (topic, self._fetch_feed(client, topic, url, pub, dom, reg, now_utc))
                for topic, feeds in _TOPIC_FEEDS.items()
                for url, pub, dom, reg in feeds
            ]
            results = await asyncio.gather(*[coro for _, coro in jobs], return_exceptions=True)
            for (topic, _), res in zip(jobs, results):
                if isinstance(res, list):
                    grouped[topic].extend(res)

            need_img = [
                art
                for articles in grouped.values()
                for art in sorted(articles, key=lambda a: a.published_at, reverse=True)[:8]
                if not art.image_url
            ][:12]

            if need_img:
                sem = asyncio.Semaphore(6)

                async def _enrich(art: RawDiscoverArticle) -> None:
                    async with sem:
                        og_img, _ = await fetch_article_metadata_and_excerpt(client, art.url)
                        if og_img:
                            art.image_url = og_img

                await asyncio.gather(*[_enrich(a) for a in need_img], return_exceptions=True)

        return grouped
