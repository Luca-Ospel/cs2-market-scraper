"""
search.py
=========
Quick helper to find the exact market_hash_name and commodity flag
for any item before adding it to tracked_items.py.

Usage:
    python search.py "AK-47 Redline"
    python search.py "Karambit Doppler"
    python search.py "Kilowatt Case"
    python search.py "Sport Gloves"

Just run it and copy the line it prints directly into tracked_items.py.

Other games: search_items() in steamdata/ takes an app_id parameter
(defaults to 730 / CS2). Pass a different one here if you want to search
another game's market instead — e.g. search_items(query, app_id=570) for
Dota 2.
"""

import sys
from steamdata import search_items

def main():
    if len(sys.argv) > 1:
        query = " ".join(sys.argv[1:])
    else:
        query = input("Search for item: ").strip()

    if not query:
        print("No query provided.")
        return

    print(f"\nSearching Steam Market for: '{query}'\n")

    try:
        results = search_items(query, count=15)
    except Exception as e:
        print(f"Search failed: {e}")
        return

    if not results:
        print("No results found. Try a different search term.")
        return

    # Print a readable table
    print(f"{'#':<3}  {'market_hash_name':<65}  {'com':<3}  {'price'}")
    print("─" * 90)
    for i, r in enumerate(results, 1):
        print(f"{i:<3}  {r['market_hash_name']:<65}  {r['commodity']:<3}  {r['sell_price_text']}")

    print("\n── Copy the entry you want into tracked_items.py ──────────────────────────────\n")

    for r in results:
        commodity = r["commodity"]
        name      = r["market_hash_name"]
        if commodity:
            print(f'    {{"market_hash_name": "{name}", "commodity": 1}},')
        else:
            print(f'    {{"market_hash_name": "{name}", "commodity": 0}},')

    print()
    print("Note: for cases, also add  \"case_pool\": \"active\"  or  \"case_pool\": \"legacy\"")


if __name__ == "__main__":
    main()
