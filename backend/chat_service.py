"""
chat_service.py — connects the website to your AI agents.

READ THIS FIRST
---------------
There is only ONE chat. If the user clicks "New chat", we delete everything
and start over.

Each time the user sends a message, we do ONE of two things:

  A) Still need budget / bedrooms / miles?
       → Run the SUPERVISOR agent (talks to the student, saves the 3 numbers)

  B) Already have all 3?
       → Run the FILTER agent (searches listings.json and returns matches)

We remember two things:
  - The 3 search numbers  →  file: data/chat_context.json
  - The conversation      →  file: data/agent_chat.db
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# Ollama + agents library setup
os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "true")
os.environ.setdefault("OPENAI_API_KEY", "ollama")

from agents import Runner, RunConfig
from agents.memory import SQLiteSession

from adapter import intake_step
from housing_context import HousingContext, is_ready, to_frontend_collected
from housing_agents.filter_agent import filter_agent
from housing_agents.search_agent import search_agent
from housing_agents.supervisor_agent import supervisor_agent
from listings import search_listings

# ---------------------------------------------------------------------------
# Where we save things on disk
# ---------------------------------------------------------------------------

_DATA_FOLDER = Path(__file__).parent / "data"
_NUMBERS_FILE = _DATA_FOLDER / "chat_context.json"      # budget, beds, miles
_CHAT_DB_FILE = _DATA_FOLDER / "agent_chat.db"         # message history

# ---------------------------------------------------------------------------
# The one active chat (lives in memory while the server runs)
# ---------------------------------------------------------------------------

search_criteria = HousingContext()   # budget, bedrooms, distance
_chat_db: SQLiteSession | None = None


def _data_folder() -> None:
    _DATA_FOLDER.mkdir(parents=True, exist_ok=True)


def _chat_db_session() -> SQLiteSession:
    global _chat_db
    if _chat_db is None:
        _data_folder()
        _chat_db = SQLiteSession("current", db_path=_CHAT_DB_FILE)
    return _chat_db


def _load_numbers_from_disk() -> None:
    """Put saved budget/bedrooms/miles into search_criteria."""
    global search_criteria
    if not _NUMBERS_FILE.exists():
        search_criteria = HousingContext()
        return
    try:
        with open(_NUMBERS_FILE) as f:
            data = json.load(f)
        search_criteria = HousingContext(
            price=data.get("price"),
            bedrooms=data.get("bedrooms"),
            distance_from_campus=data.get("distance_from_campus"),
        )
    except (json.JSONDecodeError, OSError):
        search_criteria = HousingContext()


def _save_numbers_to_disk() -> None:
    _data_folder()
    with open(_NUMBERS_FILE, "w") as f:
        json.dump(
            {
                "price": search_criteria.price,
                "bedrooms": search_criteria.bedrooms,
                "distance_from_campus": search_criteria.distance_from_campus,
            },
            f,
            indent=2,
        )


def get_active_chat() -> tuple[HousingContext, SQLiteSession]:
    """Used by orchestrator.py — returns (search_criteria, conversation_db)."""
    if search_criteria.price is None and search_criteria.bedrooms is None:
        _load_numbers_from_disk()
    return search_criteria, _chat_db_session()


# ---------------------------------------------------------------------------
# New chat = throw away the old one
# ---------------------------------------------------------------------------


async def start_new_chat() -> None:
    global search_criteria, _chat_db

    if _chat_db:
        await _chat_db.clear_session()
    _chat_db = None
    search_criteria = HousingContext()

    if _NUMBERS_FILE.exists():
        _NUMBERS_FILE.unlink()


# ---------------------------------------------------------------------------
# Step A: Supervisor (collect budget, bedrooms, miles)
# ---------------------------------------------------------------------------


async def ask_supervisor(user_message: str) -> str:
    """Run the supervisor agent once. Updates search_criteria via its tools."""
    memory = _chat_db_session()
    result = await Runner.run(
        supervisor_agent,
        user_message,
        context=search_criteria,
        session=memory,
        run_config=RunConfig(tracing_disabled=True),
    )
    _save_numbers_to_disk()
    return result.final_output or "Sorry, I didn't get a reply."


# ---------------------------------------------------------------------------
# Step B: Filter (find listings once we have all 3 numbers)
# ---------------------------------------------------------------------------


async def find_matching_listings() -> tuple[str, list]:
    """Run the filter agent, then return (assistant_text, listings)."""
    memory = _chat_db_session()
    result = await Runner.run(
        filter_agent,
        "Find listings that match my saved budget, bedrooms, and distance from campus.",
        context=search_criteria,
        session=memory,
        run_config=RunConfig(tracing_disabled=True),
    )

    listings = list(search_criteria.matched_listings)
    if not listings:
        listings = search_listings(
            search_criteria.price,
            search_criteria.bedrooms,
            search_criteria.distance_from_campus,
        )
        search_criteria.matched_listings = listings

    _save_numbers_to_disk()
    text = result.final_output or ""
    return text, listings


# orchestrator.py calls these with (context, session) — we use the one global chat above
async def run_supervisor_turn(message: str, _context: HousingContext, _session: SQLiteSession) -> str:
    return await ask_supervisor(message)


async def run_filter_turn(_context: HousingContext, _session: SQLiteSession) -> tuple[str, list]:
    return await find_matching_listings()


# ---------------------------------------------------------------------------
# Optional: Search agent (web questions about one address)
# ---------------------------------------------------------------------------


async def run_property_search(question: str) -> str:
    result = await Runner.run(
        search_agent,
        question,
        run_config=RunConfig(tracing_disabled=True),
    )
    return result.final_output or ""


# ---------------------------------------------------------------------------
# Build JSON for the frontend
# ---------------------------------------------------------------------------


async def _conversation_for_frontend() -> list[dict]:
    """Simple [{role, text}, ...] list from the SQLite chat history."""
    items = await _chat_db_session().get_items()
    messages = []
    for item in items:
        if not isinstance(item, dict) or item.get("role") not in ("user", "assistant"):
            continue
        content = item.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            text = "".join(
                block.get("text", "")
                for block in content
                if isinstance(block, dict)
            ).strip()
        else:
            text = ""
        if text:
            messages.append({"role": item["role"], "text": text})
    return messages


def _response(
    assistant: str,
    listings: list | None = None,
    *,
    warning: str | None = None,
) -> dict:
    """Same shape Home.jsx already expects."""
    done = is_ready(search_criteria)
    out = {
        "assistant": assistant,
        "collected": to_frontend_collected(search_criteria),
        "complete": done,
        "intake_complete": done,
        "listings": listings or [],
    }
    if warning:
        out["warning"] = warning
    return out


async def _finish_response(assistant: str, listings: list | None = None, **extra) -> dict:
    body = _response(assistant, listings, warning=extra.get("warning"))
    body["messages"] = await _conversation_for_frontend()
    return body


# ---------------------------------------------------------------------------
# What main.py calls
# ---------------------------------------------------------------------------


async def get_current_chat() -> dict:
    """GET /api/chat/session — return current state without a new message."""
    _load_numbers_from_disk()
    done = is_ready(search_criteria)
    return {
        "collected": to_frontend_collected(search_criteria),
        "complete": done,
        "intake_complete": done,
        "listings": list(search_criteria.matched_listings) if done else [],
        "messages": await _conversation_for_frontend(),
    }


async def handle_intake_message(message: str, *, new_chat: bool = False) -> dict:
    """
    POST /api/chat/search-intake — one user message, one JSON response.

    new_chat=True  →  wipe old chat first (frontend "New chat" button)
    """
    if new_chat:
        await start_new_chat()

    _load_numbers_from_disk()
    had_all_three_before = is_ready(search_criteria)

    # --- Try the real agents (need Ollama running) ---
    try:
        if not had_all_three_before:
            assistant = await ask_supervisor(message)
            listings = []
        else:
            assistant, listings = await find_matching_listings()

        # Just finished collecting all 3 this turn? Run filter now.
        if is_ready(search_criteria) and not had_all_three_before:
            filter_text, listings = await find_matching_listings()
            if not assistant.strip():
                assistant = filter_text

        if not assistant.strip() and listings:
            assistant = f"I found {len(listings)} listings matching your search."

        return await _finish_response(assistant, listings)

    except Exception as error:
        # Ollama off? Use simple regex parsing instead.
        collected = to_frontend_collected(search_criteria)
        fallback = intake_step(message, collected)
        search_criteria.price = fallback["collected"].get("budget")
        search_criteria.bedrooms = fallback["collected"].get("bedrooms")
        search_criteria.distance_from_campus = fallback["collected"].get("distance")
        search_criteria.matched_listings = fallback.get("listings") or []
        _save_numbers_to_disk()

        body = {
            **fallback,
            "intake_complete": fallback.get("complete", False),
            "warning": f"Ollama/agents unavailable ({error}). Used simple parsing instead.",
        }
        body["messages"] = await _conversation_for_frontend()
        return body
