"""
ingest.py
=========
Scrapes Steam Market price history and writes it into the database.

Two key optimisations over the original approach:

1. Uses Steam's direct pricehistory JSON API instead of loading and parsing
   the full HTML page. Responses are ~5-20 KB instead of 100-200 KB, and
   no React-Query state extraction is needed. Requires Steam auth cookies.
   Falls back to HTML scraping (steamdata.py) if no cookies are configured.

2. Runs multiple worker threads concurrently, each fetching their own slice
   of the item list. With 5 workers and 0.5s delay, 2,000 items takes
   roughly 5-10 minutes instead of 100+ minutes.

Main entry point:
    run_ingestion(items)

Other games: everything in this file scrapes and stores raw price/volume
data in a game-agnostic way — only APP_ID below and the CS2-specific
parsing in parse_market_hash_name() assume Counter-Strike 2. Change APP_ID
to point the fetch calls at another game's market; parse_market_hash_name()
would need a different implementation for that game's own item taxonomy
(StatTrak/exterior/knives are CS2 concepts, not general Steam Market ones).
"""

import re
import time
import threading
import logging
import requests
import pandas as pd

from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from psycopg2.extras import execute_values

from steamdata import SteamData, build_listings_url   # HTML fallback
from db import get_connection, db_cursor
from metadata import enrich

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  [worker-%(thread)d]  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── Constants ──────────────────────────────────────────────────────────────────

# Steam application ID — every fetch in this file scrapes this game's market.
# 730 = Counter-Strike 2, 570 = Dota 2, 440 = Team Fortress 2, and so on for
# any game with a tradable Steam Community Market. Swapping this alone gets
# you raw price/volume history for another game; parse_market_hash_name()
# below is CS2-specific and would need its own version per game (see note
# on that function for why).
APP_ID = 730

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# Direct pricehistory JSON API — much faster than HTML scraping
_API_URL = (
    "https://steamcommunity.com/market/pricehistory/"
    "?currency=1&appid={appid}&market_hash_name={name}"
)

# Rate-limit detection: Steam's rate-limit HTML page is small (~94-97k chars)
# Only used for the HTML fallback path
_RATE_LIMIT_PAGE_MAX = 120_000

# Exponential backoff for rate limits: 60s, 120s, 240s (capped)
_BACKOFF_BASE  = 60
_BACKOFF_MAX   = 240


# ── Item name parser ───────────────────────────────────────────────────────────
# CS2-SPECIFIC. Steam doesn't have a universal item taxonomy — each game
# defines its own. CS2's is wear exteriors + StatTrak + Souvenir + knives/
# gloves via a ★ prefix; Dota 2 uses qualities (Genuine/Unusual/Inscribed/...)
# and effect/gem systems; TF2 uses qualities (Unique/Vintage/Strange/...)
# plus killstreak tiers. Pointing APP_ID at another game will still fetch
# and store raw price/volume data correctly (rollup.py is fully generic —
# it only ever touches price/volume/item_id), but every item will fall
# through to item_type="other" here until this function gets a per-game
# rewrite.

EXTERIORS = {"Factory New", "Minimal Wear", "Field-Tested", "Well-Worn", "Battle-Scarred"}

SPECIAL_PREFIXES = {
    "Sticker":         "sticker",
    "Music Kit":       "music_kit",
    "Patch":           "patch",
    "Sealed Graffiti": "graffiti",
    "Graffiti":        "graffiti",
    "Charm":           "charm",
}

GLOVE_NAMES = {
    "Sport Gloves", "Hand Wraps", "Moto Gloves", "Specialist Gloves",
    "Driver Gloves", "Bloodhound Gloves", "Hydra Gloves",
    "Broken Fang Gloves", "Wraith Wraps",
}


