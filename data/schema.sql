-- Trail Analyzer PostgreSQL Schema

CREATE TABLE IF NOT EXISTS trails (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    surface TEXT,
    trail_visibility TEXT,
    sac_scale TEXT,
    centroid_lat DOUBLE PRECISION,
    centroid_lon DOUBLE PRECISION,
    geometry_wkt TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trail_weather (
    id SERIAL PRIMARY KEY,
    trail_id INTEGER NOT NULL REFERENCES trails(id) ON DELETE CASCADE,
    weather_date DATE NOT NULL,
    temperature_2m_max DOUBLE PRECISION,
    temperature_2m_min DOUBLE PRECISION,
    wind_speed_10m_max DOUBLE PRECISION,
    sunrise TIMESTAMPTZ,
    sunset TIMESTAMPTZ,
    uv_index_max DOUBLE PRECISION,
    rain_sum DOUBLE PRECISION,
    showers_sum DOUBLE PRECISION,
    snowfall_sum DOUBLE PRECISION,
    precipitation_sum DOUBLE PRECISION,
    precipitation_probability_max DOUBLE PRECISION,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (trail_id, weather_date)
);

CREATE TABLE IF NOT EXISTS gear_reviews (
    id SERIAL PRIMARY KEY,
    review_hash TEXT NOT NULL UNIQUE,
    subreddit TEXT NOT NULL,
    sub_name TEXT,
    sub_link TEXT,
    comment_created TIMESTAMPTZ,
    comment_body TEXT,
    weather_season TEXT,
    gear_type TEXT,
    gear_brand TEXT NOT NULL,
    brand_context TEXT NOT NULL,
    sent_label TEXT,
    sent_score REAL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_trail_weather_date
    ON trail_weather (weather_date);

CREATE INDEX IF NOT EXISTS idx_gear_reviews_brand
    ON gear_reviews (gear_brand);

CREATE INDEX IF NOT EXISTS idx_gear_reviews_type_season
    ON gear_reviews (gear_type, weather_season);