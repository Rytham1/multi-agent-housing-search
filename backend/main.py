"""Listing API for the frontend. Agent demo is orchestrator.py (CLI).

Run:  cd backend && uvicorn main:app --reload --port 5050
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import adapter

app = FastAPI(title="Davis Housing Search API", version="0.1.0")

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
    """Simple regex intake (no Ollama). Agent chat: run orchestrator.py instead."""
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
    listing = adapter.get_listing_by_id(listing_id)
    if listing is None:
        return JSONResponse(status_code=404, content={"error": "Listing not found"})
    return {"listing": listing, "subleases": [], "reviews": [], "similar": []}
