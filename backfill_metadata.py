"""
backfill_metadata.py
====================
Fills collection / min_float / max_float for items already in the database,
without scraping Steam. Run once after applying migrations/001_add_float_range.sql.

    python backfill_metadata.py
"""
from db import get_connection, db_cursor
from ingest import parse_market_hash_name
from metadata import enrich

conn = get_connection()
with db_cursor(conn) as cur:
    cur.execute("SELECT item_id, market_hash_name FROM items")
    rows = cur.fetchall()

updated = 0
for item_id, name in rows:
    parsed = enrich(parse_market_hash_name(name, commodity=0))
    if parsed["min_float"] is None and parsed["collection"] is None:
        continue
    with db_cursor(conn) as cur:
        cur.execute(
            """UPDATE items
               SET collection = COALESCE(%s, collection),
                   min_float  = %s,
                   max_float  = %s
               WHERE item_id = %s""",
            (parsed["collection"], parsed["min_float"], parsed["max_float"], item_id),
        )
    updated += 1

print(f"Updated {updated} of {len(rows)} items")
conn.close()
