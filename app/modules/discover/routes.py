from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.discover.providers.base import DISCOVER_TOPICS
from app.modules.discover.schemas import (
    DiscoverFeedResponse,
    DiscoverStoryDetail,
    DiscoverTopicMeta,
    DiscoverWeatherResponse,
)
from app.modules.discover.service import discover_service
from app.modules.discover.weather_service import discover_weather_service

router = APIRouter(prefix="/discover", tags=["Discover"])


@router.get("/topics", response_model=list[DiscoverTopicMeta])
async def list_discover_topics():
    return list(DISCOVER_TOPICS)


@router.get("/feed", response_model=DiscoverFeedResponse)
async def get_discover_feed(
    topic: str = Query(default="top", max_length=40),
    topics: Optional[str] = Query(default=None, max_length=250),
    limit: int = Query(default=18, ge=4, le=36),
    city: Optional[str] = Query(default=None, max_length=80),
    lat: Optional[float] = Query(default=None, ge=-90, le=90),
    lon: Optional[float] = Query(default=None, ge=-180, le=180),
    db: AsyncSession = Depends(get_db),
):
    topic_list = [t.strip() for t in topics.split(",") if t.strip()] if topics else None
    return await discover_service.get_feed(
        db=db,
        topic=topic,
        topics_filter=topic_list,
        limit=limit,
        city=city,
        lat=lat,
        lon=lon,
    )


@router.get("/weather", response_model=DiscoverWeatherResponse)
async def get_discover_weather(
    city: Optional[str] = Query(default=None, max_length=80),
    lat: Optional[float] = Query(default=None, ge=-90, le=90),
    lon: Optional[float] = Query(default=None, ge=-180, le=180),
):
    weather = await discover_weather_service.get_weather(city=city, lat=lat, lon=lon)
    if weather is None:
        raise HTTPException(status_code=503, detail="Weather data temporarily unavailable")
    return weather


@router.get("/stories/{slug}", response_model=DiscoverStoryDetail)
async def get_discover_story(
    slug: str,
    db: AsyncSession = Depends(get_db),
):
    story = await discover_service.get_story_detail(db=db, slug=slug)
    if story is None:
        raise HTTPException(status_code=404, detail="Discover story not found")
    return story
