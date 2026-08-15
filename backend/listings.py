"""Loads the static RentCast-sourced dataset and adapts/filters it for the frontend."""

import json
import math
from pathlib import Path

# data/listings.json lives at <repo root>/data/listings.json
DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "listings.json"

# Rough center of UC Davis campus (Memorial Union).
CAMPUS_LAT = 38.5382
CAMPUS_LNG = -121.7617


def _haversine_miles(lat1, lng1, lat2, lng2):
    """Great-circle distance in miles, or None if any coordinate is missing."""
    if None in (lat1, lng1, lat2, lng2):
        return None
    r = 3958.8  # Earth radius in miles
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return round(r * 2 * math.asin(math.sqrt(a)), 1)


def load_raw_listings():
    """Read the raw RentCast listings from disk. Returns a list (possibly empty)."""
    if not DATA_FILE.exists():
        return []
    with open(DATA_FILE, "r") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def adapt_listing(raw: dict) -> dict:
    """Translate one RentCast record into the frontend listing shape."""
    price = raw.get("price")
    beds = raw.get("bedrooms")
    baths = raw.get("bathrooms")
    distance = _haversine_miles(
        raw.get("latitude"), raw.get("longitude"), CAMPUS_LAT, CAMPUS_LNG
    )
    return {
        "_id": raw.get("id"),
        "name": raw.get("addressLine1") or raw.get("formattedAddress") or "Davis rental",
        "address": raw.get("formattedAddress") or raw.get("addressLine1") or "Davis, CA",
        "location": {"lat": raw.get("latitude"), "lng": raw.get("longitude")},
        "distanceMiles": distance,
        "priceMin": price,
        "priceMax": price,
        "bedroomsMin": beds,
        "bedroomsMax": beds,
        "bathroomsMin": baths,
        "bathroomsMax": baths,
        "rating": 0,
        "reviewCount": 0,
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
    """Apply the frontend's search/filter params to the raw listings."""
    q = (params.get("q") or "").strip().lower()
    bedrooms = _as_int(params.get("bedrooms"))
    price_min = _as_int(params.get("priceMin"))
    price_max = _as_int(params.get("priceMax"))
    want_sublease = params.get("sublease") == "true"

    out = []
    for raw in raw_listings:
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


def search_listings(budget, bedrooms, distance):
    """Filter listings by intake values and return adapted dicts for the UI.

    - budget   -> price ceiling
    - bedrooms -> minimum bedroom count
    - distance -> max miles from campus (unknown coords are kept, not dropped)
    """
    out = []
    for raw in load_raw_listings():
        price = raw.get("price")
        if budget is not None and (price is None or price > budget):
            continue
        beds = raw.get("bedrooms")
        if bedrooms is not None and (beds is None or beds < bedrooms):
            continue
        if distance is not None:
            miles = _haversine_miles(
                raw.get("latitude"), raw.get("longitude"), CAMPUS_LAT, CAMPUS_LNG
            )
            if miles is not None and miles > distance:
                continue
        out.append(adapt_listing(raw))
    out.sort(key=lambda l: (l.get("distanceMiles") is None, l.get("distanceMiles") or 0))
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
