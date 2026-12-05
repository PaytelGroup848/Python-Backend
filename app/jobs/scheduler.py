from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import (
    AsyncIOScheduler
)

from app.modules.billing.jobs.subscription_expiry_job import (
    process_expired_subscriptions
)
from app.jobs.session_cleanup_job import (
    cleanup_expired_sessions
)
from app.modules.finance.dashboard_service import (
    finance_dashboard_service
)
from app.modules.finance.market_cache import market_cache
from app.modules.finance.schemas import MarketStatus
from app.modules.finance.utils import cache_get_json
from app.modules.discover.service import (
    discover_service
)
from app.db.database import AsyncSessionLocal


async def refresh_finance_dashboards_job():
    for mkt in ("IN", "US"):
        try:
            status_val, _ = market_cache.compute_market_status_and_ttl("NSE" if mkt == "IN" else "NASDAQ")
            if status_val == MarketStatus.CLOSED and await cache_get_json(f"finance:dashboard:{mkt}"):
                continue
            await finance_dashboard_service.refresh_dashboard(mkt)
        except Exception:
            pass


async def refresh_discover_feed_job():
    try:
        async with AsyncSessionLocal() as db:
            await discover_service.sync_from_provider(db)
    except Exception:
        pass


scheduler = AsyncIOScheduler()

scheduler.add_job(
    process_expired_subscriptions,
    trigger="cron",
    hour=0,
    minute=5
)

scheduler.add_job(
    cleanup_expired_sessions,
    trigger="cron",
    hour=3,
    minute=0
)

scheduler.add_job(
    refresh_finance_dashboards_job,
    trigger="interval",
    minutes=3,
    next_run_time=datetime.now(timezone.utc) + timedelta(seconds=5),
)

scheduler.add_job(
    refresh_discover_feed_job,
    trigger="interval",
    minutes=20
)