def parse_market_hash_name(name: str, commodity: int, case_pool: str = None) -> dict:
    row = {
        "market_hash_name": name,
        "weapon":     None,
        "skin_name":  None,
        "item_type":  "other",
        "exterior":   None,
        "rarity":     None,
        "stattrak":   False,
        "souvenir":   False,
        "collection": None,
        "case_pool":  case_pool,
        "is_active":  True,
    }

    working = name

    if working.startswith("StatTrak™ "):
        row["stattrak"] = True
        working = working[len("StatTrak™ "):]
    elif working.startswith("Souvenir "):
        row["souvenir"] = True
        working = working[len("Souvenir "):]

    if "|" not in working:
        if commodity:
            if "Case" in working:
                row["item_type"] = "case"
            elif "Capsule" in working:
                row["item_type"] = "capsule"
            elif "Package" in working or "Pass" in working:
                row["item_type"] = "package"
            else:
                row["item_type"] = "commodity"
        else:
            row["item_type"] = "agent"
        return row

    prefix = working.split("|", 1)[0].strip()
    if prefix in SPECIAL_PREFIXES:
        row["item_type"] = SPECIAL_PREFIXES[prefix]
        return row

    is_special = working.startswith("★ ")
    if is_special:
        working = working[2:]
        prefix  = working.split("|", 1)[0].strip()
        row["item_type"] = "glove" if prefix in GLOVE_NAMES else "knife"
    else:
        row["item_type"] = "weapon_skin"

    weapon_part, skin_part = working.split("|", 1)
    row["weapon"]   = weapon_part.strip()
    skin_part       = skin_part.strip()

    m = re.search(r'\(([^)]+)\)$', skin_part)
    if m and m.group(1) in EXTERIORS:
        row["exterior"]  = m.group(1)
        row["skin_name"] = skin_part[: m.start()].strip()
    else:
        row["skin_name"] = skin_part

    return row


# ── Database helpers ───────────────────────────────────────────────────────────

def upsert_item(conn, parsed: dict) -> int:
    sql = """
        INSERT INTO items
            (market_hash_name, weapon, skin_name, item_type, exterior,
             rarity, stattrak, souvenir, collection, case_pool, is_active,
             min_float, max_float)
        VALUES
            (%(market_hash_name)s, %(weapon)s, %(skin_name)s, %(item_type)s,
             %(exterior)s, %(rarity)s, %(stattrak)s, %(souvenir)s,
             %(collection)s, %(case_pool)s, %(is_active)s,
             %(min_float)s, %(max_float)s)
        ON CONFLICT (market_hash_name) DO UPDATE
            SET case_pool  = EXCLUDED.case_pool,
                is_active  = EXCLUDED.is_active,
                collection = COALESCE(EXCLUDED.collection, items.collection),
                min_float  = COALESCE(EXCLUDED.min_float,  items.min_float),
                max_float  = COALESCE(EXCLUDED.max_float,  items.max_float)
        RETURNING item_id
    """
    with db_cursor(conn) as cur:
        cur.execute(sql, parsed)
        return cur.fetchone()[0]


def ingest_snapshots(conn, item_id: int, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    rows = [
        (item_id, row.Datetime.to_pydatetime(), float(row.Price), int(row.Volume))
        for row in df.itertuples()
    ]
    sql = """
        INSERT INTO price_snapshots (item_id, ts, price, volume)
        VALUES %s
        ON CONFLICT (item_id, ts) DO UPDATE
            SET price  = EXCLUDED.price,
                volume = EXCLUDED.volume
    """
    with db_cursor(conn) as cur:
        execute_values(cur, sql, rows)
    return len(rows)


def stamp_scraped(conn, item_id: int):
    with db_cursor(conn) as cur:
        cur.execute(
            "UPDATE items SET last_scraped_at = NOW() WHERE item_id = %s",
            (item_id,)
        )


# ── Staleness filter ───────────────────────────────────────────────────────────

def get_stale_items(conn, items: list[dict], min_age_minutes: int) -> list[dict]:
    """Return only items not scraped within min_age_minutes."""
    if not items:
        return []
    with db_cursor(conn) as cur:
        cur.execute("SELECT market_hash_name, last_scraped_at FROM items")
        last_scraped = {row[0]: row[1] for row in cur.fetchall()}

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=min_age_minutes)
    stale  = []

    for item in items:
        name = item["market_hash_name"]
        last = last_scraped.get(name)
        if last is None:
            stale.append(item)
        else:
            ts = last.replace(tzinfo=timezone.utc) if last.tzinfo is None else last
            if ts < cutoff:
                stale.append(item)

    return stale


# ── Price history fetching ─────────────────────────────────────────────────────

def _parse_steam_date(s: str) -> datetime:
    """
    Parse Steam's unusual price history date format.
    Examples: "Sep 18 2023 01: +0",  "Sep  8 2023 01: +0"
    """
    # Strip the ": +0" timezone suffix
    clean = re.sub(r'\s*:?\s*\+\d+\s*$', '', s.strip())
    clean = ' '.join(clean.split())   # collapse any double-spaces
    for fmt in ("%b %d %Y %H", "%b %d %Y"):
        try:
            return datetime.strptime(clean, fmt)
        except ValueError:
            continue
    raise ValueError(f"Cannot parse Steam date: {s!r}")


