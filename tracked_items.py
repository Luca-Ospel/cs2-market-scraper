"""
tracked_items.py
================
The list of CS2 items the pipeline scrapes and tracks.

This starter list is intentionally small (~35 items) so a fresh clone can
run `python run.py` and see real results in under a minute, without waiting
on a long first scrape.

To grow this list, run:
    python discover.py                    # adds thousands of items automatically
    python search.py "item name"          # find and add one item at a time

Each entry is a dict with:
    market_hash_name  str   The exact Steam identifier
    commodity         int   1 = cases/stickers/music kits  |  0 = weapon skins/knives
    case_pool         str   "active" | "armory" | "legacy" — cases only, omit otherwise

IMPORTANT: Valve rotates the active drop pool occasionally. Check in-game
(Inventory → drop a case) or community sources to confirm which cases are
currently active vs. legacy, and update case_pool accordingly.

Note: this file (and discover.py's ACTIVE_CASES/LEGACY_CASES sets) are the
CS2-specific "data" layer — if you point APP_ID in ingest.py/discover.py at
a different game, you'd swap this file out for that game's own item list
rather than editing this one.
"""

ITEMS = [

    # ── Active drop pool cases ────────────────────────────────────────────────
    {"market_hash_name": "Kilowatt Case",            "commodity": 1, "case_pool": "active"},
    {"market_hash_name": "Dreams & Nightmares Case",  "commodity": 1, "case_pool": "active"},
    {"market_hash_name": "Revolution Case",           "commodity": 1, "case_pool": "active"},

    # ── Armory cases (purchasable, not drops) ─────────────────────────────────
    {"market_hash_name": "Fever Case",                "commodity": 1, "case_pool": "armory"},
    {"market_hash_name": "Gallery Case",               "commodity": 1, "case_pool": "armory"},

    # ── Legacy cases (no longer drop in-game) ─────────────────────────────────
    {"market_hash_name": "Chroma Case",                     "commodity": 1, "case_pool": "legacy"},
    {"market_hash_name": "Huntsman Weapon Case",             "commodity": 1, "case_pool": "legacy"},
    {"market_hash_name": "Operation Bravo Case",             "commodity": 1, "case_pool": "legacy"},
    {"market_hash_name": "CS:GO Weapon Case",                "commodity": 1, "case_pool": "legacy"},
    {"market_hash_name": "eSports 2013 Case",                "commodity": 1, "case_pool": "legacy"},

    # ── Popular weapon skins ───────────────────────────────────────────────────
    # commodity=0 because skins have multiple wear variants (FN, FT, etc.)
    {"market_hash_name": "AK-47 | Redline (Field-Tested)",           "commodity": 0},
    {"market_hash_name": "AK-47 | Asiimov (Field-Tested)",           "commodity": 0},
    {"market_hash_name": "AK-47 | Case Hardened (Field-Tested)",     "commodity": 0},
    {"market_hash_name": "AWP | Asiimov (Field-Tested)",             "commodity": 0},
    {"market_hash_name": "AWP | Redline (Field-Tested)",             "commodity": 0},
    {"market_hash_name": "AWP | Gungnir (Factory New)",              "commodity": 0},
    {"market_hash_name": "M4A4 | Asiimov (Field-Tested)",            "commodity": 0},
    {"market_hash_name": "M4A1-S | Hyper Beast (Field-Tested)",      "commodity": 0},
    {"market_hash_name": "Desert Eagle | Printstream (Factory New)", "commodity": 0},
    {"market_hash_name": "Desert Eagle | Blaze (Factory New)",       "commodity": 0},
    {"market_hash_name": "USP-S | Kill Confirmed (Field-Tested)",    "commodity": 0},
    {"market_hash_name": "Glock-18 | Fade (Factory New)",            "commodity": 0},
    {"market_hash_name": "Glock-18 | Water Elemental (Factory New)", "commodity": 0},
    {"market_hash_name": "P250 | See Ya Later (Factory New)",        "commodity": 0},
    {"market_hash_name": "Five-SeveN | Angry Mob (Factory New)",     "commodity": 0},

    # ── Knives ─────────────────────────────────────────────────────────────────
    {"market_hash_name": "★ Karambit | Doppler (Factory New)",       "commodity": 0},
    {"market_hash_name": "★ Karambit | Fade (Factory New)",          "commodity": 0},
    {"market_hash_name": "★ Butterfly Knife | Fade (Factory New)",   "commodity": 0},
    {"market_hash_name": "★ M9 Bayonet | Doppler (Factory New)",     "commodity": 0},
    {"market_hash_name": "★ Talon Knife | Doppler (Factory New)",    "commodity": 0},

    # ── Gloves ─────────────────────────────────────────────────────────────────
    {"market_hash_name": "★ Sport Gloves | Pandora's Box (Factory New)", "commodity": 0},
    {"market_hash_name": "★ Specialist Gloves | Marble Fade (Factory New)", "commodity": 0},
    {"market_hash_name": "★ Driver Gloves | Snow Leopard (Factory New)", "commodity": 0},

    # ── Stickers ───────────────────────────────────────────────────────────────
    {"market_hash_name": "Sticker | Crown (Foil)",                   "commodity": 1},
    {"market_hash_name": "Sticker | Titan (Holo) | Katowice 2014",   "commodity": 1},

]
