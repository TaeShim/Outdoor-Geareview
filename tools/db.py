"""Shared PostgreSQL connection helper for agent tools."""

from __future__ import annotations

import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row


def get_connection() -> psycopg.Connection:
    """Open a PostgreSQL connection using DATABASE_URL from the environment / .env."""
    load_dotenv()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Add it to your .env file (see .env.example)."
        )
    return psycopg.connect(database_url, row_factory=dict_row)
