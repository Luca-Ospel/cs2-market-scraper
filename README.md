# CS2 Market Scraper

A self-hosted pipeline that scrapes historical price and volume data for
Counter-Strike 2 items from the Steam Community Market and stores it in
PostgreSQL as clean daily candles, ready for whatever you want to build
on top — a dashboard, a trading model, a personal price-alert bot.

This repo stops at daily price/volume data. It deliberately doesn't
include leaderboard or ranking logic (gainers/losers, trending, etc.) —
that kind of analysis depends heavily on your own item set and what
"significant" means for it, so baking one set of assumptions into a
general-purpose scraper felt like the wrong call. `price_daily` is the
clean jumping-off point for whatever shape you want that to take.

## What it does

- Scrapes full price history (not just current price) for any CS2 item —
  weapon skins, knives, gloves, cases, stickers, agents, and more
- Stores every observation in Postgres, with hourly granularity for the
  last ~30 days and daily granularity further back (matching what Steam
  itself returns)
- Rolls raw observations up into daily open/close/volume candles
- Automatically skips items that were scraped recently, so a scheduled
  re-run only fetches what's actually gone stale
- Scrapes concurrently across multiple worker threads with automatic
  rate-limit backoff, so tracking thousands of items takes minutes, not hours
- Includes a discovery script that can pull the entire CS2 market
  (30,000+ items) directly from Steam's own search index

## Architecture

```
tracked_items.py  ──▶  ingest.py  ──▶  price_snapshots (raw observations)
                                              │
                                              ▼
                                     rollup.py: refresh_price_daily()
                                              │
                                              ▼
                                    price_daily (daily candles)
                                              │
                                              ▼
                                    ← your own analysis goes here
```

| File                  | Role                                                                 |
|-----------------------|-----------------------------------------------------------------------|
| `steamdata/`           | Low-level client for Steam's Market pages and search endpoint         |
| `db.py`                | Database connection config, reads secrets from `.env`                 |
| `tracked_items.py`     | The list of items to scrape (starter list — see below)                |
| `ingest.py`            | Scrapes price history and writes it to `price_snapshots`              |
| `rollup.py`            | Rolls raw snapshots up into daily open/close/volume candles           |
| `run.py`               | Main entry point — runs the full pipeline end to end                  |
| `search.py`            | CLI helper to find an item's exact `market_hash_name`                  |
| `discover.py`          | Bulk-discovers items across the whole CS2 market                      |
| `schema.sql`           | Full database schema — run this once to set up Postgres               |

## Requirements

- Python 3.10+
- PostgreSQL 13+ (any recent version works — no extensions required
  beyond the built-in `pg_trgm`, which the schema enables automatically)

## Setup

**1. Clone the repo and install dependencies**

```bash
git clone <this-repo-url>
cd cs2-market-scraper
pip install -r requirements.txt
```

**2. Create a database and run the schema**

```sql
CREATE DATABASE cs2market;
```

Then, connected to that database (e.g. via `psql` or a GUI client like
DBeaver), run the entire contents of `schema.sql`.

**3. Configure your environment**

```bash
cp .env.example .env
```

Open `.env` and fill in your Postgres password. Everything else has a
sensible default.

**4. (Recommended) Add Steam session cookies**

Without this step the scraper still works — it just falls back to slower,
unauthenticated HTML scraping and hits rate limits sooner. To speed it up
significantly:

