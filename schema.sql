-- ═══════════════════════════════════════════════════════════════════════════
-- CS2 Market Scraper — database schema
-- ═══════════════════════════════════════════════════════════════════════════
-- Run this once against a fresh database to create every table the pipeline
-- needs. In DBeaver: open a SQL editor connected to your database and run
-- this whole file (Alt+X / the "Execute Script" button).
--
-- Notes:
--   - `last_scraped_at` tracks when WE last fetched an item (not the
--     timestamp of its most recent trade) — this is what makes the
--     staleness filter in ingest.py work correctly.
--   - The item_type/exterior/stattrak/souvenir/case_pool columns reflect
--     CS2's item taxonomy specifically (see ingest.py's parse_market_hash_name
--     for why). Tracking a different game's items works fine with these
--     columns left NULL.
-- ═══════════════════════════════════════════════════════════════════════════

-- Enables fuzzy/trigram search (used for item name lookups)
CREATE EXTENSION IF NOT EXISTS pg_trgm;


-- ── Item master table ─────────────────────────────────────────────────────────
CREATE TABLE items (
    item_id          BIGSERIAL PRIMARY KEY,
    market_hash_name TEXT NOT NULL UNIQUE,
    weapon           TEXT,                 -- 'AK-47', NULL for cases/stickers/agents
    skin_name        TEXT,                 -- 'Redline'
    item_type        TEXT NOT NULL,        -- weapon_skin | knife | glove | case | sticker
                                            -- agent | music_kit | graffiti | capsule | etc.
    exterior         TEXT,                 -- Factory New ... Battle-Scarred, or NULL
    rarity           TEXT,
    stattrak         BOOLEAN NOT NULL DEFAULT false,
    souvenir         BOOLEAN NOT NULL DEFAULT false,
    collection       TEXT,                 -- 'The 2018 Inferno Collection' (from metadata.py)
    min_float        NUMERIC(8,7),         -- skin-level float floor, NULL if unknown
    max_float        NUMERIC(8,7),         -- skin-level float cap, NULL if unknown
    case_pool        TEXT,                 -- 'active' | 'legacy' | 'armory' — cases only
    is_active        BOOLEAN NOT NULL DEFAULT true,
    last_scraped_at  TIMESTAMPTZ           -- when we last successfully fetched this item
);

CREATE INDEX idx_items_name_trgm ON items USING gin (market_hash_name gin_trgm_ops);


-- ── Raw price history ──────────────────────────────────────────────────────────
-- One row per item per observation. Hourly granularity for the last ~30 days,
-- daily for older history (that's what Steam itself returns).
CREATE TABLE price_snapshots (
    item_id BIGINT      NOT NULL REFERENCES items(item_id),
    ts      TIMESTAMPTZ NOT NULL,
    price   NUMERIC(12,2) NOT NULL,
    volume  INTEGER       NOT NULL,
    PRIMARY KEY (item_id, ts)
);


-- ── Daily rollup ───────────────────────────────────────────────────────────────
-- One row per item per calendar day (open/close/volume), built from
-- price_snapshots by refresh_price_daily() in rollup.py. This is the natural
-- jumping-off point for whatever analysis you build on top — leaderboards,
-- charts, alerts. That layer isn't part of this repo; see the README.
CREATE TABLE price_daily (
    item_id     BIGINT        NOT NULL REFERENCES items(item_id),
    day         DATE          NOT NULL,
    open_price  NUMERIC(12,2),
    close_price NUMERIC(12,2),
    volume      INTEGER,
    PRIMARY KEY (item_id, day)
);

