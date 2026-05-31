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
import math
import re
from pathlib import Path

# data/listings.json lives at <repo root>/data/listings.json. This file is at
# <repo root>/backend/adapter.py, so go up one level.
DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "listings.json"

# Rough center of UC Davis campus (Memorial Union). The dataset carries
# latitude/longitude per listing, so we can compute a real "distance from
# campus" instead of faking it.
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
    """Translate one RentCast record into the frontend listing shape.

    Fields the source data doesn't carry (ratings, reviews, pet policy,
    photos) are returned as safe defaults so ListingCard renders without
    crashing. Price/bedroom/bathroom min == max because each record is a
    single unit, not a range.
    """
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
        # Real miles-from-campus when coordinates exist; None otherwise (the
        # frontend simply doesn't render the chip in that case).
        "distanceMiles": distance,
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


# ---------------------------------------------------------------------------
# Guided chat intake
#
# A deterministic stand-in for the teammates' conversational supervisor agent
# (backend/agents/supervisor_agent.py), which needs a local Ollama LLM. This
# collects the same three fields — budget, bedrooms, distance from campus —
# using plain regex parsing so the demo works with no model running.
# ---------------------------------------------------------------------------

INTAKE_FIELDS = ("budget", "bedrooms", "distance")

_QUESTIONS = {
    "budget": "What's your max monthly budget? (e.g. “under $2,000”)",
    "bedrooms": "How many bedrooms do you need?",
    "distance": "How far from campus are you willing to live? (in miles)",
}


def _numbers(text):
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]


def parse_intake_message(message: str, collected: dict) -> dict:
    """Pull any budget/bedrooms/distance values out of a single user message.

    Returns a new `collected` dict (budget/bedrooms/distance, any may be None).
    Explicit, unit-tagged values win; leftover bare numbers fill the next
    still-missing field by magnitude (big -> budget, small -> bedrooms/distance).
    """
    text = (message or "").lower().replace(",", "")
    out = {k: collected.get(k) for k in INTAKE_FIELDS}
    used = []  # numbers we've already consumed this turn

    # Bedrooms — "studio" counts as 0; otherwise a number tied to a bed word.
    if out["bedrooms"] is None:
        if re.search(r"\bstudio\b", text):
            out["bedrooms"] = 0
        else:
            m = re.search(r"(\d+)\s*(?:bedrooms|bedroom|beds|bed|bdrm|bdr|bd|br)\b", text)
            if m:
                out["bedrooms"] = int(m.group(1))
                used.append(float(m.group(1)))

    # Distance — a number followed by a mile unit.
    if out["distance"] is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:miles|mile|mi)\b", text)
        if m:
            out["distance"] = float(m.group(1))
            used.append(float(m.group(1)))

    # Budget — a $ amount, a k-suffixed thousand, or a number near a money word.
    if out["budget"] is None:
        m = re.search(r"\$\s*(\d+(?:\.\d+)?)\s*(k)?", text)
        if not m:
            m = re.search(
                r"(?:under|below|max|maximum|budget|less than|up to|around|about|rent|/mo|month)\D{0,8}(\d+(?:\.\d+)?)\s*(k)?",
                text,
            )
        if m:
            val = float(m.group(1))
            if m.group(2) == "k" or val < 100:
                val *= 1000
            out["budget"] = int(val)
            used.append(float(m.group(1)))

    # Fallback: assign leftover bare numbers to whatever is still missing,
    # using magnitude so a lone "2" becomes bedrooms, "2000" becomes budget.
    for n in _numbers(text):
        if n in used:
            used.remove(n)
            continue
        if out["budget"] is None and n >= 100:
            out["budget"] = int(n)
        elif out["bedrooms"] is None and n == int(n) and 0 <= n <= 12:
            out["bedrooms"] = int(n)
        elif out["distance"] is None and 0 < n <= 60:
            out["distance"] = float(n)

    return out


def _fmt_distance(d):
    d = float(d)
    return str(int(d)) if d == int(d) else str(d)


def intake_step(message: str, collected: dict) -> dict:
    """One turn of the guided chat.

    Returns:
        {
          "assistant": str,           # what hone says back
          "collected": {...},         # budget/bedrooms/distance so far
          "complete": bool,           # all three present?
          "listings": [...],          # only when complete, else []
        }
    """
    collected = collected or {}
    before = {k: collected.get(k) for k in INTAKE_FIELDS}
    after = parse_intake_message(message, before)
    newly = [k for k in INTAKE_FIELDS if before.get(k) is None and after.get(k) is not None]

    acks = []
    if "budget" in newly:
        acks.append(f"budget under ${after['budget']:,}")
    if "bedrooms" in newly:
        beds = after["bedrooms"]
        acks.append("a studio" if beds == 0 else f"{beds} bedroom{'s' if beds != 1 else ''}")
    if "distance" in newly:
        acks.append(f"within {_fmt_distance(after['distance'])} miles of campus")

    complete = all(after.get(k) is not None for k in INTAKE_FIELDS)
    listings = []

    if complete:
        listings = search_listings(after["budget"], after["bedrooms"], after["distance"])
        summary = (
            f"under ${after['budget']:,} with "
            f"{'a studio' if after['bedrooms'] == 0 else str(after['bedrooms']) + ' bedroom' + ('s' if after['bedrooms'] != 1 else '')} "
            f"within {_fmt_distance(after['distance'])} miles of campus"
        )
        if listings:
            assistant = f"Perfect — I found {len(listings)} listing{'s' if len(listings) != 1 else ''} {summary}."
        else:
            assistant = (
                f"I couldn't find any listings {summary}. "
                "Try a higher budget, fewer bedrooms, or a wider distance to see more."
            )
    else:
        next_field = next(k for k in INTAKE_FIELDS if after.get(k) is None)
        if acks:
            lead = "Got it — " + ", ".join(acks) + ". "
        elif newly:
            lead = ""
        else:
            # Nothing usable parsed from this turn — nudge gently.
            lead = "Sorry, I didn't quite catch that. "
        assistant = lead + _QUESTIONS[next_field]

    return {
        "assistant": assistant,
        "collected": after,
        "complete": complete,
        "listings": listings,
    }


def search_listings(budget, bedrooms, distance):
    """Filter listings by the three intake values and return adapted dicts.

    - budget   -> price ceiling (priceMax)
    - bedrooms -> minimum bedroom count
    - distance -> max miles from campus (listings with unknown coords are kept
                  rather than dropped, so a missing lat/lng never hides a result)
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
