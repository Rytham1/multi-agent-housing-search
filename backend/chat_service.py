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
import re
from pathlib import Path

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

    # Always clear the "current" session rows from SQLite, even after
    # backend restarts where _chat_db may be None but old rows still exist.
    session = _chat_db_session()
    await session.clear_session()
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


async def run_property_search(question: str, session: SQLiteSession | None = None) -> str:
    result = await Runner.run(
        search_agent,
        question,
        session=session,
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


def _missing_fields(ctx: HousingContext) -> list[str]:
    missing = []
    if ctx.price is None:
        missing.append("budget")
    if ctx.bedrooms is None:
        missing.append("bedrooms")
    if ctx.distance_from_campus is None:
        missing.append("distance")
    return missing


def _next_question(ctx: HousingContext) -> str:
    missing = _missing_fields(ctx)
    if not missing:
        return "Great — I have budget, bedrooms, and distance. I am searching now."
    nxt = missing[0]
    if nxt == "budget":
        return "What is your max monthly budget in dollars?"
    if nxt == "bedrooms":
        return "How many bedrooms do you need? (Use 0 for studio.)"
    return "How far from campus do you want to live (in miles)?"


def _clean_intake_reply(user_message: str, raw_assistant: str) -> str:
    """
    Keep intake replies stable and beginner-friendly even if the LLM wording
    gets messy or hallucinates tool-debug text.
    """
    text = (user_message or "").lower()
    if "name" in text and not any(ch.isdigit() for ch in text):
        return f"I'm Hone, your housing assistant. {_next_question(search_criteria)}"
    if is_ready(search_criteria):
        return (
            f"Perfect. I saved your filters: budget ${search_criteria.price}, "
            f"{search_criteria.bedrooms} bedroom(s), within {search_criteria.distance_from_campus} miles."
        )
    # For incomplete intake, always ask one clear missing field.
    return _next_question(search_criteria)


def _apply_regex_intake(message: str) -> None:
    """
    Deterministic helper (high confidence only).
    - Fills missing fields when phrasing is obvious.
    - Does not overwrite existing fields unless the user clearly indicates
      they are changing/updating that field.
    """
    text = (message or "").lower()
    normalized = re.sub(r"\b(\d+)\s*bands?\b", lambda m: str(int(m.group(1)) * 1000), text)

    budget_signal = bool(
        re.search(
            r"\$|\bbudget\b|\brent\b|\bmonth\b|\bunder\b|\bover\b|\bmax\b|\bminimum\b|\bless\b|\bbands?\b",
            normalized,
        )
    )
    bedroom_signal = bool(re.search(r"\bstudio\b|\bbed(room)?s?\b|\bbdrm\b|\bbr\b", normalized))
    distance_signal = bool(re.search(r"\bmile(s)?\b|\bmi\b|\bcampus\b|\bfar\b|\bwithin\b", normalized))

    def wants_update(field: str) -> bool:
        if not re.search(r"\b(change|update|instead|actually|set|make)\b", normalized):
            return False
        if field == "budget":
            return budget_signal
        if field == "bedrooms":
            return bedroom_signal
        return distance_signal

    collected = to_frontend_collected(search_criteria)
    parsed = intake_step(normalized, collected).get("collected", {})

    budget = parsed.get("budget")
    if budget is not None and budget_signal:
        if search_criteria.price is None or wants_update("budget"):
            search_criteria.price = budget

    bedrooms = parsed.get("bedrooms")
    if bedrooms is not None and bedroom_signal:
        if search_criteria.bedrooms is None or wants_update("bedrooms"):
            search_criteria.bedrooms = bedrooms

    distance = parsed.get("distance")
    if distance is not None and distance_signal:
        if search_criteria.distance_from_campus is None or wants_update("distance"):
            search_criteria.distance_from_campus = distance


def _field_signals(message: str) -> tuple[bool, bool, bool]:
    text = (message or "").lower()
    normalized = re.sub(r"\b(\d+)\s*bands?\b", lambda m: str(int(m.group(1)) * 1000), text)
    budget = bool(
        re.search(
            r"\$|\bbudget\b|\brent\b|\bmonth\b|\bunder\b|\bover\b|\bmax\b|\bminimum\b|\bless\b|\bbands?\b",
            normalized,
        )
    )
    bedrooms = bool(re.search(r"\bstudio\b|\bbed(room)?s?\b|\bbdrm\b|\bbr\b", normalized))
    distance = bool(re.search(r"\bmile(s)?\b|\bmi\b|\bcampus\b|\bfar\b|\bwithin\b", normalized))
    return budget, bedrooms, distance


def _looks_like_property_detail_question(message: str) -> bool:
    """
    Heuristic: if intake is complete and the user asks about listing details,
    route to Search Agent (web lookup) instead of re-running filter.
    """
    text = (message or "").lower()
    if not text.strip():
        return False

    detail_terms = (
        "pet",
        "pets",
        "parking",
        "pool",
        "utility",
        "utilities",
        "wifi",
        "internet",
        "lease",
        "deposit",
        "furnished",
        "laundry",
        "washer",
        "dryer",
        "address",
        "does ",
        "is there",
        "can i",
    )
    return "?" in text or any(term in text for term in detail_terms)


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
            # First do deterministic parsing for bundled inputs.
            _apply_regex_intake(message)
            before_price = search_criteria.price
            before_bedrooms = search_criteria.bedrooms
            before_distance = search_criteria.distance_from_campus
            raw_assistant = await ask_supervisor(message)
            # Guardrail: if LLM mis-parsed slang/numbers, re-apply high-confidence hints.
            _apply_regex_intake(message)
            budget_signal, bedroom_signal, distance_signal = _field_signals(message)
            if not budget_signal:
                search_criteria.price = before_price
            if not bedroom_signal:
                search_criteria.bedrooms = before_bedrooms
            if not distance_signal:
                search_criteria.distance_from_campus = before_distance
            assistant = _clean_intake_reply(message, raw_assistant)
            listings = []
        else:
            if _looks_like_property_detail_question(message):
                # After filters are set, use Search Agent for detail questions.
                assistant = await run_property_search(message, session=_chat_db_session())
                listings = list(search_criteria.matched_listings)
                if not listings:
                    listings = search_listings(
                        search_criteria.price,
                        search_criteria.bedrooms,
                        search_criteria.distance_from_campus,
                    )
                    search_criteria.matched_listings = listings
            else:
                # User may still be refining filters after intake completion.
                before_price = search_criteria.price
                before_bedrooms = search_criteria.bedrooms
                before_distance = search_criteria.distance_from_campus
                raw_assistant = await ask_supervisor(message)
                _apply_regex_intake(message)
                budget_signal, bedroom_signal, distance_signal = _field_signals(message)
                if not budget_signal:
                    search_criteria.price = before_price
                if not bedroom_signal:
                    search_criteria.bedrooms = before_bedrooms
                if not distance_signal:
                    search_criteria.distance_from_campus = before_distance
                assistant = _clean_intake_reply(message, raw_assistant)
                _, listings = await find_matching_listings()

        # Just finished collecting all 3 this turn? Run filter now.
        if is_ready(search_criteria) and not had_all_three_before:
            filter_text, listings = await find_matching_listings()
            # Keep the message predictable for MVP.
            assistant = _clean_intake_reply(message, filter_text or assistant)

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
