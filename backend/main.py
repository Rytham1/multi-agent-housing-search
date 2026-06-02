"""Listing + agent chat API for the frontend.

Run:  cd backend && uvicorn main:app --reload --port 5050
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import adapter
from chat_service import get_current_chat, handle_intake_message, run_property_search, start_new_chat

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


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/listings")
def list_listings(request: Request):
    params = dict(request.query_params)
    listings = adapter.get_listings(params)
    return {"listings": listings, "total": len(listings)}


@app.post("/api/chat/search-intake")
async def search_intake(request: Request):
    """One intake turn on the single active chat.

    Body:
      message   — user text (required)
      new_chat  — if true, wipe the previous thread first (use for "New chat")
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
    return await handle_intake_message(message, new_chat=new_chat)


@app.post("/api/chat/new")
async def new_chat():
    """Start over — removes the previous conversation and intake fields."""
    await start_new_chat()
    return {"ok": True}


@app.get("/api/chat/session")
async def get_chat_session():
    """Current chat only (one thread for the whole MVP)."""
    return await get_current_chat()


@app.post("/api/chat/property-search")
async def property_search(request: Request):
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
    listing = adapter.get_listing_by_id(listing_id)
    if listing is None:
        return JSONResponse(status_code=404, content={"error": "Listing not found"})
    return {"listing": listing, "subleases": [], "reviews": [], "similar": []}