def _fetch_via_api(session: requests.Session, market_hash_name: str) -> pd.DataFrame | None:
    """
    Fetch price history from the direct Steam pricehistory JSON API.
    Returns a DataFrame, an empty DataFrame, or None if the API call failed
    (not authenticated, rate-limited, network error, etc.)
    """
    encoded = requests.utils.quote(market_hash_name, safe='')
    url     = _API_URL.format(appid=APP_ID, name=encoded)

    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None

        data = resp.json()
        if not data.get("success"):
            return None   # not authenticated or rate-limited

        prices = data.get("prices", [])
        if not prices:
            return pd.DataFrame(columns=["Datetime", "Price", "Volume"])

        rows = []
        for entry in prices:
            try:
                rows.append({
                    "Datetime": _parse_steam_date(entry[0]),
                    "Price":    float(entry[1]),
                    "Volume":   int(entry[2]),
                })
            except (ValueError, IndexError):
                continue

        if not rows:
            return pd.DataFrame(columns=["Datetime", "Price", "Volume"])

        return (
            pd.DataFrame(rows)
            .sort_values("Datetime")
            .reset_index(drop=True)
        )

    except Exception:
        return None


def _fetch_via_html(session: requests.Session, market_hash_name: str, commodity: int) -> pd.DataFrame | None:
    """
    Fallback: fetch price history by loading the full Steam Market HTML page
    and parsing the embedded React-Query JSON (original steamdata.py approach).
    Returns a DataFrame or None on failure.
    """
    url = build_listings_url(APP_ID, market_hash_name)
    mhn = None if commodity else market_hash_name
    try:
        return SteamData(url, market_hash_name=mhn, session=session)
    except ValueError as e:
        msg = str(e)
        # Detect rate-limit by page size in the error message
        match = re.search(r'page length: (\d+) chars', msg)
        if match and int(match.group(1)) < _RATE_LIMIT_PAGE_MAX:
            return None   # signal: rate-limited
        log.warning("HTML fetch failed for %r: %s", market_hash_name, msg[:120])
        return False       # signal: genuine failure (not rate-limit)
    except Exception as e:
        log.error("Unexpected HTML fetch error for %r: %s", market_hash_name, e)
        return False


# ── Per-item pipeline ──────────────────────────────────────────────────────────

def ingest_item(
    conn,
    market_hash_name: str,
    commodity: int,
    case_pool: str,
    session: requests.Session,
    use_api: bool,
) -> str:
    """
    Fetch and store price history for one item.

    Returns one of:  "ok"  |  "rate_limited"  |  "failed"
    """
    parsed = enrich(parse_market_hash_name(market_hash_name, commodity, case_pool))
    try:
        item_id = upsert_item(conn, parsed)
    except Exception as e:
        log.error("DB upsert failed for %r: %s", market_hash_name, e)
        return "failed"

    # ── Fetch ────────────────────────────────────────────────────────────────
    df = None

    if use_api:
        df = _fetch_via_api(session, market_hash_name)
        if df is None:
            # API returned success=false — likely rate-limited or not authed
            # Fall through to HTML fallback
            df_fallback = _fetch_via_html(session, market_hash_name, commodity)
            if df_fallback is None:
                return "rate_limited"
            if df_fallback is False:
                return "failed"
            df = df_fallback
    else:
        result = _fetch_via_html(session, market_hash_name, commodity)
        if result is None:
            return "rate_limited"
        if result is False:
            return "failed"
        df = result

    # ── Store ────────────────────────────────────────────────────────────────
    try:
        n = ingest_snapshots(conn, item_id, df)
        stamp_scraped(conn, item_id)
        log.info("✓  %-60s  %d rows", market_hash_name, n)
        return "ok"
    except Exception as e:
        log.error("DB write failed for %r: %s", market_hash_name, e)
        return "failed"


# ── Session factory ────────────────────────────────────────────────────────────

