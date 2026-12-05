import inspect
import json
from typing import Any, Awaitable, Optional, TypeVar, Union

from redis.asyncio import Redis
from typing_extensions import TypeIs

from app.core.config import settings

_T = TypeVar("_T")


def _is_awaitable(value: Union[Awaitable[_T], _T]) -> TypeIs[Awaitable[_T]]:
    return inspect.isawaitable(value)


async def await_redis(value: Union[Awaitable[_T], _T]) -> _T:
    """Resolve redis-py commands whose stubs declare sync-or-async union returns."""
    if _is_awaitable(value):
        return await value
    return value


class BaseRedisJobQueue:
    """Shared Redis-backed FIFO job queue for integer entity IDs."""

    QUEUE_NAME: str
    PAYLOAD_KEY: str

    def __init__(self) -> None:
        self.redis = Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            decode_responses=True,
        )

    async def enqueue_id(self, entity_id: int) -> None:
        """Push a JSON job payload onto the queue."""
        payload = {self.PAYLOAD_KEY: entity_id}
        await await_redis(
            self.redis.rpush(
                self.QUEUE_NAME,
                json.dumps(payload),
            )
        )

    async def dequeue(self) -> Optional[dict[str, Any]]:
        """Block until the next job payload is available and decode it."""
        result = await await_redis(
            self.redis.blpop([self.QUEUE_NAME])
        )
        if not result:
            return None
        _, payload = result
        return json.loads(payload)
