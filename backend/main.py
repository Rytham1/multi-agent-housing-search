"""Minimal backend API that connects the frontend to the housing data.

Run it with:

    cd backend
    uvicorn main:app --reload --port 5050

The frontend's Vite dev proxy (frontend/vite.config.js) forwards every
request beginning with `/api` to http://localhost:5050, so all routes here are
mounted under `/api`.

Responsibilities (kept deliberately small):
  * GET /api/health           — liveness check
  * GET /api/listings         — search/filter listings (the main flow)
  * GET /api/listings/{id}    — a single listing (listing detail page)

The actual data translation lives in adapter.py. The AI agents in
backend/agents/ (supervisor/search/filter) are the teammates' work and are
left untouched; the filter flow here mirrors filter_agent's concept over the
same data/listings.json. The conversational supervisor/search agents need a
local LLM (Ollama) / Tavily key and are documented as an optional layer in the
README rather than wired into this synchronous endpoint.
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import adapter

app = FastAPI(title="Davis Housing Search API", version="0.1.0")

# Allow the Vite dev server to call the API directly (in addition to going
# through the proxy). Harmless in dev; tighten the origin list for production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# Any unhandled error becomes a JSON body the frontend can read (its client
# parses `{ "error": "..." }`), instead of an HTML stack trace or a crash.
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"error": str(exc) or "Internal server error"})


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/listings")
def list_listings(request: Request):
    """Return listings filtered by the frontend's query params.

    Response shape matches what Home.jsx / ClaimListing / SubleaseForm expect:
        { "listings": [ ...frontend-shaped listings... ], "total": N }
    """
    params = dict(request.query_params)
    listings = adapter.get_listings(params)
    return {"listings": listings, "total": len(listings)}


@app.post("/api/chat/search-intake")
async def search_intake(request: Request):
    """Guided housing-assistant turn.

    A deterministic stand-in for the conversational supervisor agent. The
    frontend posts the latest user message plus the fields collected so far;
    we parse out budget/bedrooms/distance, ask for whatever is still missing,
    and only return matching listings once all three are known.

    Request:  { "message": "2 bd under 2000", "collected": {budget, bedrooms, distance} }
    Response: { "assistant": str, "collected": {...}, "complete": bool, "listings": [...] }
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    message = body.get("message", "") if isinstance(body, dict) else ""
    collected = body.get("collected") if isinstance(body, dict) else None
    if not isinstance(collected, dict):
        collected = {}
    return adapter.intake_step(message, collected)


@app.get("/api/listings/{listing_id}")
def get_listing(listing_id: str):
    """Return a single listing. Shape matches ListingDetail.jsx (`data.listing`)."""
    listing = adapter.get_listing_by_id(listing_id)
    if listing is None:
        return JSONResponse(status_code=404, content={"error": "Listing not found"})
    # ListingDetail.jsx reads `subleases`, `reviews`, and `similar` as siblings
    # of `listing` and iterates over them. This dataset has no such records, so
    # return empty arrays to keep the page from crashing on undefined.
    return {"listing": listing, "subleases": [], "reviews": [], "similar": []}
