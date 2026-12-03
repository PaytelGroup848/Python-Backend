import json
import logging
from typing import Any

from app.db.redis_client import redis_client

logger = logging.getLogger("finance_utils")


async def cache_get_json(key: str) -> Any | None:
    """Safely fetches and parses a JSON value from Redis."""
    try:
        raw = await redis_client.get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


async def cache_set_json(key: str, value: Any, ttl_seconds: int) -> None:
    """Safely serializes and stores a JSON payload or string in Redis."""
    try:
        payload = value if isinstance(value, str) else json.dumps(value)
        await redis_client.set(key, payload, ex=ttl_seconds)
    except Exception as exc:
        logger.debug("Redis set skipped for %s: %s", key, exc)


async def generate_llm_json_list(prompt: str, temperature: float = 0.3) -> list[Any]:
    """Calls provider runtime and extracts a JSON array payload safely."""
    from app.modules.provider_runtime.manager.provider_runtime_manager import (
        provider_runtime_manager,
    )

    raw = await provider_runtime_manager.generate_response(
        [{"role": "user", "content": prompt}],
        temperature=temperature,
    )
    raw_text = raw.get("response", "") if isinstance(raw, dict) else str(raw or "")
    start = raw_text.find("[")
    end = raw_text.rfind("]") + 1
    if start == -1 or end <= start:
        return []
    parsed = json.loads(raw_text[start:end])
    return parsed if isinstance(parsed, list) else []
