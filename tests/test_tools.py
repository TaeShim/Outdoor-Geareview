"""Unit tests for the agent tool layer (mocked DB and Open-Meteo responses)."""

from __future__ import annotations

import datetime as dt
import json
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

# Allow running unit tests in minimal environments without psycopg installed
if "psycopg" not in sys.modules:
    psycopg_stub = types.ModuleType("psycopg")
    psycopg_stub.Connection = object
    psycopg_stub.connect = MagicMock()
    rows_stub = types.ModuleType("psycopg.rows")
    rows_stub.dict_row = object()
    psycopg_stub.rows = rows_stub
    sys.modules["psycopg"] = psycopg_stub
    sys.modules["psycopg.rows"] = rows_stub

if "dotenv" not in sys.modules:
    dotenv_stub = types.ModuleType("dotenv")
    dotenv_stub.load_dotenv = lambda: None
    sys.modules["dotenv"] = dotenv_stub

from tools.gear import list_available_gear_filters, search_gear_reviews
from tools.trails import get_live_weather, get_trail_by_name, search_trails


def _mock_conn(cursor_side_effects):
    """Build a mock context-managed psycopg connection/cursor."""
    cursor = MagicMock()
    cursor.fetchall.side_effect = cursor_side_effects
    cursor.fetchone.side_effect = cursor_side_effects

    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn, cursor


class TestTrailTools(unittest.TestCase):
    @patch("tools.trails.get_connection")
    def test_search_trails_returns_json_serializable_rows(self, mock_get_conn):
        sample_row = {
            "id": 1,
            "name": "Ha Ling Peak Trail",
            "surface": "rock",
            "trail_visibility": "excellent",
            "sac_scale": "mountain_hiking",
            "centroid_lat": 51.0642,
            "centroid_lon": -115.4018,
            "weather_date": dt.date(2026, 12, 20),
            "temperature_2m_max": 2.5,
            "temperature_2m_min": -6.1,
            "wind_speed_10m_max": 28.4,
            "sunrise": dt.datetime(2026, 12, 20, 15, 42, tzinfo=dt.timezone.utc),
            "sunset": dt.datetime(2026, 12, 20, 23, 31, tzinfo=dt.timezone.utc),
            "uv_index_max": 1.2,
            "rain_sum": 0.0,
            "snowfall_sum": 1.5,
            "precipitation_sum": 1.5,
            "precipitation_probability_max": 45.0,
        }
        conn, cur = _mock_conn([[sample_row]])
        mock_get_conn.return_value = conn

        results = search_trails(query="Ha Ling", sac_scale="mountain", limit=5)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "Ha Ling Peak Trail")
        self.assertEqual(results[0]["latest_weather"]["weather_date"], "2026-12-20")
        self.assertEqual(results[0]["latest_weather"]["snowfall_sum"], 1.5)
        # Ensure parameterized query was used
        sql_arg, params_arg = cur.execute.call_args[0]
        self.assertIn("ILIKE %s", sql_arg)
        self.assertEqual(params_arg, ["%Ha Ling%", "%mountain%", 5])
        # Ensure JSON serializability
        json.dumps(results)

    @patch("tools.trails.get_connection")
    def test_get_trail_by_name_not_found(self, mock_get_conn):
        conn, _ = _mock_conn([None])
        mock_get_conn.return_value = conn

        result = get_trail_by_name("Nonexistent Trail")
        self.assertIsNone(result)

    def test_get_live_weather_formats_and_computes_daylight(self):
        fake_raw = {
            "weather_date": dt.date(2026, 7, 15),
            "temperature_2m_max": 21.3456,
            "temperature_2m_min": 8.2,
            "wind_speed_10m_max": 14.0,
            "sunrise": 1784116800,  # 2026-07-15T12:00:00Z
            "sunset": 1784174400,  # 2026-07-15T04:00:00Z next day (16h later)
            "uv_index_max": float("nan"),
            "rain_sum": 0.0,
            "showers_sum": 0.0,
            "snowfall_sum": 0.0,
            "precipitation_sum": 0.0,
            "precipitation_probability_max": 10.0,
        }
        fake_module = types.ModuleType("ingestion.trails_api")
        fake_module.get_weather_for_coordinate = MagicMock(return_value=fake_raw)

        with patch.dict(sys.modules, {"ingestion.trails_api": fake_module}):
            result = get_live_weather(51.0642, -115.4018, target_date="2026-07-15")

        self.assertIsNotNone(result)
        self.assertEqual(result["weather_date"], "2026-07-15")
        self.assertEqual(result["temperature_2m_max"], 21.346)
        self.assertIsNone(result["uv_index_max"])  # NaN safely converted to None
        self.assertEqual(result["daylight_hours"], 16.0)
        json.dumps(result)


class TestGearTools(unittest.TestCase):
    @patch("tools.gear.get_connection")
    def test_search_gear_reviews_returns_summary_and_citations(self, mock_get_conn):
        summary_rows = [
            {
                "gear_brand": "patagonia",
                "review_count": 4,
                "positive_count": 3,
                "neutral_count": 1,
                "negative_count": 0,
                "avg_sent_score": 0.82,
            }
        ]
        review_rows = [
            {
                "subreddit": "hikinggear",
                "sub_name": "Best rain jacket for Rockies?",
                "sub_link": "https://reddit.com/r/hikinggear/comments/abc123",
                "comment_created": dt.datetime(2026, 6, 1, 12, 0, tzinfo=dt.timezone.utc),
                "weather_season": "rain",
                "gear_type": "rain jacket",
                "gear_brand": "patagonia",
                "brand_context": "Patagonia Torrentshell kept me completely dry in heavy rain",
                "sent_label": "positive",
                "sent_score": 0.91,
            }
        ]
        conn, cur = _mock_conn([summary_rows, review_rows])
        mock_get_conn.return_value = conn

        result = search_gear_reviews(gear_type="rain jacket", weather_season="rain", limit=5)

        self.assertEqual(len(result["brand_summary"]), 1)
        self.assertEqual(result["brand_summary"][0]["brand"], "patagonia")
        self.assertEqual(len(result["reviews"]), 1)
        self.assertEqual(
            result["reviews"][0]["sub_link"],
            "https://reddit.com/r/hikinggear/comments/abc123",
        )
        self.assertEqual(cur.execute.call_count, 2)
        json.dumps(result)

    @patch("tools.gear.get_connection")
    def test_list_available_gear_filters(self, mock_get_conn):
        conn, _ = _mock_conn(
            [
                [{"gear_type": "hiking boots"}, {"gear_type": "rain jacket"}],
                [{"weather_season": "rain"}, {"weather_season": "winter"}],
                [{"gear_brand": "osprey"}, {"gear_brand": "patagonia"}],
            ]
        )
        mock_get_conn.return_value = conn

        result = list_available_gear_filters()
        self.assertEqual(result["gear_types"], ["hiking boots", "rain jacket"])
        self.assertEqual(result["weather_seasons"], ["rain", "winter"])
        self.assertEqual(result["brands"], ["osprey", "patagonia"])


if __name__ == "__main__":
    unittest.main()
