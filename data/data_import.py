import argparse
import datetime as dt
import hashlib
import math
import os
import sys
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

# Ensure project root is importable (so ingestion.* modules can be imported)
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _to_float(val):
    """Convert numeric/numpy scalar to Python float, returning None for NaN/None."""
    if val is None or pd.isna(val):
        return None
    f = float(val)
    return None if math.isnan(f) or math.isinf(f) else f


def _epoch_to_utc(val):
    """Convert Unix epoch seconds to a timezone-aware UTC datetime, or None."""
    if val is None or pd.isna(val):
        return None
    return dt.datetime.fromtimestamp(int(val), tz=dt.timezone.utc)


def _to_utc_timestamp(val):
    """Convert a pandas Timestamp or datetime to a timezone-aware UTC datetime, or None."""
    if val is None or pd.isna(val):
        return None
    ts = pd.to_datetime(val, errors="coerce", utc=True)
    if pd.isna(ts):
        return None
    return ts.to_pydatetime()


def _review_hash(subreddit, sub_link, comment_created, gear_brand, brand_context):
    """Build a deterministic SHA-256 hash to deduplicate gear review rows."""
    raw = "|".join(
        [
            str(subreddit or ""),
            str(sub_link or ""),
            str(comment_created.isoformat() if comment_created else ""),
            str(gear_brand or ""),
            str(brand_context or ""),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def insert_trails_data(conn, include_weather=True, weather_date=None, batch_size=10):
    """
    Fetch trail geometries + optional daily weather from ingestion.trails_api.trails_data,
    then upsert into PostgreSQL tables `trails` and `trail_weather`.
    """
    from ingestion.trails_api import trails_data

    print("Fetching trails data...")
    trails_gdf = trails_data(
        include_weather=include_weather,
        weather_date=weather_date,
        batch_size=batch_size,
    )
    print(f"Retrieved {len(trails_gdf)} trails")

    if len(trails_gdf) == 0:
        print("No trails data to import")
        return

    upsert_trail_sql = """
        INSERT INTO trails (
            name, surface, trail_visibility, sac_scale,
            centroid_lat, centroid_lon, geometry_wkt, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (name) DO UPDATE SET
            surface = EXCLUDED.surface,
            trail_visibility = EXCLUDED.trail_visibility,
            sac_scale = EXCLUDED.sac_scale,
            centroid_lat = EXCLUDED.centroid_lat,
            centroid_lon = EXCLUDED.centroid_lon,
            geometry_wkt = EXCLUDED.geometry_wkt,
            updated_at = NOW()
        RETURNING id;
    """

    upsert_weather_sql = """
        INSERT INTO trail_weather (
            trail_id, weather_date,
            temperature_2m_max, temperature_2m_min, wind_speed_10m_max,
            sunrise, sunset, uv_index_max,
            rain_sum, showers_sum, snowfall_sum,
            precipitation_sum, precipitation_probability_max,
            updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (trail_id, weather_date) DO UPDATE SET
            temperature_2m_max = EXCLUDED.temperature_2m_max,
            temperature_2m_min = EXCLUDED.temperature_2m_min,
            wind_speed_10m_max = EXCLUDED.wind_speed_10m_max,
            sunrise = EXCLUDED.sunrise,
            sunset = EXCLUDED.sunset,
            uv_index_max = EXCLUDED.uv_index_max,
            rain_sum = EXCLUDED.rain_sum,
            showers_sum = EXCLUDED.showers_sum,
            snowfall_sum = EXCLUDED.snowfall_sum,
            precipitation_sum = EXCLUDED.precipitation_sum,
            precipitation_probability_max = EXCLUDED.precipitation_probability_max,
            updated_at = NOW();
    """

    weather_rows = 0
    with conn.cursor() as cur:
        for _, row in trails_gdf.iterrows():
            geom = row["geometry"]
            centroid = geom.centroid if geom is not None else None
            centroid_lat = float(centroid.y) if centroid is not None else None
            centroid_lon = float(centroid.x) if centroid is not None else None
            geometry_wkt = str(geom) if geom is not None else None

            cur.execute(
                upsert_trail_sql,
                (
                    row.get("name"),
                    row.get("surface"),
                    row.get("trail_visibility"),
                    row.get("sac_scale"),
                    centroid_lat,
                    centroid_lon,
                    geometry_wkt,
                ),
            )
            trail_id = cur.fetchone()[0]

            if include_weather and row.get("weather_date") is not None:
                w_date = pd.to_datetime(row["weather_date"], errors="coerce")
                if not pd.isna(w_date):
                    cur.execute(
                        upsert_weather_sql,
                        (
                            trail_id,
                            w_date.date(),
                            _to_float(row.get("temperature_2m_max")),
                            _to_float(row.get("temperature_2m_min")),
                            _to_float(row.get("wind_speed_10m_max")),
                            _epoch_to_utc(row.get("sunrise")),
                            _epoch_to_utc(row.get("sunset")),
                            _to_float(row.get("uv_index_max")),
                            _to_float(row.get("rain_sum")),
                            _to_float(row.get("showers_sum")),
                            _to_float(row.get("snowfall_sum")),
                            _to_float(row.get("precipitation_sum")),
                            _to_float(row.get("precipitation_probability_max")),
                        ),
                    )
                    weather_rows += 1

    conn.commit()
    print(
        f"Successfully upserted {len(trails_gdf)} trails and {weather_rows} weather records"
    )


def insert_gear_reviews_data(
    conn, sentiment_threshold, sentiment_method, window_words, client, secret, agent
):
    """
    Scrape gear reviews/comments via Reddit (create_df), then upsert into PostgreSQL
    table `gear_reviews`.
    """
    # Lazy import so trails-only runs do not load the HuggingFace sentiment model
    from ingestion.gear_review_api import create_df

    print("Fetching gear reviews data...")
    gear_df = create_df(
        window_words=window_words,
        sentiment_threshold=sentiment_threshold,
        sentiment_method=sentiment_method,
        client=client,
        secret=secret,
        agent=agent,
    )
    print(f"Retrieved {len(gear_df)} gear reviews")

    if len(gear_df) == 0:
        print("No gear reviews data to import")
        return

    upsert_review_sql = """
        INSERT INTO gear_reviews (
            review_hash, subreddit, sub_name, sub_link,
            comment_created, comment_body, weather_season,
            gear_type, gear_brand, brand_context,
            sent_label, sent_score
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (review_hash) DO UPDATE SET
            sent_label = EXCLUDED.sent_label,
            sent_score = EXCLUDED.sent_score;
    """

    rows = []
    for _, row in gear_df.iterrows():
        comment_created = _to_utc_timestamp(row.get("comment_created"))
        r_hash = _review_hash(
            row.get("subreddit"),
            row.get("sub_link"),
            comment_created,
            row.get("gear_brand"),
            row.get("brand_context"),
        )
        rows.append(
            (
                r_hash,
                row.get("subreddit"),
                row.get("sub_name"),
                row.get("sub_link"),
                comment_created,
                row.get("comment_body"),
                row.get("weather_season"),
                row.get("gear_type"),
                row.get("gear_brand"),
                row.get("brand_context"),
                str(row["sent_label"]) if row.get("sent_label") is not None else None,
                _to_float(row.get("sent_score")),
            )
        )

    with conn.cursor() as cur:
        cur.executemany(upsert_review_sql, rows)

    conn.commit()
    print(f"Successfully upserted {len(rows)} gear reviews")


def import_all_data(
    run_trails=True,
    run_gear=True,
    include_weather=True,
    weather_date=None,
    trails_batch_size=10,
    sentiment_threshold=0.1,
    sentiment_method="positive_bias",
    window_words=12,
):
    """Orchestrate trail and gear review ingestion into PostgreSQL."""
    load_dotenv()

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Add it to your .env file (see .env.example)."
        )

    print("=" * 60)
    print("STARTING DATA IMPORT")
    print("=" * 60)

    with psycopg.connect(database_url) as conn:
        if run_trails:
            print("\n1. Importing Trails Data...")
            print("-" * 30)
            insert_trails_data(
                conn,
                include_weather=include_weather,
                weather_date=weather_date,
                batch_size=trails_batch_size,
            )

        if run_gear:
            print("\n2. Importing Gear Reviews Data...")
            print("-" * 30)
            client = os.getenv("REDDIT_CLIENT_ID")
            secret = os.getenv("REDDIT_SECRET")
            user_agent = os.getenv("REDDIT_USER_AGENT")
            if not all([client, secret, user_agent]):
                raise RuntimeError(
                    "Missing Reddit credentials. Set REDDIT_CLIENT_ID, REDDIT_SECRET, "
                    "and REDDIT_USER_AGENT in .env (or pass --trails-only)."
                )
            insert_gear_reviews_data(
                conn,
                sentiment_threshold=sentiment_threshold,
                sentiment_method=sentiment_method,
                window_words=window_words,
                client=client,
                secret=secret,
                agent=user_agent,
            )

    print("\n" + "=" * 60)
    print("DATA IMPORT COMPLETED")
    print("=" * 60)


def _parse_args():
    parser = argparse.ArgumentParser(
        description="Ingest trail weather and Reddit gear reviews into PostgreSQL."
    )
    parser.add_argument(
        "--trails-only",
        action="store_true",
        help="Only run trail + weather ingestion.",
    )
    parser.add_argument(
        "--gear-only",
        action="store_true",
        help="Only run Reddit gear review ingestion.",
    )
    parser.add_argument(
        "--no-weather",
        action="store_true",
        help="Skip Open-Meteo weather calls during trail ingestion.",
    )
    parser.add_argument(
        "--weather-date",
        type=dt.date.fromisoformat,
        default=None,
        help="Target weather date in YYYY-MM-DD format (defaults to yesterday).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Number of coordinates per Open-Meteo batch request.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    run_trails = not args.gear_only
    run_gear = not args.trails_only
    import_all_data(
        run_trails=run_trails,
        run_gear=run_gear,
        include_weather=not args.no_weather,
        weather_date=args.weather_date,
        trails_batch_size=args.batch_size,
    )
