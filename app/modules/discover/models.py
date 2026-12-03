from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import DateTime, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


class DiscoverStory(Base):
    """Persisted multi-source news story cluster independent of upstream provider."""

    __tablename__ = "discover_stories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    topic: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    region: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'IN'"))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    canonical_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    image_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    primary_publisher: Mapped[str] = mapped_column(String(80), nullable=False, server_default=text("''"))
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    summary_paragraphs_json: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'rss'"))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("ix_discover_stories_topic_published", "topic", "published_at"),
    )
