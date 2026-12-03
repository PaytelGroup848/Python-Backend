from __future__ import annotations

import logging

from app.services.agent.schemas import AgentState

logger = logging.getLogger("enterprise_agent")


async def finance_node(state: AgentState):
    query = (state.get("rewritten_query") or "").strip() or state["query"]

    from app.modules.finance.finance_service import finance_service
    quote_card = None
    market_context = None
    try:
        quote_card, market_context = await finance_service.resolve_quote_and_context(query)
        stream_handler = state.get("stream_handler")
        if quote_card and stream_handler is not None:
            await stream_handler({
                "type": "finance_card",
                "card": quote_card,
            })
    except Exception as exc:
        logger.warning(f"Market context retrieval error in finance_node: {exc}")

    current_context = state.get("context", "")
    if market_context:
        combined_context = f"{current_context}\n\n{market_context}".strip() if current_context else market_context
    else:
        combined_context = current_context

    return {
        **state,
        "context": combined_context,
        "tool_result": {"finance_data": market_context} if market_context else {}
    }
