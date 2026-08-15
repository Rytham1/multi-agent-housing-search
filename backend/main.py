"""Listing + agent chat API for the frontend.

Run:  cd backend && uvicorn main:app --reload --port 5050
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import adapter
from chat_service import (
    DEFAULT_SESSION_ID,
    get_current_chat,
    handle_intake_message,
    run_property_search,
    start_new_chat,
)

app = FastAPI(title="Davis Housing Search API", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"error": str(exc) or "Internal server error"})


def _session_id(request: Request) -> str:
    """Which visitor's chat this request belongs to (frontend sends a per-tab id header)."""
    return request.headers.get("x-session-id") or DEFAULT_SESSION_ID


@app.get("/api/health")
def health():
    """Liveness check — used by the frontend to decide when to fall back to an error state."""
    return {"status": "ok"}


@app.get("/api/listings")
def list_listings(request: Request):
    """List/search listings. Query params: q, bedrooms, priceMin, priceMax, sublease (see adapter.filter_raw_listings)."""
    params = dict(request.query_params)
    listings = adapter.get_listings(params)
    return {"listings": listings, "total": len(listings)}


@app.post("/api/chat/search-intake")
async def search_intake(request: Request):
    """One intake turn on this visitor's chat (X-Session-Id header picks which one).

    Body:
      message   — user text (required)
      new_chat  — if true, wipe this session's previous thread first (use for "New chat")
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    message = (body.get("message") or "").strip()
    if not message:
        return JSONResponse(status_code=400, content={"error": "message is required"})
    new_chat = bool(body.get("new_chat"))
    return await handle_intake_message(message, _session_id(request), new_chat=new_chat)


@app.post("/api/chat/new")
async def new_chat(request: Request):
    """Start over — removes this session's previous conversation and intake fields."""
    await start_new_chat(_session_id(request))
    return {"ok": True}


@app.get("/api/chat/session")
async def get_chat_session(request: Request):
    """This visitor's current chat state (one thread per session id)."""
    return await get_current_chat(_session_id(request))


@app.post("/api/chat/property-search")
async def property_search(request: Request):
    """One-off, stateless Q&A about a specific address/building (pets, parking, etc.).

    Body: question (or message) — required.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    question = (body.get("question") or body.get("message") or "").strip() if isinstance(body, dict) else ""
    if not question:
        return JSONResponse(status_code=400, content={"error": "question is required"})
    answer = await run_property_search(question)
    return {"assistant": answer}


@app.get("/api/listings/{listing_id}")
def get_listing(listing_id: str):
    """Single listing detail. subleases/reviews/similar are always empty — not implemented yet."""
    listing = adapter.get_listing_by_id(listing_id)
    if listing is None:
        return JSONResponse(status_code=404, content={"error": "Listing not found"})
    return {"listing": listing, "subleases": [], "reviews": [], "similar": []}
