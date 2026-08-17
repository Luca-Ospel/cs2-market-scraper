"""
steamdata.py
============
Fetches historical price and volume data from the Steam Community Market.

Supports both commodity items (cases, stickers, etc.) and non-commodity
items with multiple variants (weapon skins with wear ratings, StatTrak™
versions, Souvenir versions, etc.).

Basic usage
-----------
    from steamdata import SteamData

    # Commodity item (no variants) - just pass the listings URL
    df = SteamData("https://steamcommunity.com/market/listings/730/Kilowatt%20Case")

    # Non-commodity item (has wear/StatTrak/Souvenir variants) - also pass
    # the exact market_hash_name so the correct variant's history is extracted
    df = SteamData(
        "https://steamcommunity.com/market/listings/730/Glock-18%20%7C%20Shinobu%20%28Field-Tested%29",
        market_hash_name="Glock-18 | Shinobu (Field-Tested)"
    )

    # Or use the helper to build the URL automatically from the hash name
    from steamdata import build_listings_url
    url = build_listings_url(730, "Glock-18 | Shinobu (Field-Tested)")
    df = SteamData(url, market_hash_name="Glock-18 | Shinobu (Field-Tested)")

What is market_hash_name?
--------------------------
Steam internally identifies every distinct listing type by a string called
the market_hash_name. For commodity items it is simply the item's display
name (e.g. "Kilowatt Case"). For non-commodity items it includes the
variant descriptor in parentheses (e.g. "AK-47 | Redline (Field-Tested)",
"StatTrak™ AWP | Neo-Noir (Minimal Wear)"). You can find the exact string
for any item from Steam's market search API:

    import requests
    res = requests.get(
        "https://steamcommunity.com/market/search/render/",
        params={"appid": 730, "norender": 1, "count": 1,
                "query": "Glock-18 Shinobu Field-Tested"}
    )
    print(res.json()["results"][0]["asset_description"]["market_hash_name"])

Return value
------------
A pandas DataFrame with three columns:
    Datetime : datetime64[ns]  - UTC timestamp of the price observation.
                                  Older data is daily-granularity; the most
                                  recent ~30 days are hourly.
    Price    : float64         - Median sale price in the currency used by
                                  the requesting Steam account (typically USD
                                  or the account's local currency).
    Volume   : int64           - Number of sales recorded in this time bucket.

The DataFrame is sorted by Datetime ascending. An empty DataFrame (with the
same three columns) is returned when price history exists but contains no
observations (e.g. a Souvenir variant with zero recorded sales).

Raises
------
ValueError
    If price history data cannot be located or parsed in the page response.
    This usually means the URL is wrong, the market_hash_name doesn't match
    any variant embedded in the page, or Steam returned an error/rate-limit
    response. Inspect the status_code and content_length fields of the
    exception message to distinguish rate-limiting from a genuine bad URL.
requests.exceptions.RequestException
    On network-level failures (timeout, connection error, etc.).

Notes
-----
- Steam rate-limits unauthenticated requests to the market. If you are
  fetching many items in a loop, add a delay of at least 2-3 seconds
  between calls to avoid 429 / temporary IP blocks.
- The price history endpoint requires no authentication for most items, but
  Steam's page structure can change without notice. If this module stops
  working after a Steam market update, the parsing functions (_extract_*)
  are the most likely place to need updating.
- This module has no external dependencies beyond the Python standard
  library and pandas + requests.

Supported games
----------------
Every function here takes an app_id, not just Counter-Strike 2. Steam's
Community Market covers any game with tradable items — pass a different
app_id to point this whole module at another game's market instead:
    Counter-Strike 2: 730
    Dota 2:           570
    Team Fortress 2:  440

Dependencies
------------
    pip install requests pandas
"""

import json
import re

