"""
config.py — single place for connection settings.

Every script reads its DB connection details from environment variables so the
same code runs locally, in Docker, or in CI without edits. Sensible defaults
match the docker-compose.yml in this repo.
"""
import os


def pg_params() -> dict:
    """Return PostgreSQL connection kwargs for psycopg2.connect()."""
    return {
        "host":     os.getenv("PG_HOST", "localhost"),
        "port":     int(os.getenv("PG_PORT", "5432")),
        "dbname":   os.getenv("PG_DB", "yelp"),
        "user":     os.getenv("PG_USER", "postgres"),
        "password": os.getenv("PG_PASSWORD", ""),
    }


def mongo_uri() -> str:
    """Return the MongoDB connection URI."""
    return os.getenv("MONGO_URI", "mongodb://localhost:27017")


def mongo_db_name() -> str:
    return os.getenv("MONGO_DB", "yelp")


# How many of the most recent reviews to embed inside each business document.
EMBED_RECENT_REVIEWS = int(os.getenv("EMBED_RECENT_REVIEWS", "5"))
