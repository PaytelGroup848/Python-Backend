from __future__ import annotations

from datetime import datetime
import logging
from typing import Optional

import httpx

from app.modules.discover.schemas import DiscoverWeatherResponse, WeatherDayForecast
from app.modules.finance.utils import cache_get_json, cache_set_json

logger = logging.getLogger("discover_weather")

_DEFAULT_LOCATION = ("New Delhi", "India", 28.6139, 77.2090)

_WMO_LABELS: dict[int, str] = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Hazy fog", 48: "Depositing rime fog", 51: "Light drizzle", 53: "Moderate drizzle",
    55: "Dense drizzle", 61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Light snow", 73: "Moderate snow", 75: "Heavy snow", 80: "Rain showers",
    81: "Moderate showers", 82: "Heavy showers", 95: "Thunderstorm",
}


async def _resolve_location(
    client: httpx.AsyncClient,
    city: Optional[str],
    lat: Optional[float],
    lon: Optional[float],
) -> tuple[str, str, float, float]:
    clean_city = (city or "").strip()
    if lat is not None and lon is not None:
        return clean_city or "Local", "", lat, lon
    if not clean_city or clean_city.lower() == _DEFAULT_LOCATION[0].lower():
        return _DEFAULT_LOCATION

    geo_key = f"discover:geo:{clean_city.lower()}"
    cached = await cache_get_json(geo_key)
    if isinstance(cached, dict):
        return (
            str(cached.get("city") or clean_city),
            str(cached.get("country") or ""),
            float(cached["lat"]),
            float(cached["lon"]),
        )

    try:
        resp = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": clean_city, "count": 1, "language": "en", "format": "json"},
        )
        results = resp.json().get("results") or [] if resp.status_code == 200 else []
        if results:
            top = results[0]
            loc = (str(top.get("name") or clean_city), str(top.get("country") or ""), float(top["latitude"]), float(top["longitude"]))
            await cache_set_json(geo_key, {"city": loc[0], "country": loc[1], "lat": loc[2], "lon": loc[3]}, 86400)
            return loc
    except Exception as exc:
        logger.debug("Weather geocode skipped for %s: %s", clean_city, exc)

    return _DEFAULT_LOCATION


class DiscoverWeatherService:
    """Open-Meteo backed live weather + 5-day forecast service (free, keyless)."""

    async def get_weather(
        self,
        city: Optional[str] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ) -> Optional[DiscoverWeatherResponse]:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r_city, r_country, r_lat, r_lon = await _resolve_location(client, city, lat, lon)
            cache_key = f"discover:weather:{round(r_lat, 2)}:{round(r_lon, 2)}:{r_city.lower()}"
            cached = await cache_get_json(cache_key)
            if isinstance(cached, dict):
                return DiscoverWeatherResponse(**cached)

            try:
                resp = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": r_lat,
                        "longitude": r_lon,
                        "current": "temperature_2m,weather_code",
                        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
                        "forecast_days": 5,
                        "timezone": "auto",
                    },
                )
                if resp.status_code != 200:
                    return None
                payload = resp.json()
                current, daily = payload.get("current") or {}, payload.get("daily") or {}
                dates = daily.get("time") or []
                codes = daily.get("weather_code") or []
                max_t = daily.get("temperature_2m_max") or []
                min_t = daily.get("temperature_2m_min") or []

                forecast = [
                    WeatherDayForecast(
                        date_iso=dt_str,
                        day_name=datetime.strptime(dt_str, "%Y-%m-%d").strftime("%a"),
                        temp_max_c=round(float(max_t[i]), 1) if i < len(max_t) and max_t[i] is not None else 0.0,
                        temp_min_c=round(float(min_t[i]), 1) if i < len(min_t) and min_t[i] is not None else 0.0,
                        weather_code=(code := int(codes[i]) if i < len(codes) and codes[i] is not None else 0),
                        condition=_WMO_LABELS.get(code, "Hazy sunshine"),
                    )
                    for i, dt_str in enumerate(dates[:5])
                ]

                curr_code = int(current.get("weather_code") or (forecast[0].weather_code if forecast else 0))
                curr_temp = float(current.get("temperature_2m") or (forecast[0].temp_max_c if forecast else 0.0))

                weather = DiscoverWeatherResponse(
                    city=r_city,
                    country=r_country,
                    latitude=round(r_lat, 4),
                    longitude=round(r_lon, 4),
                    temp_c=round(curr_temp, 1),
                    temp_max_c=forecast[0].temp_max_c if forecast else round(curr_temp, 1),
                    temp_min_c=forecast[0].temp_min_c if forecast else round(curr_temp, 1),
                    weather_code=curr_code,
                    condition=_WMO_LABELS.get(curr_code, "Hazy sunshine"),
                    forecast=forecast,
                )
                await cache_set_json(cache_key, weather.model_dump(), 1800)
                return weather
            except Exception as exc:
                logger.warning("Open-Meteo weather fetch failed: %s", exc)
                return None


discover_weather_service = DiscoverWeatherService()
