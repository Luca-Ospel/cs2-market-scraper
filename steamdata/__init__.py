"""
steamdata
=========
Fetch historical price and volume data from the Steam Community Market.

Quick start
-----------
    from steamdata import SteamData, build_listings_url, search_items

    # Commodity item (cases, stickers, music kits, etc.)
    df = SteamData("https://steamcommunity.com/market/listings/730/Kilowatt%20Case")

    # Non-commodity item (weapon skins with wear ratings, StatTrak™, Souvenir)
    url = build_listings_url(730, "Glock-18 | Shinobu (Field-Tested)")
    df = SteamData(url, market_hash_name="Glock-18 | Shinobu (Field-Tested)")

    # Don't know the exact market_hash_name? Search for it first
    results = search_items("Glock-18 Shinobu Field-Tested")
    print(results[0]["market_hash_name"])  # -> "Glock-18 | Shinobu (Field-Tested)"
"""

from .steamdata import SteamData, build_listings_url, search_items

__all__ = ["SteamData", "build_listings_url", "search_items"]
__version__ = "0.1.0"
__author__ = "steamdata contributors"
