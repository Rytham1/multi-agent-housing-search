"""Adapter layer between the raw listing data and the frontend.

Listing load/filter logic lives in listings.py. This module keeps:
  - HTTP-facing helpers (re-exported from listings)
  - intake_step: temporary deterministic chat until orchestrator uses supervisor agent
"""

import re

from listings import get_listing_by_id, get_listings, search_listings

# Re-export for main.py and other callers that import adapter.*
__all__ = [
    "get_listing_by_id",
    "get_listings",
    "intake_step",
    "search_listings",
]

# ---------------------------------------------------------------------------
# Guided chat intake (temporary stand-in for supervisor_agent + Ollama)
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
    """Pull any budget/bedrooms/distance values out of a single user message."""
    text = (message or "").lower().replace(",", "")
    out = {k: collected.get(k) for k in INTAKE_FIELDS}
    used = []

    if out["bedrooms"] is None:
        if re.search(r"\bstudio\b", text):
            out["bedrooms"] = 0
        else:
            m = re.search(r"(\d+)\s*(?:bedrooms|bedroom|beds|bed|bdrm|bdr|bd|br)\b", text)
            if m:
                out["bedrooms"] = int(m.group(1))
                used.append(float(m.group(1)))

    if out["distance"] is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:miles|mile|mi)\b", text)
        if m:
            out["distance"] = float(m.group(1))
            used.append(float(m.group(1)))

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
    """One turn of the guided chat for POST /api/chat/search-intake."""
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
    listings_result = []

    if complete:
        listings_result = search_listings(after["budget"], after["bedrooms"], after["distance"])
        summary = (
            f"under ${after['budget']:,} with "
            f"{'a studio' if after['bedrooms'] == 0 else str(after['bedrooms']) + ' bedroom' + ('s' if after['bedrooms'] != 1 else '')} "
            f"within {_fmt_distance(after['distance'])} miles of campus"
        )
        if listings_result:
            assistant = f"Perfect — I found {len(listings_result)} listing{'s' if len(listings_result) != 1 else ''} {summary}."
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
            lead = "Sorry, I didn't quite catch that. "
        assistant = lead + _QUESTIONS[next_field]

    return {
        "assistant": assistant,
        "collected": after,
        "complete": complete,
        "listings": listings_result,
    }
