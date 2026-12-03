import pytest

from app.modules.finance import ask_service as ask_mod
from app.modules.finance.ask_service import finance_ask_service
from app.modules.finance.dashboard_service import finance_dashboard_service
from app.modules.finance.finance_service import finance_service
from app.modules.finance.schemas import FinanceAskRequest
from app.modules.finance.ticker_resolver import ticker_resolver


@pytest.mark.asyncio
async def test_finance_dashboard_and_card_resolution():
    card, ctx = await finance_service.resolve_quote_and_context("reliance share price")
    assert card is not None
    assert card["symbol"] == "RELIANCE.NS"
    assert isinstance(card.get("history_points"), list)
    assert ctx and "RELIANCE" in ctx

    dash = await finance_dashboard_service.get_dashboard("IN")
    assert dash.market == "IN"
    assert len(dash.top_assets) >= 1
    assert len(dash.watchlist) >= 1
    assert len(dash.summaries) >= 1
    assert len(dash.heatmap) >= 1
    assert len(dash.gainers) >= 1
    assert len(dash.crypto_overview) >= 1

    # Multi-range quote support
    q_1y = await finance_service.resolve_and_fetch_quote("RELIANCE.NS", chart_range="1Y")
    assert q_1y is not None
    assert len(q_1y.history_points) >= 5

    # Second call hits Redis cache cleanly
    dash_cached = await finance_dashboard_service.get_dashboard("IN")
    assert dash_cached.market == "IN"
    assert len(dash_cached.top_assets) == len(dash.top_assets)


@pytest.mark.asyncio
async def test_finance_multi_ticker_and_inline_ask_stream(monkeypatch):
    resolved = ticker_resolver.resolve_all_from_query("Compare TCS vs Infosys and HDFC Bank")
    symbols = [item[0] for item in resolved]
    assert "TCS.NS" in symbols
    assert "INFY.NS" in symbols
    assert "HDFCBANK.NS" in symbols

    async def _allow_limit(*_args, **_kwargs):
        return True

    async def _deny_guest(_user_id):
        return (0, 0)

    monkeypatch.setattr(ask_mod.usage_limit_service, "check_usage_limit", _allow_limit)
    monkeypatch.setattr(ask_mod, "reserve_guest_credit", _deny_guest)

    req = FinanceAskRequest(query="Compare TCS vs Infosys", market="IN")
    denied_frames = [frame async for frame in finance_ask_service.stream_ask(req=req, user_id=999, role="guest")]
    assert any('"code": "guest_quota_exceeded"' in f for f in denied_frames)

    frames = [frame async for frame in finance_ask_service.stream_ask(req=req, user_id=1, role="employee")]
    joined = "".join(frames)
    assert '"type": "quotes"' in joined
    assert "TCS.NS" in joined and "INFY.NS" in joined
    assert '"type": "done"' in joined
