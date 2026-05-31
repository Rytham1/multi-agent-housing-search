"""Adapter layer between the raw listing data and the frontend.

The teammates' data pipeline (data/listings.json) stores RentCast-shaped
records: `id`, `formattedAddress`, `bedrooms`, `bathrooms`, `price`,
`latitude`/`longitude`, etc. The frontend (ListingCard / Home) expects a
different shape: `_id`, `name`, `address`, `location {lat,lng}`,
`priceMin`/`priceMax`, `bedroomsMin`/`bedroomsMax`, `tags`, etc.

This module is a small, pure translation + filtering layer. It does NOT modify
the agents' logic; it mirrors the filtering concept from
backend/agents/filter_agent.py (price/bedroom filtering over listings.json)
and generalizes it to the query parameters the frontend actually sends.
"""

import json
from pathlib import Path

# data/listings.json lives at <repo root>/data/listings.json. This file is at
# <repo root>/backend/adapter.py, so go up one level.
DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "listings.json"


def load_raw_listings():
    """Read the raw RentCast listings from disk. Returns a list (possibly empty)."""
    if not DATA_FILE.exists():
        return []
    with open(DATA_FILE, "r") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def adapt_listing(raw: dict) -> dict:
    """Translate one RentCast record into the frontend listing shape.

    Fields the source data doesn't carry (ratings, reviews, pet policy,
    photos) are returned as safe defaults so ListingCard renders without
    crashing. Price/bedroom/bathroom min == max because each record is a
    single unit, not a range.
    """
    price = raw.get("price")
    beds = raw.get("bedrooms")
    baths = raw.get("bathrooms")
    return {
        "_id": raw.get("id"),
        "name": raw.get("addressLine1") or raw.get("formattedAddress") or "Davis rental",
        "address": raw.get("formattedAddress") or raw.get("addressLine1") or "Davis, CA",
        "location": {"lat": raw.get("latitude"), "lng": raw.get("longitude")},
        "priceMin": price,
        "priceMax": price,
        "bedroomsMin": beds,
        "bedroomsMax": beds,
        "bathroomsMin": baths,
        "bathroomsMax": baths,
        # Source data has no reviews; ListingCard hides the rating row when 0.
        "rating": 0,
        "reviewCount": 0,
        # Every record in this dataset is a standard long-term rental.
        "tags": ["long term"],
        "petFriendly": False,
        "sourceType": "rentcast",
        "verificationStatus": "unverified",
        "propertyType": raw.get("propertyType"),
        "squareFootage": raw.get("squareFootage"),
        "photos": [],
    }


def _as_int(value):
    """Best-effort int parse of a query-string value; None on failure."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def filter_raw_listings(raw_listings, params: dict):
    """Apply the frontend's search/filter params to the raw listings.

    `params` are the query-string values Home.jsx sends:
      q, bedrooms, priceMin, priceMax, longTerm, sublease,
      rating, maxBusMinutes, petFriendly

    Filters the data can actually satisfy are applied (text, price, bedrooms,
    long-term vs sublease). Filters the dataset has no fields for (rating,
    petFriendly, maxBusMinutes) are intentionally ignored so a search returns
    real results instead of silently empty ones. See README for details.
    """
    q = (params.get("q") or "").strip().lower()
    bedrooms = _as_int(params.get("bedrooms"))
    price_min = _as_int(params.get("priceMin"))
    price_max = _as_int(params.get("priceMax"))
    want_sublease = params.get("sublease") == "true"

    out = []
    for raw in raw_listings:
        # This dataset has no subleases; a sublease-only filter matches nothing.
        if want_sublease:
            continue

        if q:
            haystack = " ".join(
                str(raw.get(k) or "")
                for k in ("formattedAddress", "addressLine1", "city", "propertyType")
            ).lower()
            if q not in haystack:
                continue

        price = raw.get("price")
        if price_min is not None and (price is None or price < price_min):
            continue
        if price_max is not None and (price is None or price > price_max):
            continue

        if bedrooms is not None:
            beds = raw.get("bedrooms")
            if beds is None or beds < bedrooms:
                continue

        out.append(raw)

    return out


def get_listings(params: dict):
    """Full pipeline: load -> filter -> adapt. Returns a list of frontend dicts."""
    raw = load_raw_listings()
    filtered = filter_raw_listings(raw, params)
    return [adapt_listing(r) for r in filtered]


def get_listing_by_id(listing_id: str):
    """Return a single adapted listing by id, or None if not found."""
    for raw in load_raw_listings():
        if str(raw.get("id")) == str(listing_id):
            return adapt_listing(raw)
    return None