1. Log into [steamcommunity.com](https://steamcommunity.com) in your browser
2. Open DevTools (F12) → **Application** tab → **Cookies** → `steamcommunity.com`
3. Copy the values of `steamLoginSecure` and `sessionid` into `STEAM_LOGIN_SECURE`
   and `STEAM_SESSION_ID` in your `.env`

These cookies expire after a few weeks. If the scraper starts hitting rate
limits it previously didn't, refresh them the same way.

**5. Run it**

```bash
python run.py
```

The included `tracked_items.py` is a small starter list (~35 items) so
this finishes in well under a minute and you can confirm everything works
before scaling up.

## Usage

**Run the full pipeline** (scrape → roll up into daily candles):
```bash
python run.py
```
Safe to re-run on a schedule — items scraped within the last 90 minutes
are automatically skipped, so repeated runs only fetch what's gone stale.
Schedule it with cron (Linux/Mac) or Task Scheduler (Windows) every 30–60
minutes to keep `price_daily` fresh.

**Find an item's exact identifier:**
```bash
python search.py "AK-47 Redline"
```
Steam identifies every item by an exact string (its `market_hash_name`) —
this prints matching items and a ready-to-paste line for `tracked_items.py`.

**Grow your tracked item list automatically:**
```bash
python discover.py                    # default: 10+ sell listings
python discover.py --min-listings 50  # more selective, fewer items
```
Paginates through Steam's own market search across multiple sort orders
to discover thousands of items at once, merges them with your existing
`tracked_items.py`, and writes the result back out. Takes 15–30 minutes
depending on the threshold — it's a one-time (or occasional) operation,
not something you run on every scrape.

## How it works

**Two-tier scraping.** With Steam session cookies configured, `ingest.py`
hits Steam's direct `pricehistory` JSON endpoint — small, clean responses,
no parsing required. Without cookies, it falls back to loading the full
Market HTML page and extracting the price history embedded in Steam's
React-Query cache (this is what the original `steamdata` client does).
Both paths are always available; the JSON path is just faster and hits
rate limits less often.

**Concurrent workers with backoff.** `run_ingestion()` splits the item
list across multiple worker threads (5 by default), each with its own
session and database connection. When Steam rate-limits a request, that
worker backs off exponentially (60s → 120s → 240s) and retries — other
workers keep going in the meantime.

**Staleness filtering.** Every successful fetch stamps `last_scraped_at`
on that item. Before scraping, `run_ingestion()` filters the tracked list
down to only items older than `min_age_minutes` (90 by default). This is
what makes it safe to schedule `run.py` frequently — a run where nothing
has gone stale finishes in seconds.

## Database schema

| Table                | Purpose                                                          |
|-----------------------|-------------------------------------------------------------------|
| `items`               | One row per tracked item — name, type, rarity, case pool, etc.    |
| `price_snapshots`     | Every raw price/volume observation, hourly or daily                |
| `price_daily`         | Rolled-up daily open/close/volume candles — the repo's output      |

## Other games

Steam's Community Market isn't CS2-specific, and neither is most of this
pipeline. `steamdata/` already takes an `app_id` parameter for every
call — that was true even before this repo existed, since it's just how
Steam's endpoints work. `rollup.py` is fully generic too: it only ever
touches `item_id`/`price`/`volume`, nothing CS2-specific at all.

What's actually CS2-specific:

- **`APP_ID = 730`** at the top of `ingest.py` and `discover.py` — change
  this to `570` (Dota 2), `440` (TF2), or any other game's app ID and
  those two files fetch and store that game's raw price/volume data correctly.
- **`parse_market_hash_name()`** in `ingest.py` — this is real CS2-specific
  logic (StatTrak/Souvenir prefixes, wear exteriors, the ★ knife/glove
  marker). Steam doesn't have a universal item taxonomy; Dota 2 has its
  own quality/effect system, TF2 has qualities and killstreak tiers, and
  so on. Pointing `APP_ID` at another game will still scrape and store
  correct raw data — every item just falls through to `item_type="other"`
  until this function gets a rewrite for that game's own item structure.
- **`tracked_items.py`** and **`ACTIVE_CASES`/`LEGACY_CASES`** in
  `discover.py` are CS2 data, not code — swap the former for another
  game's item list; the latter (Valve's case-drop-pool system) just won't
  match anything for a different game, which is harmless.

So: scraping and storing another game's raw market data is a one-line
change. Getting the same structured item metadata CS2 gets here is a
real (but scoped) per-game piece of work.

## Notes and limitations

- This scrapes Steam's own Community Market only — it does not aggregate
  prices across third-party marketplaces (Buff, Skinport, CSFloat, etc.).
- Prices reflect the currency of whichever Steam account's cookies you
  use (or no currency preference at all, unauthenticated). Normalize to
  a single currency at query time if your deployment needs to support
  multiple regions.
- This relies on Steam's undocumented Market page structure and search
  endpoint. Both can change without notice — if scraping suddenly stops
  working, `steamdata/steamdata.py`'s `_extract_*` functions are the
  most likely place to need updating.
- Not affiliated with Valve. Use at a reasonable request rate — the
  built-in delays and backoff exist for a reason.

## License

MIT — see `LICENSE`.
