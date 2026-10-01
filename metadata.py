"""
metadata.py
===========
Static item metadata that Steam's Market API does not provide: collection
and float range (min/max wear value) per skin.

Source: the community-maintained CSGO-API dataset (ByMykel/CSGO-API), which
is generated from the game files themselves. Float caps/floors live there
(wear_remap_min / wear_remap_max in items_game.txt), not on Steam Market pages.

One ~5 MB JSON file is downloaded and cached on disk, so this adds zero
requests to Steam and does not touch the scrape rate limit.

    from metadata import enrich
    enrich(parsed_row)   # fills collection / min_float / max_float in place
"""

import json
import logging
import time
from pathlib import Path

import requests

log = logging.getLogger(__name__)

SKINS_URL = (
    "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/"
    "public/api/en/skins.json"
)
CACHE_PATH = Path(".cache/skins.json")
CACHE_MAX_AGE_SECONDS = 7 * 24 * 3600

# Fixed wear-bucket boundaries (same for every skin).
EXTERIOR_BOUNDS = {
    "Factory New":    (0.00, 0.07),
    "Minimal Wear":   (0.07, 0.15),
    "Field-Tested":   (0.15, 0.38),
    "Well-Worn":      (0.38, 0.45),
    "Battle-Scarred": (0.45, 1.00),
}

_index = None


def _load_raw() -> list[dict]:
    fresh = (
        CACHE_PATH.exists()
        and time.time() - CACHE_PATH.stat().st_mtime < CACHE_MAX_AGE_SECONDS
    )
    if fresh:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    try:
        res = requests.get(SKINS_URL, timeout=60)
        res.raise_for_status()
        CACHE_PATH.parent.mkdir(exist_ok=True)
        CACHE_PATH.write_text(res.text, encoding="utf-8")
        return res.json()
    except Exception as e:
        if CACHE_PATH.exists():          # stale cache beats nothing
            log.warning("Metadata download failed (%s) — using stale cache", e)
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        log.warning("Metadata unavailable (%s) — items will have no float/collection", e)
        return []


def _build_index() -> dict:
    """(weapon, skin_name) -> {min_float, max_float, collection}.

    Several entries can share a key (e.g. Doppler phases). Floats are merged
    to the widest range; the first non-empty collection wins.
    """
    index = {}
    for s in _load_raw():
        pattern = s.get("pattern") or {}
        weapon = (s.get("weapon") or {}).get("name")
        if not weapon or not pattern.get("name"):
            continue
        key = (weapon, pattern["name"])
        cols = s.get("collections") or []
        entry = {
            "min_float":  s.get("min_float"),
            "max_float":  s.get("max_float"),
            "collection": cols[0]["name"] if cols else None,
        }
        if key not in index:
            index[key] = entry
            continue
        cur = index[key]
        for f, fn in (("min_float", min), ("max_float", max)):
            vals = [v for v in (cur[f], entry[f]) if v is not None]
            cur[f] = fn(vals) if vals else None
        cur["collection"] = cur["collection"] or entry["collection"]
    return index


def lookup(weapon: str, skin_name: str) -> dict | None:
    global _index
    if _index is None:
        _index = _build_index()
    return _index.get((weapon, skin_name))


def enrich(parsed: dict) -> dict:
    """Fill collection/min_float/max_float on a parse_market_hash_name() row."""
    parsed.setdefault("min_float", None)
    parsed.setdefault("max_float", None)
    if parsed.get("weapon") and parsed.get("skin_name"):
        meta = lookup(parsed["weapon"], parsed["skin_name"])
        if meta:
            parsed["min_float"] = meta["min_float"]
            parsed["max_float"] = meta["max_float"]
            parsed["collection"] = parsed.get("collection") or meta["collection"]
    return parsed


def effective_range(min_float, max_float, exterior):
    """Float range an item of this exterior can actually have, e.g. a skin
    capped at 0.08 in Minimal Wear spans 0.07-0.08. None if no overlap."""
    if min_float is None or max_float is None or exterior not in EXTERIOR_BOUNDS:
        return None
    lo, hi = EXTERIOR_BOUNDS[exterior]
    lo, hi = max(lo, float(min_float)), min(hi, float(max_float))
    return (lo, hi) if lo < hi else None
