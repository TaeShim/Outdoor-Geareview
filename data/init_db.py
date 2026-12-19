import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def run_sql_file(path: Path, conn: psycopg.Connection) -> None:
    """Read a .sql file and execute it against the PostgreSQL connection."""
    sql_text = path.read_text(encoding="utf-8")
    with conn.cursor() as cursor:
        cursor.execute(sql_text)


def main() -> None:
    """
    Load DATABASE_URL from environment variables (or .env), connect to PostgreSQL,
    and initialize the schema defined in schema.sql.
    """
    load_dotenv()

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Add it to your .env file (see .env.example)."
        )

    with psycopg.connect(database_url) as conn:
        run_sql_file(SCHEMA_PATH, conn)
        print("Database initialized successfully")


if __name__ == "__main__":
    main()
