"""
discover.py
===========
Discovers items from a Steam Community Market and updates tracked_items.py.

Usage:
    python discover.py                    # default: 10 minimum sell listings
    python discover.py --min-listings 50  # more selective, finishes faster

How it works:
    Steam's search/render endpoint hard-caps at 10 items per page regardless
    of the count parameter. We paginate through the whole market (APP_ID
    below) using two sort passes (popularity and price-descending) and
    deduplicate.

    Pass 1 — popularity: stops early once items consistently fall below
              the min-listings threshold. Gets ~5,000-10,000 items.
    Pass 2 — price high→low: up to 10,000 items. Captures expensive
              low-volume items (knives, rare gloves — for CS2 specifically)
              that don't rank highly by popularity.

    Total time: roughly 15-30 minutes depending on threshold.
    Discovery is a one-time operation — run once, then run.py handles
    keeping prices up to date.

Other games: the fetching/pagination logic below is fully generic — change
APP_ID to discover another game's market instead. ACTIVE_CASES/LEGACY_CASES
are CS2-specific (Valve's case-drop-pool system doesn't exist in other
games) and simply won't match anything for a different APP_ID — harmless,
just means case_pool stays unset for everything.
"""

import sys
import time
import requests

# Steam application ID this script discovers items for.
# 730 = Counter-Strike 2, 570 = Dota 2, 440 = Team Fortress 2, etc.
APP_ID = 730

# ── Case pool assignments (CS2-specific) ─────────────────────────────────────

ACTIVE_CASES = {
    "Sealed Dead Hand Terminal", "Kilowatt Case", "Revolution Case",
    "Dreams & Nightmares Case",  "Sealed Genesis Terminal",
}

LEGACY_CASES = {
    "Recoil Case", "Snakebite Case", "Fracture Case", "Prisma 2 Case",
    "CS20 Case", "Prisma Case", "Danger Zone Case", "Horizon Case",
    "Clutch Case", "Spectrum 2 Case", "Operation Hydra Case", "Spectrum Case",
    "Glove Case", "Gamma 2 Case", "Gamma Case", "Chroma 3 Case",
    "Operation Wildfire Case", "Revolver Case", "Shadow Case", "Falchion Case",
    "Chroma 2 Case", "Chroma Case", "Operation Vanguard Weapon Case",
    "Operation Breakout Weapon Case", "Huntsman Weapon Case",
    "Operation Phoenix Weapon Case", "CS:GO Weapon Case 3",
    "Winter Offensive Weapon Case", "CS:GO Weapon Case 2",
    "Operation Bravo Case", "CS:GO Weapon Case",
    "Operation Riptide Case", "Operation Broken Fang Case", "Shattered Web Case",
    "eSports 2013 Case", "eSports 2013 Winter Case", "eSports 2014 Summer Case",
}

_BASE_URL   = "https://steamcommunity.com/market/search/render/"
_PAGE_SIZE  = 10    # Steam's hard cap — count param is ignored
_DELAY      = 1.0   # search endpoint rate-limits at 0.5s — 1s is safer
_STEAM_CAP  = 9900  # Steam won't paginate past offset 9900


# ── Session ────────────────────────────────────────────────────────────────────

def _make_session() -> requests.Session:
    """Plain session — no auth cookies needed for the search endpoint."""
    s = requests.Session()
    s.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    })
    return s


# ── Fetching ───────────────────────────────────────────────────────────────────

def _fetch_pass(
    session:       requests.Session,
    label:         str,
    min_listings:  int,
    sort_col:      str | None = None,
    sort_dir:      str | None = None,
    early_stop:    bool       = False,
) -> list[dict]:
    """
    One paginated pass over the market for APP_ID.

    early_stop=True  — stop once 3 consecutive pages are all below
                        min_listings (useful for popularity sort where
                        items are roughly ordered by trade volume).
    early_stop=False — run to the 10,000-item Steam cap (for price sorts
                        where ordering doesn't correlate with listings).
    """
    collected      = []
    start          = 0
    low_streak     = 0
    total_items    = None

    while True:
        params = {
            "appid":    APP_ID,
            "norender": 1,
            "start":    start,
            "query":    "",
        }
        if sort_col:
            params["sort_column"] = sort_col
            params["sort_dir"]    = sort_dir

        try:
            resp = session.get(_BASE_URL, params=params, timeout=15)
            data = resp.json()
        except Exception as e:
            print(f"\n  [{label}] Error at offset {start}: {e} — stopping")
            break

        # Steam returns null (not a dict) when rate-limiting the search endpoint
        if data is None:
            print(f"\n  [{label}] Rate limited (null response) — pausing 60s then retrying...")
            time.sleep(60)
            continue   # retry the same page

        if not data.get("success"):
            print(f"  [{label}] success=false at offset {start} — stopping")
            break

        results = data.get("results") or []
        if not results:
            break

        if total_items is None:
            total_items = data.get("total_count", "?")
            print(f"  [{label}] {total_items} items on Steam Market (appid={APP_ID}) — starting...")

        page_kept = 0
        for r in results:
            if r.get("sell_listings", 0) >= min_listings:
                collected.append({
                    "market_hash_name": r["hash_name"],
                    "commodity":        r["asset_description"]["commodity"],
                    "sell_listings":    r["sell_listings"],
                })
                page_kept += 1

        pct  = (start + _PAGE_SIZE) / int(total_items) * 100 if str(total_items).isdigit() else 0
        page = start // _PAGE_SIZE + 1
        print(
            f"  [{label}]  p{page:>4}  {start + _PAGE_SIZE:>5}/{total_items}"
            f"  ({pct:4.1f}%)  kept {page_kept}/{len(results)}"
            f"  →  {len(collected)} collected",
            end="\r",
        )

        # Early-stop logic for popularity pass
        if early_stop:
            if page_kept == 0:
                low_streak += 1
                if low_streak >= 3:
                    print(f"\n  [{label}] 3 consecutive empty pages — stopping early at offset {start}")
                    break
            else:
                low_streak = 0

        if len(results) < _PAGE_SIZE:
            print(f"\n  [{label}] End of results at offset {start}")
            break

        start += _PAGE_SIZE
        if start > _STEAM_CAP:
            print(f"\n  [{label}] Hit Steam's 10,000-item cap")
            break

        time.sleep(_DELAY)

    print(f"\n  [{label}] Done — {len(collected)} items collected")
    return collected


