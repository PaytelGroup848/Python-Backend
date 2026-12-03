from __future__ import annotations

import logging
import re
from typing import Any, Dict, List
from urllib.parse import urlparse

logger = logging.getLogger("web_search_service")


_CONVERSATIONAL_LEAD_RE = re.compile(
    r"^(?:(?:hi|hello|hey|ok|okay|bro|bhai|please|pls)\s*,?\s*)*"
    r"(?:(?:can|could|would|will)\s+(?:i|you)\s+(?:please\s+)?(?:get|give|tell|show|share|find|explain)\s+(?:me\s+)?)?"
    r"(?:(?:tell|give|show|find|explain)\s+(?:me\s+)?)?"
    r"(?:(?:the|some)\s+)?(?:(?:more?|mor|brief|full|detailed)\s+)?(?:info|information|details|summary|notes)\s+(?:about|on|of|regarding)\s+",
    flags=re.IGNORECASE,
)


def _sanitize_query(query: str) -> str:
    clean_q = re.sub(
        r"\b(search\s+(the\s+)?web|search\s+online|search\s+internet|google\s+this|browse\s+the\s+web|please|find\s+out)\b",
        "",
        query,
        flags=re.IGNORECASE,
    ).strip()
    clean_q = clean_q.split("\n")[0].strip().strip("\"'*")
    clean_q = re.sub(r"\s+", " ", clean_q).strip()
    if len(clean_q) > 120:
        clean_q = clean_q[:120].strip()
    return clean_q or query.strip()[:100]


def _build_query_candidates(clean_q: str) -> List[str]:
    """Returns ordered query forms: exact sanitized query first, then stripped core topic."""
    candidates = [clean_q]
    stripped = _CONVERSATIONAL_LEAD_RE.sub("", clean_q).strip(" ?.!,-")
    if stripped and stripped.lower() != clean_q.lower():
        candidates.append(stripped)
    return candidates


def _fetch_ddgs_text(ddgs: Any, clean_q: str, max_results: int) -> List[Dict[str, Any]]:
    """Queries DDGS text search across cleaned query candidates and fallback backends."""
    last_exc: Exception | None = None
    attempts: List[tuple[str, str]] = [
        (candidate, "auto") for candidate in _build_query_candidates(clean_q)
    ]
    attempts.append((_build_query_candidates(clean_q)[-1], "yahoo,wikipedia"))

    for candidate, backend in attempts:
        try:
            raw_results = list(ddgs.text(candidate, max_results=max_results, backend=backend))
            if raw_results:
                return raw_results
        except Exception as exc:
            last_exc = exc

    if last_exc is not None:
        logger.warning(f"Live web text search error for '{clean_q}': {last_exc}")
    return []


def _extract_domain(url: str) -> str:
    try:
        host = urlparse(url).hostname or ""
        return re.sub(r"^www\.", "", host, flags=re.IGNORECASE)
    except Exception:
        return ""


def _build_favicon_url(domain: str) -> str:
    if not domain:
        return ""
    return f"https://www.google.com/s2/favicons?domain={domain}&sz=32"


class WebSearchService:
    """Executes resilient live web + image search with structured Perplexity-style metadata."""

    @staticmethod
    def search_with_images(
        query: str,
        max_results: int = 8,
        max_images: int = 8,
    ) -> Dict[str, List[Dict[str, Any]]]:
        clean_q = _sanitize_query(query)
        sources: List[Dict[str, Any]] = []
        images: List[Dict[str, Any]] = []

        try:
            from ddgs import DDGS

            with DDGS() as ddgs:
                raw_results = _fetch_ddgs_text(ddgs, clean_q, max_results=max_results)
                for item in raw_results:
                    title = (item.get("title") or "Web Result").strip()
                    href = (item.get("href") or "").strip()
                    body = (item.get("body") or "").strip()
                    if not href or not (title or body):
                        continue
                    idx = len(sources) + 1
                    domain = _extract_domain(href)
                    sources.append({
                        "id": idx,
                        "index": idx,
                        "title": title,
                        "url": href,
                        "domain": domain,
                        "snippet": body,
                        "favicon": _build_favicon_url(domain),
                    })

                if max_images > 0:
                    try:
                        raw_images = list(ddgs.images(clean_q, max_results=max_images))
                        for img in raw_images:
                            img_url = (img.get("image") or "").strip()
                            thumb_url = (img.get("thumbnail") or img_url).strip()
                            src_url = (img.get("url") or "").strip()
                            title = (img.get("title") or "").strip()
                            if img_url.startswith(("http://", "https://")):
                                images.append({
                                    "title": title,
                                    "url": img_url,
                                    "thumbnail": thumb_url,
                                    "source_url": src_url,
                                    "domain": _extract_domain(src_url or img_url),
                                })
                    except Exception as img_exc:
                        logger.warning(f"Live web image search error for '{clean_q}': {img_exc}")
        except Exception as exc:
            logger.warning(f"WebSearchService initialization error for '{clean_q}': {exc}")

        return {"sources": sources, "images": images}

    @staticmethod
    def search(query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """Backward-compatible text search returning structured source dictionaries."""
        return WebSearchService.search_with_images(
            query=query,
            max_results=max_results,
            max_images=0,
        )["sources"]

    @staticmethod
    def format_search_context(results: List[Dict[str, Any]]) -> str:
        """Formats search results into structured prompt context with numbered citations [1], [2]..."""
        if not results:
            return ""

        lines = ["=== REAL-TIME LIVE WEB SEARCH RESULTS ==="]
        for i, res in enumerate(results, start=1):
            lines.append(f"[{i}] {res['title']}")
            lines.append(f"URL: {res['url']}")
            lines.append(f"Summary: {res['snippet']}\n")
        lines.append("=== END OF WEB SEARCH RESULTS ===")
        lines.append(
            "INSTRUCTIONS: Use the real-time web search results above to answer the user question accurately. "
            "Cite your claims with inline numbers like [1], [2] corresponding to the sources above."
        )
        return "\n".join(lines)


web_search_service = WebSearchService()

__all__ = ["WebSearchService", "web_search_service"]
