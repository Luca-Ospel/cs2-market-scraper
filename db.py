"""
db.py
=====
Database connection config and a simple cursor helper.

All values are read from environment variables — see .env.example.
Copy that file to .env and fill in your own values. .env is listed in
.gitignore, so your password and Steam cookies never get committed.
"""

import os
from contextlib import contextmanager

import psycopg2
from dotenv import load_dotenv

load_dotenv()

DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", "5432")),
    "dbname":   os.getenv("DB_NAME", "cs2market"),
    "user":     os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
}

# Optional Steam session cookies. With these set, ingest.py uses Steam's
# direct pricehistory JSON API and Steam's much higher authenticated rate
# limit. Without them, it falls back to unauthenticated HTML scraping —
# still fully functional, just slower and more prone to rate-limit pauses.
#
# How to get these (see the README for a screenshot walkthrough):
#   1. Log into steamcommunity.com in your browser
#   2. Open DevTools (F12) → Application tab → Cookies → steamcommunity.com
#   3. Copy the values of 'steamLoginSecure' and 'sessionid' into your .env
#
# These expire after a few weeks — if ingest.py starts hitting rate limits
# it previously didn't, refresh them the same way.
STEAM_COOKIES = {
    "steamLoginSecure": os.getenv("STEAM_LOGIN_SECURE", ""),
    "sessionid":        os.getenv("STEAM_SESSION_ID", ""),
}


def get_connection():
    """Open and return a new database connection."""
    return psycopg2.connect(**DB_CONFIG)


@contextmanager
def db_cursor(conn):
    """
    Context manager that yields a cursor, commits on success,
    rolls back on any exception, and always closes the cursor.

    Usage:
        conn = get_connection()
        with db_cursor(conn) as cur:
            cur.execute("SELECT 1")
    """
    cur = conn.cursor()
    try:
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
