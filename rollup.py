"""
rollup.py
=========
Aggregates raw price_snapshots into daily open/close/volume candles.

    refresh_price_daily(conn)

Safe to run repeatedly — it upserts, so re-running never produces
duplicate rows, it just refreshes today's (and any backfilled) candle.

This is the only derived-data step in this repo. Leaderboards, gainers/
losers rankings, or anything else built on top of price_daily is left to
whatever you're building on top of this scraper — the volume thresholds
that kind of ranking needs depend heavily on your specific item set and
liquidity distribution, so baking one set of assumptions into a general
scraper felt like the wrong call. price_daily is the clean jumping-off
point for that layer, whatever shape you want it to take.
"""

import logging
from db import db_cursor

log = logging.getLogger(__name__)


def refresh_price_daily(conn):
    """
    Aggregate the raw hourly/daily price_snapshots into one row per item per day
    in the price_daily table, computing open price, close price, and total volume.

    Steam gives us hourly data for the last ~30 days and daily data for older history.
    This function handles both — the DATE() grouping collapses them into day buckets.
    """
    sql = """
        INSERT INTO price_daily (item_id, day, open_price, close_price, volume)

        SELECT
            item_id,
            DATE(ts AT TIME ZONE 'UTC')                        AS day,

            -- First price seen that day = open
            MAX(price) FILTER (WHERE rn_asc  = 1)             AS open_price,

            -- Last price seen that day = close
            MAX(price) FILTER (WHERE rn_desc = 1)             AS close_price,

            -- Total units sold that day
            SUM(volume)                                        AS volume

        FROM (
            -- Rank each snapshot within its day, both ascending and descending
            SELECT
                item_id,
                ts,
                price,
                volume,
                ROW_NUMBER() OVER (
                    PARTITION BY item_id, DATE(ts AT TIME ZONE 'UTC')
                    ORDER BY ts ASC
                ) AS rn_asc,
                ROW_NUMBER() OVER (
                    PARTITION BY item_id, DATE(ts AT TIME ZONE 'UTC')
                    ORDER BY ts DESC
                ) AS rn_desc
            FROM price_snapshots
        ) ranked

        GROUP BY item_id, DATE(ts AT TIME ZONE 'UTC')

        -- If a day already exists, overwrite it (new data may have come in)
        ON CONFLICT (item_id, day) DO UPDATE
            SET open_price  = EXCLUDED.open_price,
                close_price = EXCLUDED.close_price,
                volume      = EXCLUDED.volume;
    """
    with db_cursor(conn) as cur:
        cur.execute(sql)
    log.info("price_daily rollup complete")