def _make_session(cookies: dict | None) -> tuple[requests.Session, bool]:
    """
    Build a requests.Session.
    Returns (session, use_api) where use_api=True when cookies are present.
    """
    from db import STEAM_COOKIES
    cookies = cookies or STEAM_COOKIES

    s = requests.Session()
    s.headers.update({"User-Agent": _USER_AGENT})

    use_api = bool(cookies.get("steamLoginSecure"))
    if use_api:
        s.cookies.update(cookies)
    return s, use_api


# ── Worker thread ──────────────────────────────────────────────────────────────

def _worker(
    items_chunk:  list[dict],
    delay:        float,
    counters:     dict,
    counter_lock: threading.Lock,
):
    """
    Thread worker: fetches items_chunk sequentially.
    Each thread has its own session and DB connection.
    """
    session, use_api = _make_session(None)
    conn             = get_connection()

    backoff_secs  = _BACKOFF_BASE
    rl_streak     = 0   # consecutive rate-limit hits

    for i, item in enumerate(items_chunk):
        name      = item["market_hash_name"]
        commodity = item.get("commodity", 1)
        pool      = item.get("case_pool")

        result = ingest_item(conn, name, commodity, pool, session, use_api)

        if result == "rate_limited":
            rl_streak += 1
            pause = min(backoff_secs * rl_streak, _BACKOFF_MAX)
            log.warning(
                "Rate limited on %r — pausing %ds (streak: %d)",
                name, pause, rl_streak,
            )
            time.sleep(pause)
            # Retry once after the pause
            result = ingest_item(conn, name, commodity, pool, session, use_api)
            if result == "ok":
                rl_streak = 0

        else:
            rl_streak = 0

        with counter_lock:
            counters[result if result in ("ok", "failed") else "failed"] += 1

        if i < len(items_chunk) - 1:
            time.sleep(delay)

    conn.close()


# ── Main entry point ───────────────────────────────────────────────────────────

def run_ingestion(
    items:           list[dict],
    delay:           float = 0.5,
    workers:         int   = 5,
    min_age_minutes: int   = 90,
):
    """
    Ingest all stale items using concurrent worker threads.

    Parameters
    ----------
    items           List of dicts from tracked_items.py
    delay           Seconds each worker waits between its own requests (default 0.5s)
    workers         Number of concurrent workers (default 5)
    min_age_minutes Skip items scraped more recently than this (default 90m).
                    Set to 0 to force-refresh everything.
    """
    # ── Staleness filter ──────────────────────────────────────────────────────
    conn_main = get_connection()

    if min_age_minutes > 0:
        to_fetch = get_stale_items(conn_main, items, min_age_minutes)
        skipped  = len(items) - len(to_fetch)
        if skipped:
            log.info(
                "Skipping %d / %d items — scraped within the last %d minutes",
                skipped, len(items), min_age_minutes,
            )
    else:
        to_fetch = list(items)

    conn_main.close()

    if not to_fetch:
        log.info("All %d items are up to date — nothing to fetch", len(items))
        return

    # ── Show auth status once ─────────────────────────────────────────────────
    from db import STEAM_COOKIES
    if STEAM_COOKIES.get("steamLoginSecure"):
        log.info(
            "Authenticated Steam session — using direct JSON API with %d workers @ %.1fs delay",
            workers, delay,
        )
        est_minutes = round(len(to_fetch) / workers / (1 / (delay + 0.3)) / 60, 1)
    else:
        log.info(
            "No Steam cookies — using HTML scraping with %d workers @ %.1fs delay "
            "(add cookies to db.py for ~3x speedup)",
            workers, delay,
        )
        est_minutes = round(len(to_fetch) / workers / (1 / (delay + 0.8)) / 60, 1)

    log.info(
        "Fetching %d items across %d workers — estimated %.0f minutes",
        len(to_fetch), workers, est_minutes,
    )

    # ── Distribute items across workers (round-robin) ─────────────────────────
    chunks = [to_fetch[i::workers] for i in range(workers)]
    chunks = [c for c in chunks if c]   # drop empty chunks if fewer items than workers

    counters     = {"ok": 0, "failed": 0}
    counter_lock = threading.Lock()

    # ── Run workers ───────────────────────────────────────────────────────────
    with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
        futures = [
            pool.submit(_worker, chunk, delay, counters, counter_lock)
            for chunk in chunks
        ]
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as e:
                log.error("Worker crashed: %s", e)

    log.info(
        "Ingestion complete — %d succeeded, %d failed (out of %d fetched)",
        counters["ok"], counters["failed"], len(to_fetch),
    )
