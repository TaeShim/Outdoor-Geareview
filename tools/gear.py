"""Reddit gear review search and aggregation tools backed by PostgreSQL."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

from tools.db import get_connection


def _clean_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, 3)


def _iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, (dt.date, dt.datetime)):
        return val.isoformat()
    return str(val)


def search_gear_reviews(
    gear_type: str | None = None,
    weather_season: str | None = None,
    brand: str | None = None,
    sentiment: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """
    Search Reddit gear reviews in PostgreSQL and return both brand-level sentiment
    aggregates and cited review snippets.

    Args:
        gear_type: Optional gear category filter (e.g. 'rain jacket', 'hiking boots').
        weather_season: Optional weather/season keyword filter (e.g. 'rain', 'winter', 'wind').
        brand: Optional outdoor gear brand filter (e.g. 'patagonia', 'osprey').
        sentiment: Optional sentiment label filter ('positive', 'neutral', or 'negative').
        limit: Maximum number of individual review snippets to return (1 to 50).

    Returns:
        Dictionary containing:
          - filters: the applied filter values
          - brand_summary: per-brand mention counts and average sentiment score
          - reviews: matching review snippets with Reddit `sub_link` citations
    """
    limit = max(1, min(int(limit), 50))

    conditions: list[str] = []
    params: list[Any] = []

    if gear_type:
        conditions.append("gear_type ILIKE %s")
        params.append(f"%{gear_type.strip()}%")
    if weather_season:
        conditions.append("weather_season ILIKE %s")
        params.append(f"%{weather_season.strip()}%")
    if brand:
        conditions.append("gear_brand ILIKE %s")
        params.append(f"%{brand.strip()}%")
    if sentiment:
        conditions.append("LOWER(sent_label) = LOWER(%s)")
        params.append(sentiment.strip())

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    summary_sql = f"""
        SELECT
            gear_brand,
            COUNT(*) AS review_count,
            COUNT(*) FILTER (WHERE LOWER(sent_label) = 'positive') AS positive_count,
            COUNT(*) FILTER (WHERE LOWER(sent_label) = 'neutral') AS neutral_count,
            COUNT(*) FILTER (WHERE LOWER(sent_label) = 'negative') AS negative_count,
            AVG(sent_score) AS avg_sent_score
        FROM gear_reviews
        {where_clause}
        GROUP BY gear_brand
        ORDER BY review_count DESC, avg_sent_score DESC
        LIMIT 15;
    """

    reviews_sql = f"""
        SELECT
            subreddit,
            sub_name,
            sub_link,
            comment_created,
            weather_season,
            gear_type,
            gear_brand,
            brand_context,
            sent_label,
            sent_score
        FROM gear_reviews
        {where_clause}
        ORDER BY sent_score DESC NULLS LAST, comment_created DESC NULLS LAST
        LIMIT %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(summary_sql, params)
            summary_rows = cur.fetchall()

            cur.execute(reviews_sql, [*params, limit])
            review_rows = cur.fetchall()

    brand_summary = [
        {
            "brand": row["gear_brand"],
            "review_count": int(row["review_count"]),
            "positive_count": int(row["positive_count"]),
            "neutral_count": int(row["neutral_count"]),
            "negative_count": int(row["negative_count"]),
            "avg_sent_score": _clean_float(row.get("avg_sent_score")),
        }
        for row in summary_rows
    ]

    reviews = [
        {
            "subreddit": row["subreddit"],
            "post_title": row.get("sub_name"),
            "sub_link": row.get("sub_link"),
            "comment_created": _iso_or_none(row.get("comment_created")),
            "weather_season": row.get("weather_season"),
            "gear_type": row.get("gear_type"),
            "gear_brand": row["gear_brand"],
            "brand_context": row["brand_context"],
            "sent_label": row.get("sent_label"),
            "sent_score": _clean_float(row.get("sent_score")),
        }
        for row in review_rows
    ]

    return {
        "filters": {
            "gear_type": gear_type,
            "weather_season": weather_season,
            "brand": brand,
            "sentiment": sentiment,
        },
        "brand_summary": brand_summary,
        "reviews": reviews,
    }


def list_available_gear_filters() -> dict[str, list[str]]:
    """
    Return distinct gear types, weather/season keywords, and brands currently stored
    in `gear_reviews`. Useful for agents to discover valid filter values.
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT DISTINCT gear_type FROM gear_reviews "
                "WHERE gear_type IS NOT NULL ORDER BY gear_type;"
            )
            gear_types = [r["gear_type"] for r in cur.fetchall()]

            cur.execute(
                "SELECT DISTINCT weather_season FROM gear_reviews "
                "WHERE weather_season IS NOT NULL ORDER BY weather_season;"
            )
            weather_seasons = [r["weather_season"] for r in cur.fetchall()]

            cur.execute(
                "SELECT DISTINCT gear_brand FROM gear_reviews "
                "WHERE gear_brand IS NOT NULL ORDER BY gear_brand;"
            )
            brands = [r["gear_brand"] for r in cur.fetchall()]

    return {
        "gear_types": gear_types,
        "weather_seasons": weather_seasons,
        "brands": brands,
    }