# ── Output ─────────────────────────────────────────────────────────────────────

def _case_pool(name: str) -> str | None:
    if name in ACTIVE_CASES:  return "active"
    if name in LEGACY_CASES:  return "legacy"
    return None


def _write_tracked_items(all_items: list[dict]):
    active     = [i for i in all_items if i.get("case_pool") == "active"]
    legacy     = [i for i in all_items if i.get("case_pool") == "legacy"]
    active_s   = {i["market_hash_name"] for i in active}
    legacy_s   = {i["market_hash_name"] for i in legacy}
    other_c    = [
        i for i in all_items
        if i["market_hash_name"] not in active_s
        and i["market_hash_name"] not in legacy_s
        and i["commodity"] == 1
        and ("Case" in i["market_hash_name"] or "Terminal" in i["market_hash_name"])
        and "★" not in i["market_hash_name"]
    ]
    other_c_s  = {i["market_hash_name"] for i in other_c}
    rest       = [
        i for i in all_items
        if i["market_hash_name"] not in active_s
        and i["market_hash_name"] not in legacy_s
        and i["market_hash_name"] not in other_c_s
    ]

    def section(title, items_list):
        if not items_list:
            return []
        bar = "═" * 70
        out = ["", f"    # {bar}", f"    # {title}", f"    # {bar}", ""]
        for item in items_list:
            name = item["market_hash_name"].replace("'", "\\'")
            c    = item["commodity"]
            pool = item.get("case_pool")
            if pool:
                out.append(f"    {{'market_hash_name': '{name}', 'commodity': {c}, 'case_pool': '{pool}'}},")
            else:
                out.append(f"    {{'market_hash_name': '{name}', 'commodity': {c}}},")
        return out

    lines  = [
        '"""',
        "tracked_items.py — auto-generated by discover.py",
        f"Total items: {len(all_items)}",
        '"""',
        "",
        "ITEMS = [",
    ]
    lines += section("ACTIVE DROP POOL",  active)
    lines += section("LEGACY CASES",      legacy)
    lines += section("OTHER CONTAINERS",  other_c)
    lines += section("ALL OTHER ITEMS",   rest)
    lines += ["", "]", ""]

    with open("tracked_items.py", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    min_listings = 10
    for arg in sys.argv[1:]:
        if "--min-listings" in arg:
            try:
                min_listings = int(arg.replace("--min-listings", "").replace("=","").strip())
            except ValueError:
                pass

    print("=" * 60)
    print("  Steam Market Item Discovery")
    print(f"  App ID             : {APP_ID}")
    print(f"  Min sell listings  : {min_listings}")
    print(f"  Delay per page     : {_DELAY}s  (Steam caps at 10 items/page)")
    print(f"  Estimated time     : 15-30 minutes")
    print("=" * 60)

    try:
        from tracked_items import ITEMS as EXISTING
        existing_map = {i["market_hash_name"]: i for i in EXISTING}
        print(f"\nCurrently tracking {len(existing_map)} items")
    except Exception:
        existing_map = {}
        print("\nNo existing tracked_items.py — starting fresh")

    session = _make_session()
    discovered: dict[str, dict] = {}

    # Pass 1: popularity (default sort) with early stopping
    print("\n── Pass 1: popularity (early stop when items dry up) ──")
    for item in _fetch_pass(session, "popularity", min_listings, early_stop=True):
        discovered.setdefault(item["market_hash_name"], item)

    # Pass 2: price high→low — captures expensive rare items that don't
    # rank highly by popularity (e.g. CS2 knives; adjust expectations for
    # other games' equivalents)
    print("\n── Pass 2: price high→low (captures rare expensive items) ──")
    for item in _fetch_pass(session, "price-desc", min_listings,
                            sort_col="price", sort_dir="desc", early_stop=False):
        discovered.setdefault(item["market_hash_name"], item)

    print(f"\n{'=' * 60}")
    print(f"  Total unique items discovered: {len(discovered)}")

    merged: dict[str, dict] = dict(existing_map)
    added = 0
    for name, item in discovered.items():
        if name not in merged:
            pool = _case_pool(name)
            merged[name] = {**item, "case_pool": pool} if pool else item
            added += 1

    print(f"  Previously tracking : {len(existing_map)}")
    print(f"  Newly added         : {added}")
    print(f"  Total after merge   : {len(merged)}")
    print("=" * 60)

    _write_tracked_items(list(merged.values()))
    print(f"\nDone — tracked_items.py updated with {len(merged)} items.")
    print("Run  python run.py  to start tracking them all.")


if __name__ == "__main__":
    main()
