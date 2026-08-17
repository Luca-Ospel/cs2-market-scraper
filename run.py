"""
run.py
======
The main entry point. Run this file to scrape Steam and build daily candles.

    python run.py

What it does (in order):
    1. Scrapes price history for every item in tracked_items.py
    2. Rolls up raw snapshots into daily open/close/volume candles

Schedule this to run every 30–60 minutes using:
    Windows  →  Task Scheduler
    Mac/Linux →  cron, e.g.:
                 */30 * * * * cd /path/to/cs2-market-scraper && python run.py >> logs/run.log 2>&1
"""

import logging

from db import get_connection
from ingest import run_ingestion
from rollup import refresh_price_daily
from tracked_items import ITEMS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


if __name__ == "__main__":

    log.info("══════════════════════════════════════")
    log.info("  Market refresh starting")
    log.info("  Tracking %d items", len(ITEMS))
    log.info("══════════════════════════════════════")

    # ── Step 1: Scrape ────────────────────────────────────────────────────────
    # With Steam cookies: uses the direct JSON API with 5 concurrent workers.
    # Without cookies: falls back to HTML scraping (slower, more rate limits).
    # Items scraped within the last 90 minutes are skipped automatically.
    log.info("Step 1/2 — Scraping Steam Market…")
    run_ingestion(ITEMS, delay=0.5, workers=5)

    # ── Step 2: Roll up daily candles ─────────────────────────────────────────
    # Aggregates the raw hourly snapshots into one open/close/volume row per day.
    log.info("Step 2/2 — Building daily candles…")
    conn = get_connection()
    refresh_price_daily(conn)
    conn.close()

    log.info("══════════════════════════════════════")
    log.info("  Done. price_daily is up to date.")
    log.info("══════════════════════════════════════")