import pandas as pd
import requests


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def SteamData(url: str, market_hash_name: str = None, session=None) -> pd.DataFrame:
    """
    Fetch Steam Market price history for a single item.

    Parameters
    ----------
    url : str
        The full Steam Community Market listings URL for the item.
    market_hash_name : str, optional
        Required for non-commodity items (weapon skins with wear ratings,
        StatTrak™ or Souvenir versions). Leave as None for commodity items.
    session : requests.Session, optional
        An authenticated requests.Session to use instead of plain requests.get.
        Pass a session with Steam cookies to benefit from higher rate limits.
    """
    getter = session.get if session is not None else requests.get
    res = getter(url)
    content = res.text

    if market_hash_name is None:
        data = _extract_pricehistory_data(content)
    else:
        data = _extract_pricehistory_data_for_name(content, market_hash_name)

    if data is None:
        raise ValueError(
            f"Could not extract price history data from the Steam Market page. "
            f"HTTP status: {res.status_code}, page length: {len(content)} chars, "
            f"market_hash_name={market_hash_name!r}. "
            f"Possible causes: wrong URL, market_hash_name doesn't match any "
            f"variant on this page, Steam rate-limit response, or the page "
            f"structure has changed."
        )

    if "prices" not in data:
        raise ValueError(
            f"Parsed data block exists but contains no 'prices' key. "
            f"Keys found: {list(data.keys())}. The Steam page structure "
            f"may have changed."
        )

    if not data["prices"]:
        return pd.DataFrame(columns=["Datetime", "Price", "Volume"])

    df = pd.DataFrame(data["prices"])
    df = df.rename(columns={
        "time": "Datetime",
        "price_median": "Price",
        "purchases": "Volume"
    })
    df["Datetime"] = pd.to_datetime(df["Datetime"], unit="s")
    df = df[["Datetime", "Price", "Volume"]].sort_values("Datetime").reset_index(drop=True)
    return df


def build_listings_url(app_id: int, market_hash_name: str) -> str:
    """
    Construct the Steam Community Market listings URL for a given item.

    Parameters
    ----------
    app_id : int
        The Steam application ID, e.g. 730 for Counter-Strike 2.
    market_hash_name : str
        The exact market_hash_name of the item or variant, e.g.
        ``"AK-47 | Redline (Field-Tested)"``.

    Returns
    -------
    str
        The full listings URL, with spaces encoded as %20. Steam follows
        redirects automatically for non-commodity items, so this URL works
        for both commodity and non-commodity items.

    Example
    -------
        url = build_listings_url(730, "Glock-18 | Shinobu (Field-Tested)")
        df = SteamData(url, market_hash_name="Glock-18 | Shinobu (Field-Tested)")
    """
    encoded = market_hash_name.replace(" ", "%20")
    return f"https://steamcommunity.com/market/listings/{app_id}/{encoded}"


def search_items(query: str, app_id: int = 730, count: int = 10) -> list[dict]:
    """
    Search the Steam Market and return a list of matching items with their
    market_hash_name, current price, and listing count.

    Useful for finding the exact market_hash_name of an item before calling
    SteamData, especially for items with multiple wear/variant options.

    Parameters
    ----------
    query : str
        Search string, e.g. ``"AK-47 Redline"`` or ``"Kilowatt Case"``.
    app_id : int
        Steam application ID (default 730 for CS2).
    count : int
        Maximum number of results to return (default 10, max 100).

    Returns
    -------
    list of dict, each with keys:
        name              : str   - Display name
        market_hash_name  : str   - Exact identifier to pass to SteamData
        sell_listings     : int   - Current number of listings for sale
        sell_price_text   : str   - Lowest current sell price (formatted)
        commodity         : int   - 1 if commodity item, 0 if not
    """
    res = requests.get(
        "https://steamcommunity.com/market/search/render/",
        params={
            "appid": app_id,
            "norender": 1,
            "count": min(count, 100),
            "query": query,
        }
    )
    res.raise_for_status()
    data = res.json()

    results = []
    for item in data.get("results", []):
        results.append({
            "name": item["name"],
            "market_hash_name": item["hash_name"],
            "sell_listings": item["sell_listings"],
            "sell_price_text": item["sell_price_text"],
            "commodity": item["asset_description"]["commodity"],
        })
    return results


# ---------------------------------------------------------------------------
# Internal parsing helpers
# ---------------------------------------------------------------------------

