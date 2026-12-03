import asyncio
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.core.security import verify_token
from app.modules.finance.ask_service import finance_ask_service
from app.modules.finance.dashboard_service import finance_dashboard_service
from app.modules.finance.finance_service import finance_service
from app.modules.finance.news_service import finance_news_service
from app.modules.finance.schemas import (
    FinanceAskRequest,
    FinanceDashboardResponse,
    NewsArticleDetail,
    StockQuote,
    TickerSuggestionItem,
)
from app.modules.finance.ticker_resolver import ticker_resolver

router = APIRouter(prefix="/finance", tags=["Finance"])


@router.get("/dashboard", response_model=FinanceDashboardResponse)
async def get_finance_dashboard(
    market: str = Query(default="IN", pattern="^(IN|US|in|us)$"),
):
    return await finance_dashboard_service.get_dashboard(market=market.upper())


@router.get("/quote", response_model=StockQuote)
async def get_finance_quote(
    q: str = Query(..., min_length=1, max_length=60),
    range: str = Query(default="1M", pattern="^(1D|1W|1M|6M|1Y|MAX|1d|1w|1m|6m|1y|max)$"),
):
    quote = await finance_service.resolve_and_fetch_quote(q, chart_range=range.upper())
    if quote is None:
        raise HTTPException(status_code=404, detail=f"No quote found for '{q}'")
    return quote


@router.get("/search", response_model=list[TickerSuggestionItem])
async def search_finance_tickers(q: str = Query(..., min_length=1, max_length=60)):
    raw = await asyncio.to_thread(ticker_resolver.search_suggestions, q, 6)
    return [
        TickerSuggestionItem(
            symbol=sym,
            name=name,
            exchange=exch,
            currency=curr,
            asset_type=atype,
        )
        for sym, name, exch, curr, atype in raw
    ]


@router.get("/news/{slug}", response_model=NewsArticleDetail)
async def get_finance_news_article(
    slug: str,
    market: str = Query(default="IN", pattern="^(IN|US|in|us)$"),
):
    detail = await finance_news_service.get_article_detail(slug=slug, market=market.upper())
    if detail is None:
        raise HTTPException(status_code=404, detail="News story not found")
    return detail


@router.post("/ask/stream")
async def stream_finance_ask(
    req: FinanceAskRequest,
    user=Depends(verify_token),
):
    return StreamingResponse(
        finance_ask_service.stream_ask(
            req=req,
            user_id=user["user_id"],
            role=user.get("role", "guest"),
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
