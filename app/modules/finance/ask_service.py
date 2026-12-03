from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, AsyncIterator
import uuid

from app.db.database import AsyncSessionLocal
from app.modules.finance.dashboard_service import finance_dashboard_service
from app.modules.finance.finance_service import FinanceService
from app.modules.finance.market_engine import market_engine
from app.modules.finance.schemas import FinanceAskRequest, StockQuote
from app.modules.finance.ticker_resolver import ticker_resolver
from app.modules.provider_runtime.manager.provider_runtime_manager import (
    provider_runtime_manager,
)
from app.modules.usage.services.usage_limit_service import usage_limit_service
from app.services.guest_service import refund_guest_credit, reserve_guest_credit
from app.services.web_search_service import web_search_service

logger = logging.getLogger("finance_ask")

_SYSTEM_PROMPT = (
    "You are Patwatoli Finance AI, a senior equity and market analyst. "
    "Ground numerical prices, percentage changes, and ratios strictly in the REAL-TIME VERIFIED MARKET DATA below. "
    "When comparing multiple stocks or indices, present a crisp markdown comparison table followed by key drivers, risks, and valuation context. "
    "When web sources are supplied, cite factual claims inline using [1], [2], etc. matching the source indices. "
    "At the end of your answer, append a statutory one-line educational disclaimer and a trailing '**💡 Suggestions:**' block with 3 concise follow-up market questions as bullet points."
)


def _sse_event(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _format_dashboard_snapshot(dash: Any) -> str:
    if dash is None:
        return ""
    idx_lines = [
        f"- {a.name} ({a.symbol}): {'₹' if a.currency == 'INR' else '$'}{a.current_price:,.2f} ({'+' if a.is_positive else ''}{a.percent_change:.2f}%)"
        for a in (getattr(dash, "top_assets", None) or [])[:4]
    ]
    summary_lines = [
        f"- {s.headline}: {s.summary}"
        for s in (getattr(dash, "summaries", None) or [])[:3]
    ]
    parts = [
        f"=== ACTIVE MARKET SNAPSHOT ({getattr(dash, 'market', 'IN')}, {getattr(dash, 'sentiment', '')}) ===",
        *idx_lines,
        *summary_lines,
        "=== END MARKET SNAPSHOT ===",
    ]
    return "\n".join(parts) if (idx_lines or summary_lines) else ""


class FinanceAskService:
    """Streams real-time grounded financial analysis directly inside the Finance workspace."""

    @staticmethod
    async def _fetch_quotes(query: str) -> list[StockQuote]:
        entities = await asyncio.to_thread(ticker_resolver.resolve_all_from_query, query, 3)
        if not entities:
            return []
        tasks = [
            market_engine.get_quote(
                symbol=sym,
                display_name=name,
                exchange=exch,
                currency=curr,
                asset_type=atype,
                chart_range="1M",
            )
            for sym, name, exch, curr, atype in entities
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return [q for q in results if isinstance(q, StockQuote)]

    @staticmethod
    def _build_search_query(req: FinanceAskRequest) -> str:
        base = req.query.strip()
        if req.context_hint:
            return f"{req.context_hint.strip()} {base}"[:120]
        if req.market == "IN" and "india" not in base.lower() and "nse" not in base.lower():
            return f"{base} India stock market"[:120]
        return base

    async def stream_ask(
        self,
        req: FinanceAskRequest,
        user_id: int,
        role: str,
    ) -> AsyncIterator[str]:
        request_id = str(uuid.uuid4())
        is_guest = str(role).lower() == "guest"
        reserved_guest = False
        credits_remaining: int | None = None

        if is_guest:
            status, remaining = await reserve_guest_credit(user_id)
            if status != 1:
                yield _sse_event({
                    "type": "error",
                    "code": "guest_quota_exceeded",
                    "detail": "Free guest credits used up. Sign in or register to continue asking Finance AI.",
                    "credits_remaining": 0,
                })
                return
            reserved_guest = True
            credits_remaining = remaining
        else:
            async with AsyncSessionLocal() as db:
                if not await usage_limit_service.check_usage_limit(db, user_id=user_id):
                    yield _sse_event({
                        "type": "error",
                        "code": "plan_limit_exceeded",
                        "detail": "Monthly plan usage limit reached. Please upgrade your plan to continue.",
                    })
                    return

        yielded_chunks = False
        try:
            search_q = self._build_search_query(req)
            quotes_res, dash_res, web_res = await asyncio.gather(
                self._fetch_quotes(f"{req.context_hint or ''} {req.query}"),
                finance_dashboard_service.get_dashboard(req.market),
                asyncio.to_thread(web_search_service.search, search_q, 5),
                return_exceptions=True,
            )

            quotes: list[StockQuote] = quotes_res if isinstance(quotes_res, list) else []
            web_sources: list[dict[str, Any]] = web_res if isinstance(web_res, list) else []
            dash = None if isinstance(dash_res, Exception) else dash_res

            if quotes:
                yield _sse_event({"type": "quotes", "quotes": [q.model_dump() for q in quotes]})
            if web_sources:
                yield _sse_event({"type": "sources", "sources": web_sources})

            context_blocks: list[str] = []
            if req.context_hint:
                context_blocks.append(f"Story / Topic Context: {req.context_hint}")
            for quote in quotes:
                context_blocks.append(FinanceService.format_market_context_card(quote))
            snap_block = _format_dashboard_snapshot(dash)
            if snap_block:
                context_blocks.append(snap_block)
            if web_sources:
                context_blocks.append(web_search_service.format_search_context(web_sources))

            system_content = f"{_SYSTEM_PROMPT}\n\n" + "\n\n".join(context_blocks)
            messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]
            for turn in req.history[-6:]:
                messages.append({"role": turn.role, "content": turn.content[:2000]})
            messages.append({"role": "user", "content": req.query.strip()})

            async for chunk in provider_runtime_manager.stream_response(messages, temperature=0.35):
                if chunk:
                    yielded_chunks = True
                    yield _sse_event({"type": "chunk", "content": chunk})

            yield _sse_event({
                "type": "done",
                "credits_remaining": credits_remaining,
            })
        except Exception as exc:
            logger.warning("FinanceAskService stream error req=%s: %s", request_id, exc)
            if reserved_guest and not yielded_chunks:
                await refund_guest_credit(user_id, request_id, reason="finance_ask_stream_failure")
            yield _sse_event({
                "type": "error",
                "detail": "Unable to generate financial analysis right now. Please try again.",
            })


finance_ask_service = FinanceAskService()
