"""Trail search and live weather tools backed by PostgreSQL and Open-Meteo."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

from tools.db import get_connection


def _clean_float(val: Any) -> float | None:
    """Convert numeric/numpy scalars to JSON-safe Python float or None."""
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, 3)


def _iso_or_none(val: Any) -> str | None:
    """Convert date/datetime values to ISO-8601 strings."""
    if val is None:
        return None
    if isinstance(val, (dt.date, dt.datetime)):
        return val.isoformat()
    return str(val)


def _format_trail_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize a joined trail + latest weather DB row into a JSON-serializable dict."""
    latest_weather = None
    if row.get("weather_date") is not None:
        latest_weather = {
            "weather_date": _iso_or_none(row.get("weather_date")),
            "temperature_2m_max": _clean_float(row.get("temperature_2m_max")),
            "temperature_2m_min": _clean_float(row.get("temperature_2m_min")),
            "wind_speed_10m_max": _clean_float(row.get("wind_speed_10m_max")),
            "sunrise": _iso_or_none(row.get("sunrise")),
            "sunset": _iso_or_none(row.get("sunset")),
            "uv_index_max": _clean_float(row.get("uv_index_max")),
            "rain_sum": _clean_float(row.get("rain_sum")),
            "snowfall_sum": _clean_float(row.get("snowfall_sum")),
            "precipitation_sum": _clean_float(row.get("precipitation_sum")),
            "precipitation_probability_max": _clean_float(
                row.get("precipitation_probability_max")
            ),
        }

    return {
        "id": row["id"],
        "name": row["name"],
        "surface": row.get("surface"),
        "trail_visibility": row.get("trail_visibility"),
        "sac_scale": row.get("sac_scale"),
        "centroid_lat": _clean_float(row.get("centroid_lat")),
        "centroid_lon": _clean_float(row.get("centroid_lon")),
        "latest_weather": latest_weather,
    }


def search_trails(
    query: str | None = None,
    sac_scale: str | None = None,
    surface: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """
    Search hiking trails in PostgreSQL along with their most recent cached weather.

    Args:
        query: Optional case-insensitive substring to match against trail name.
        sac_scale: Optional OSM SAC hiking difficulty scale filter (e.g. 'hiking',
            'mountain_hiking', 'alpine_hiking').
        surface: Optional trail surface filter (e.g. 'dirt', 'gravel', 'rock').
        limit: Maximum number of trails to return (clamped between 1 and 50).

    Returns:
        List of trail dictionaries with coordinates, metadata, and latest cached weather.
    """
    limit = max(1, min(int(limit), 50))

    conditions: list[str] = []
    params: list[Any] = []

    if query:
        conditions.append("t.name ILIKE %s")
        params.append(f"%{query.strip()}%")
    if sac_scale:
        conditions.append("t.sac_scale ILIKE %s")
        params.append(f"%{sac_scale.strip()}%")
    if surface:
        conditions.append("t.surface ILIKE %s")
        params.append(f"%{surface.strip()}%")

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(limit)

    sql = f"""
        SELECT
            t.id,
            t.name,
            t.surface,
            t.trail_visibility,
            t.sac_scale,
            t.centroid_lat,
            t.centroid_lon,
            w.weather_date,
            w.temperature_2m_max,
            w.temperature_2m_min,
            w.wind_speed_10m_max,
            w.sunrise,
            w.sunset,
            w.uv_index_max,
            w.rain_sum,
            w.snowfall_sum,
            w.precipitation_sum,
            w.precipitation_probability_max
        FROM trails t
        LEFT JOIN LATERAL (
            SELECT *
            FROM trail_weather tw
            WHERE tw.trail_id = t.id
            ORDER BY tw.weather_date DESC
            LIMIT 1
        ) w ON TRUE
        {where_clause}
        ORDER BY t.name ASC
        LIMIT %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

    return [_format_trail_row(row) for row in rows]


def get_trail_by_name(name: str) -> dict[str, Any] | None:
    """
    Fetch a single trail by exact (case-insensitive) name, including latest cached weather.

    Args:
        name: Exact trail name to look up.

    Returns:
        Trail dictionary if found, otherwise None.
    """
    sql = """
        SELECT
            t.id,
            t.name,
            t.surface,
            t.trail_visibility,
            t.sac_scale,
            t.centroid_lat,
            t.centroid_lon,
            w.weather_date,
            w.temperature_2m_max,
            w.temperature_2m_min,
            w.wind_speed_10m_max,
            w.sunrise,
            w.sunset,
            w.uv_index_max,
            w.rain_sum,
            w.snowfall_sum,
            w.precipitation_sum,
            w.precipitation_probability_max
        FROM trails t
        LEFT JOIN LATERAL (
            SELECT *
            FROM trail_weather tw
            WHERE tw.trail_id = t.id
            ORDER BY tw.weather_date DESC
            LIMIT 1
        ) w ON TRUE
        WHERE LOWER(t.name) = LOWER(%s)
        LIMIT 1;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (name.strip(),))
            row = cur.fetchone()

    return _format_trail_row(row) if row else None


