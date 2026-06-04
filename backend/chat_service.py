"""
chat_service.py — connects the website to your AI agents.

READ THIS FIRST
---------------
There is only ONE chat. If the user clicks "New chat", we delete everything
and start over.

Each message goes through route_intent():

  search        → Search agent (property questions, any time)
  intake        → Intake agent (budget / bedrooms / miles)
  intake_filter → Intake then Filter when criteria are already complete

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
_ui_messages: list[dict] = []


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
    global search_criteria, _chat_db, _ui_messages

    session = _chat_db_session()
    await session.clear_session()
    _chat_db = None
    search_criteria = HousingContext()
    _ui_messages = []

    if _NUMBERS_FILE.exists():
        _NUMBERS_FILE.unlink()


def _ui_add(role: str, text: str) -> None:
    text = (text or "").strip()
    if text:
        _ui_messages.append({"role": role, "text": text})


def _ui_messages_list() -> list[dict]:
    return list(_ui_messages)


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


def _run_listing_search() -> list:
    listings = search_listings(
        search_criteria.price,
        search_criteria.bedrooms,
        search_criteria.distance_from_campus,
    )
    search_criteria.matched_listings = listings
    _save_numbers_to_disk()
    return listings


async def find_matching_listings() -> tuple[str, list]:
    budget = search_criteria.price
    beds = search_criteria.bedrooms
    miles = search_criteria.distance_from_campus
    prompt = (
        f"Student budget ${budget}/mo, {beds} bedroom(s), within {miles} miles of campus. "
        "Call find_listings, then share your top 3-5 picks."
    )
    try:
        result = await Runner.run(
            filter_agent,
            prompt,
            context=search_criteria,
            session=None,
            run_config=RunConfig(tracing_disabled=True),
        )
        listings = list(search_criteria.matched_listings)
        if not listings:
            listings = _run_listing_search()
        text = _clean_assistant_text(result.final_output or "")
        if not text.strip():
            return _intake_done_message(listings), listings
        return text, listings
    except Exception:
        listings = _run_listing_search()
        return _intake_done_message(listings), listings


# orchestrator.py calls these with (context, session) — we use the one global chat above
async def run_supervisor_turn(message: str, _context: HousingContext, _session: SQLiteSession) -> str:
    return await ask_supervisor(message)


async def run_filter_turn(_context: HousingContext, _session: SQLiteSession) -> tuple[str, list]:
    return await find_matching_listings()


# ---------------------------------------------------------------------------
# Optional: Search agent (web questions about one address)
# ---------------------------------------------------------------------------


def _is_outside_davis(message: str) -> bool:
    text = (message or "").lower()
    if "davis" in text or "uc davis" in text:
        return False
    if re.search(r"\bsac\b", text):
        return True
    outside = (
        "sacramento",
        "woodland",
        "west sacramento",
        "berkeley",
        "san francisco",
        "los angeles",
    )
    for city in outside:
        if city in text:
            return True
    return False


def _outside_davis_reply() -> str:
    return (
        "I only help with rentals in Davis, CA (near UC Davis), not Sacramento or other cities. "
        "Want to search for a place in Davis instead?"
    )


def _is_clearly_davis(message: str) -> bool:
    text = (message or "").lower()
    if "davis" in text or "uc davis" in text or "95616" in text:
        return True
    hints = (
        "identity",
        "identit",
        "west village",
        "solv",
        "shasta",
        "tercero",
        "segundo",
    )
    for hint in hints:
        if hint in text:
            return True
    return False


def _davis_search_followup(message: str) -> str | None:
    text = (message or "").lower().strip()
    if not text:
        return None
    if text in ("yes", "yeah", "yep") or text.startswith("yes "):
        return None
    if _is_clearly_davis(message):
        return None
    if re.search(r"\b(st|street|ave|avenue|blvd|boulevard|dr|drive|ln|lane|way|rd|road)\b", text):
        return "Is this property in Davis, CA? I only search places in Davis."
    if re.search(r"\b(building|apartments|apartment|complex|hall|towers)\b", text):
        return "Is this in Davis, CA? I can look it up once you confirm."
    return None


def _clean_assistant_text(text: str) -> str:
    if not text:
        return text
    out = text
    leaks = (
        "This is in Davis, CA. Call tavily_search now.",
        "Give a short direct answer from the search results.",
        "Call tavily_search now.",
    )
    for part in leaks:
        out = out.replace(part, "")
    while "{" in out and "tavily_search" in out:
        start = out.find("{")
        end = out.find("}", start)
        if start < 0 or end < 0:
            break
        out = (out[:start] + out[end + 1 :]).strip()
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _is_davis_confirmation(message: str) -> bool:
    text = (message or "").lower().strip()
    if text in ("yes", "yeah", "yep"):
        return True
    if text.startswith("yes "):
        return True
    budget, bedrooms, distance = _field_signals(message)
    if budget or bedrooms or distance:
        return False
    if "looking for" in text or "find me" in text or "need a place" in text:
        return False
    if len(text) < 55 and "in davis" in text:
        return True
    return False


async def run_property_search(question: str, session: SQLiteSession | None = None) -> str:
    if _is_outside_davis(question):
        return _outside_davis_reply()
    followup = _davis_search_followup(question)
    if followup:
        return followup
    result = await Runner.run(
        search_agent,
        question,
        session=session,
        run_config=RunConfig(tracing_disabled=True),
    )
    return _clean_assistant_text(result.final_output or "")


# ---------------------------------------------------------------------------
# Build JSON for the frontend
# ---------------------------------------------------------------------------


def _missing_fields(ctx: HousingContext) -> list[str]:
    missing = []
    if ctx.price is None:
        missing.append("budget")
    if ctx.bedrooms is None:
        missing.append("bedrooms")
    if ctx.distance_from_campus is None:
        missing.append("distance")
    return missing


def _intake_done_message(listings: list) -> str:
    n = len(listings)
    base = (
        f"Perfect. I saved your filters: budget ${search_criteria.price}, "
        f"{search_criteria.bedrooms} bedroom(s), within "
        f"{search_criteria.distance_from_campus} miles from campus."
    )
    if n:
        return f"{base} I found {n} matching listings."
    return f"{base} No listings matched — try a higher budget or more miles from campus."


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


def _intake_reply_looks_bad(text: str) -> bool:
    if not text or len(text.strip()) < 8:
        return True
    lower = text.lower()
    bad_bits = ('{"', "set_budget", "set_bedrooms", "set_distance", "tool_call", "tavily")
    return any(b in lower for b in bad_bits)


def _clean_intake_reply(user_message: str, raw_assistant: str) -> str:
    text = (user_message or "").lower()
    if "name" in text and not any(ch.isdigit() for ch in text):
        return f"I'm Hone, your housing assistant. {_next_question(search_criteria)}"

    reply = _clean_assistant_text((raw_assistant or "").strip())

    if is_ready(search_criteria):
        if reply and not _intake_reply_looks_bad(reply):
            return reply
        return (
            f"Perfect. I saved your filters: budget ${search_criteria.price}, "
            f"{search_criteria.bedrooms} bedroom(s), within {search_criteria.distance_from_campus} miles."
        )

    if reply and not _intake_reply_looks_bad(reply):
        return reply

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


def _looks_like_property_cost_question(message: str) -> bool:
    text = (message or "").lower()
    if not any(w in text for w in ("cost", "price", "how much", "rent", "leasing")):
        return False
    return _is_clearly_davis(message) or "identity" in text or "identit" in text


def _is_off_topic(message: str) -> bool:
    text = (message or "").lower()
    off_terms = (
        "acres",
        "square miles",
        "population",
        "president",
        "capital of",
        "how big is",
        "size of usa",
        "size of america",
    )
    housing_terms = (
        "rent",
        "bedroom",
        "apartment",
        "davis",
        "lease",
        "identity",
        "identit",
        "campus",
        "listing",
        "housing",
        "pet",
        "parking",
    )
    if not any(t in text for t in off_terms):
        return False
    return not any(h in text for h in housing_terms)


def _off_topic_reply() -> str:
    return (
        "I help with student rentals in Davis, CA — budgets, listings, and specific buildings. "
        "What would you like to know about housing in Davis?"
    )


def _looks_like_intake_criteria(message: str) -> bool:
    if _looks_like_property_cost_question(message):
        return False
    budget, bedrooms, distance = _field_signals(message)
    if budget or bedrooms or distance:
        return True
    text = (message or "").lower()
    phrases = (
        "find me",
        "looking for",
        "need a place",
        "show me listings",
        "search for",
        "find a place",
        "place to live",
        "find housing",
        "need housing",
        "student housing",
    )
    return any(p in text for p in phrases)


def _looks_like_property_question(message: str) -> bool:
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
        "building",
        "complex",
        "property",
        "identity",
        "identit",
        "cost",
        "price",
        "how much",
        "tell me about",
        "what about",
        "does ",
        "is there",
        "can i",
        "street",
        " avenue",
        " st ",
    )
    if "house" in text or "houses" in text or "rental" in text or "rentals" in text:
        return True
    return any(term in text for term in detail_terms)


def route_intent(message: str, ctx: HousingContext) -> str:
    if _is_off_topic(message):
        return "off_topic"

    intake = _looks_like_intake_criteria(message)
    if intake:
        if is_ready(ctx):
            return "intake_filter"
        return "intake"

    if _is_davis_confirmation(message):
        return "search"
    if _looks_like_property_cost_question(message):
        return "search"
    if _looks_like_property_question(message):
        return "search"

    if is_ready(ctx):
        return "intake_filter"

    return "intake"


def _listings_for_response() -> list:
    listings = list(search_criteria.matched_listings)
    if listings:
        return listings
    if not is_ready(search_criteria):
        return []
    listings = search_listings(
        search_criteria.price,
        search_criteria.bedrooms,
        search_criteria.distance_from_campus,
    )
    search_criteria.matched_listings = listings
    return listings


async def run_intake_turn(message: str) -> str:
    _apply_regex_intake(message)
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
    return _clean_intake_reply(message, raw_assistant)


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
    body["messages"] = _ui_messages_list()
    return body


# ---------------------------------------------------------------------------
# What main.py calls
# ---------------------------------------------------------------------------


async def get_current_chat() -> dict:
    _load_numbers_from_disk()
    done = is_ready(search_criteria)
    listings = []
    if done:
        listings = search_listings(
            search_criteria.price,
            search_criteria.bedrooms,
            search_criteria.distance_from_campus,
        )
        search_criteria.matched_listings = listings
    return {
        "collected": to_frontend_collected(search_criteria),
        "complete": done,
        "intake_complete": done,
        "listings": listings,
        "messages": _ui_messages_list(),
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
    _ui_add("user", message)

    try:
        intent = route_intent(message, search_criteria)
        listings = []
        assistant = ""

        if intent == "off_topic":
            assistant = _off_topic_reply()
            listings = []

        elif intent == "search":
            assistant = await run_property_search(message, session=_chat_db_session())
            listings = _listings_for_response()

        elif intent == "intake":
            assistant = await run_intake_turn(message)
            if is_ready(search_criteria) and not had_all_three_before:
                assistant, listings = await find_matching_listings()

        elif intent == "intake_filter":
            assistant = await run_intake_turn(message)
            assistant, listings = await find_matching_listings()

        if not assistant.strip() and listings:
            assistant = f"I found {len(listings)} listings matching your search."

        assistant = _clean_assistant_text(assistant)
        _ui_add("assistant", assistant)
        return await _finish_response(assistant, listings)

    except Exception as error:
        intent = route_intent(message, search_criteria)
        warning = f"Ollama/agents unavailable ({error}). Used simple parsing instead."

        if intent == "off_topic":
            assistant = _off_topic_reply()
            listings = []
        elif intent == "search":
            assistant = _outside_davis_reply() if _is_outside_davis(message) else (
                "I need Ollama running for property questions. "
                "You can still search listings by sending budget, bedrooms, and miles from campus."
            )
            listings = _listings_for_response()
        else:
            collected = to_frontend_collected(search_criteria)
            fallback = intake_step(message, collected)
            search_criteria.price = fallback["collected"].get("budget")
            search_criteria.bedrooms = fallback["collected"].get("bedrooms")
            search_criteria.distance_from_campus = fallback["collected"].get("distance")
            listings = fallback.get("listings") or []
            if not listings and is_ready(search_criteria):
                listings = search_listings(
                    search_criteria.price,
                    search_criteria.bedrooms,
                    search_criteria.distance_from_campus,
                )
            search_criteria.matched_listings = listings
            _save_numbers_to_disk()
            assistant = fallback.get("assistant", "")
            if is_ready(search_criteria):
                assistant = _intake_done_message(listings)

        assistant = _clean_assistant_text(assistant)
        _ui_add("assistant", assistant)
        body = _response(assistant, listings, warning=warning)
        body["intake_complete"] = body["complete"]
        body["messages"] = _ui_messages_list()
        return body