def _unescape_and_load(raw_json_str: str) -> dict:
    """
    Undo the multi-level backslash escaping that Steam's React server-side
    rendering applies to embedded JSON, then parse and return as a dict.

    Steam's market pages embed JSON inside a JavaScript string literal,
    which can be escaped to different depths depending on the page type
    (commodity vs. non-commodity bucket-group pages use different nesting
    levels). We iteratively apply unicode_escape decoding until the string
    parses successfully as JSON, up to a maximum of 5 passes.
    """
    current = raw_json_str
    for _ in range(5):
        try:
            return json.loads(current)
        except json.JSONDecodeError:
            try:
                current = current.encode().decode("unicode_escape")
            except UnicodeDecodeError:
                break
    raise json.JSONDecodeError(
        "Could not parse price history JSON after multiple unescape passes. "
        "The Steam page structure may have changed.",
        current,
        0
    )


def _extract_pricehistory_data(content: str) -> dict | None:
    """
    Extract the price history data block from a commodity item's page.

    Commodity pages embed exactly one price history block. We locate it by
    finding the 'pricehistory' query key marker, then walk backward to the
    preceding 'ecurrency' data object (which contains the actual prices
    array), and extract it up to the 'dataUpdateCount' metadata marker that
    terminates the data block.

    Returns None if the expected structure is not found.
    """
    idx = content.find("pricehistory")
    if idx == -1:
        return None

    ecurrency_idx = content.rfind("ecurrency", 0, idx)
    if ecurrency_idx == -1:
        ecurrency_idx = content.find("ecurrency", idx)
        if ecurrency_idx == -1:
            return None

    brace_idx = content.rfind("{", 0, ecurrency_idx)
    if brace_idx == -1:
        return None

    search_region_end = content.find('"dataUpdateCount', brace_idx)
    if search_region_end == -1:
        return None

    data_region = content[brace_idx:search_region_end]
    last_brace = data_region.rfind("}")
    if last_brace == -1:
        return None

    try:
        return _unescape_and_load(data_region[: last_brace + 1])
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _find_exact_querykey_position(content: str, market_hash_name: str) -> int | None:
    """
    Locate the character position of the pricehistory queryKey entry that
    corresponds to exactly `market_hash_name`, on a bucket-group page that
    embeds multiple variants (e.g. all wear tiers, StatTrak, Souvenir).

    The search is careful to avoid false positives: "Glock-18 | Shinobu
    (Field-Tested)" must not match "StatTrak™ Glock-18 | Shinobu
    (Field-Tested)" or "Souvenir Glock-18 | Shinobu (Field-Tested)".
    We enforce this by requiring 'pricehistory' to appear in the 80
    characters preceding the match, AND the character immediately before
    the match to be a quote or backslash (i.e. the name is at the start of
    a JSON string value, not a substring of a longer prefixed name).
    """
    idx = 0
    while True:
        name_idx = content.find(market_hash_name, idx)
        if name_idx == -1:
            return None

        preceding = content[max(0, name_idx - 80): name_idx]
        char_before = content[name_idx - 1] if name_idx > 0 else ""

        if "pricehistory" in preceding and char_before in ('"', "\\"):
            return name_idx

        idx = name_idx + 1


def _extract_pricehistory_data_for_name(
    content: str, market_hash_name: str
) -> dict | None:
    """
    Extract the price history data block for a specific variant from a
    non-commodity bucket-group page.

    Non-commodity items (weapon skins with wear tiers, StatTrak™ and
    Souvenir versions) redirect their per-variant URLs to a single shared
    page that embeds ALL variants' price histories simultaneously. This
    function locates the pricehistory queryKey for the requested
    market_hash_name, then walks backward to extract that variant's
    preceding data block (price history sits immediately before its own
    queryKey in Steam's serialized React-Query cache).

    Returns None if the market_hash_name is not found on this page or if
    parsing fails.
    """
    query_key_pos = _find_exact_querykey_position(content, market_hash_name)
    if query_key_pos is None:
        return None

    ecurrency_idx = content.rfind("ecurrency", 0, query_key_pos)
    if ecurrency_idx == -1:
        return None

    brace_idx = content.rfind("{", 0, ecurrency_idx)
    if brace_idx == -1:
        return None

    raw_segment = content[brace_idx:query_key_pos]
    cutoff = raw_segment.rfind('"dataUpdateCount')
    if cutoff == -1:
        return None

    data_region = raw_segment[:cutoff]
    last_brace = data_region.rfind("}")
    if last_brace == -1:
        return None

    try:
        return _unescape_and_load(data_region[: last_brace + 1])
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