def get_live_weather(
    lat: float,
    lon: float,
    target_date: str | dt.date | None = None,
) -> dict[str, Any] | None:
    """
    Fetch live daily weather from Open-Meteo for a coordinate and date.

    Args:
        lat: Latitude in decimal degrees.
        lon: Longitude in decimal degrees.
        target_date: Target date as 'YYYY-MM-DD' string or datetime.date.
            Defaults to today when omitted.

    Returns:
        JSON-serializable dictionary of daily weather metrics (including daylight_hours),
        or None if Open-Meteo returns no data.
    """
    from ingestion.trails_api import get_weather_for_coordinate

    if target_date is None:
        parsed_date = dt.date.today()
    elif isinstance(target_date, dt.datetime):
        parsed_date = target_date.date()
    elif isinstance(target_date, dt.date):
        parsed_date = target_date
    else:
        parsed_date = dt.date.fromisoformat(str(target_date))

    raw = get_weather_for_coordinate(float(lat), float(lon), date=parsed_date)
    if not raw:
        return None

    sunrise_epoch = raw.get("sunrise")
    sunset_epoch = raw.get("sunset")
    sunrise_dt = (
        dt.datetime.fromtimestamp(int(sunrise_epoch), tz=dt.timezone.utc)
        if sunrise_epoch is not None
        else None
    )
    sunset_dt = (
        dt.datetime.fromtimestamp(int(sunset_epoch), tz=dt.timezone.utc)
        if sunset_epoch is not None
        else None
    )
    daylight_hours = (
        round((sunset_dt - sunrise_dt).total_seconds() / 3600.0, 2)
        if sunrise_dt and sunset_dt
        else None
    )

    return {
        "latitude": round(float(lat), 5),
        "longitude": round(float(lon), 5),
        "weather_date": parsed_date.isoformat(),
        "temperature_2m_max": _clean_float(raw.get("temperature_2m_max")),
        "temperature_2m_min": _clean_float(raw.get("temperature_2m_min")),
        "wind_speed_10m_max": _clean_float(raw.get("wind_speed_10m_max")),
        "sunrise_utc": _iso_or_none(sunrise_dt),
        "sunset_utc": _iso_or_none(sunset_dt),
        "daylight_hours": daylight_hours,
        "uv_index_max": _clean_float(raw.get("uv_index_max")),
        "rain_sum": _clean_float(raw.get("rain_sum")),
        "showers_sum": _clean_float(raw.get("showers_sum")),
        "snowfall_sum": _clean_float(raw.get("snowfall_sum")),
        "precipitation_sum": _clean_float(raw.get("precipitation_sum")),
        "precipitation_probability_max": _clean_float(
            raw.get("precipitation_probability_max")
        ),
    }
