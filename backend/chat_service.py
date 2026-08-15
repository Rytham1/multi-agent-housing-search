"""
chat_service.py — connects the website to your AI agents.

READ THIS FIRST
---------------
Each browser tab gets its own chat, identified by a session id the frontend
generates and sends as the X-Session-Id header (see api/client.js). If the
header is missing (curl, tests) everything falls back to one shared
DEFAULT_SESSION_ID session. If the user clicks "New chat", we delete that
session's history and start over — other sessions are untouched.

Each message goes through the router agent, then:

  search        → Search agent (web / building questions)
  intake        → Intake agent (budget / bedrooms / miles)
  intake_filter → Intake then Filter when criteria are already complete

We remember two things per session:
  - The 3 search numbers  →  file: data/chat_context.json (dict keyed by session id)
  - The conversation      →  file: data/agent_chat.db (rows partitioned by session id)

State lives in the `_sessions` dict below for as long as the server process
runs; it's hydrated from disk the first time a given session id is seen, and
kept in memory after that (this app runs as a single process, so there's no
multi-worker sync concern).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from agents import Runner, RunConfig
from agents.memory import SQLiteSession

from adapter import intake_step
from housing_context import HousingContext, is_ready, to_frontend_collected
from housing_agents.filter_agent import filter_agent
from housing_agents.router_agent import router_agent, RoutingContext
from housing_agents.search_agent import search_agent
from housing_agents.supervisor_agent import supervisor_agent
from listings import search_listings

# ---------------------------------------------------------------------------
# Where we save things on disk
# ---------------------------------------------------------------------------

_DATA_FOLDER = Path(__file__).parent / "data"
_NUMBERS_FILE = _DATA_FOLDER / "chat_context.json"      # budget, beds, miles — per session id
_CHAT_DB_FILE = _DATA_FOLDER / "agent_chat.db"         # message history — per session id

DEFAULT_SESSION_ID = "default"   # used when the frontend sends no X-Session-Id header
CLI_SESSION_ID = "cli"           # used by orchestrator.py's standalone demo

# ---------------------------------------------------------------------------
# Per-session chat state (lives in memory while the server runs)
# ---------------------------------------------------------------------------


@dataclass
class _SessionState:
    """One visitor's chat: their collected numbers, agent-memory DB handle, and UI transcript."""

    search_criteria: HousingContext = field(default_factory=HousingContext)
    chat_db: SQLiteSession | None = None
    ui_messages: list[dict] = field(default_factory=list)


_sessions: dict[str, _SessionState] = {}


def _data_folder() -> None:
    _DATA_FOLDER.mkdir(parents=True, exist_ok=True)


def _get_session(session_id: str) -> _SessionState:
    """Return this session's state, creating it (and hydrating saved numbers) on first use."""
    state = _sessions.get(session_id)
    if state is None:
        state = _SessionState()
        data = _load_all_numbers().get(session_id)
        if data:
            state.search_criteria = HousingContext(
                price=data.get("price"),
                bedrooms=data.get("bedrooms"),
                distance_from_campus=data.get("distance_from_campus"),
            )
        _sessions[session_id] = state
    return state


def _chat_db_session(session_id: str) -> SQLiteSession:
    """Lazily open this session's slice of the shared SQLite conversation-memory DB."""
    state = _get_session(session_id)
    if state.chat_db is None:
        _data_folder()
        state.chat_db = SQLiteSession(session_id, db_path=_CHAT_DB_FILE)
    return state.chat_db


def _load_all_numbers() -> dict:
    """Read the whole {session_id: {price, bedrooms, distance_from_campus}} file."""
    if not _NUMBERS_FILE.exists():
        return {}
    try:
        with open(_NUMBERS_FILE) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_numbers_to_disk(session_id: str) -> None:
    """Persist this session's collected numbers alongside every other session's."""
    _data_folder()
    all_numbers = _load_all_numbers()
    ctx = _get_session(session_id).search_criteria
    all_numbers[session_id] = {
        "price": ctx.price,
        "bedrooms": ctx.bedrooms,
        "distance_from_campus": ctx.distance_from_campus,
    }
    with open(_NUMBERS_FILE, "w") as f:
        json.dump(all_numbers, f, indent=2)


def get_active_chat(session_id: str = CLI_SESSION_ID) -> tuple[HousingContext, SQLiteSession]:
    """Used by orchestrator.py — returns (search_criteria, conversation_db) for one session."""
    state = _get_session(session_id)
    return state.search_criteria, _chat_db_session(session_id)


# ---------------------------------------------------------------------------
# New chat = throw away this session's old one
# ---------------------------------------------------------------------------


async def start_new_chat(session_id: str = DEFAULT_SESSION_ID) -> None:
    """Clear this session's conversation memory and collected numbers; other sessions are untouched."""
    db = _chat_db_session(session_id)
    await db.clear_session()
    _sessions[session_id] = _SessionState()

    all_numbers = _load_all_numbers()
    if all_numbers.pop(session_id, None) is not None:
        _data_folder()
        with open(_NUMBERS_FILE, "w") as f:
            json.dump(all_numbers, f, indent=2)


def _ui_add(ui_messages: list[dict], role: str, text: str) -> None:
    """Append one transcript turn if there's actually text to show."""
    text = (text or "").strip()
    if text:
        ui_messages.append({"role": role, "text": text})


# ---------------------------------------------------------------------------
# Step A: Supervisor (collect budget, bedrooms, miles)
# ---------------------------------------------------------------------------


async def ask_supervisor(user_message: str, session_id: str) -> str:
    """Run the supervisor agent once for this session. Updates its search_criteria via its tools."""
    state = _get_session(session_id)
    memory = _chat_db_session(session_id)
    result = await Runner.run(
        supervisor_agent,
        user_message,
        context=state.search_criteria,
        session=memory,
        run_config=RunConfig(tracing_disabled=True),
    )
    _save_numbers_to_disk(session_id)
    return result.final_output or "Sorry, I didn't get a reply."


# ---------------------------------------------------------------------------
# Step B: Filter (find listings once we have all 3 numbers)
# ---------------------------------------------------------------------------


def _run_listing_search(session_id: str) -> list:
    """Search the local dataset directly (bypassing the LLM) using this session's saved numbers."""
    ctx = _get_session(session_id).search_criteria
    listings = search_listings(ctx.price, ctx.bedrooms, ctx.distance_from_campus)
    ctx.matched_listings = listings
    _save_numbers_to_disk(session_id)
    return listings


async def find_matching_listings(session_id: str) -> tuple[str, list]:
    """Ask the filter agent to search + summarize; falls back to a plain search on any failure."""
    ctx = _get_session(session_id).search_criteria
    budget, beds, miles = ctx.price, ctx.bedrooms, ctx.distance_from_campus
    prompt = (
        f"Student budget ${budget}/mo, {beds} bedroom(s), within {miles} miles of campus. "
        "Call find_listings, then share your top 3-5 picks."
    )
    try:
        result = await Runner.run(
            filter_agent,
            prompt,
            context=ctx,
            session=None,
            run_config=RunConfig(tracing_disabled=True),
        )
        listings = list(ctx.matched_listings)
        if not listings:
            listings = _run_listing_search(session_id)
        text = _clean_assistant_text(result.final_output or "")
        if not text.strip():
            return _intake_done_message(ctx, listings), listings
        return text, listings
    except Exception:
        listings = _run_listing_search(session_id)
        return _intake_done_message(ctx, listings), listings


# orchestrator.py calls these with (context, session) — kept for its CLI demo, which always
# operates on the CLI_SESSION_ID session rather than a per-request session id.
async def run_supervisor_turn(
    message: str, _context: HousingContext, _session: SQLiteSession, session_id: str = CLI_SESSION_ID
) -> str:
    return await ask_supervisor(message, session_id)


async def run_filter_turn(
    _context: HousingContext, _session: SQLiteSession, session_id: str = CLI_SESSION_ID
) -> tuple[str, list]:
    return await find_matching_listings(session_id)


# ---------------------------------------------------------------------------
# Optional: Search agent (web questions about one address)
# ---------------------------------------------------------------------------


def _is_outside_davis(message: str) -> bool:
    """True if the message names a city other than Davis (so we can decline to search it)."""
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
    """True if the message already names Davis, the zip code, or a known Davis building."""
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
    """If the message looks like an address/building but doesn't say where, ask to confirm Davis."""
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
    """Strip leaked prompt/tool-call text that the local model sometimes echoes back."""
    if not text:
        return text
    out = text
    leaks = (
        "This is in Davis, CA. Call tavily_search now.",
        "Give a short direct answer from the search results.",
        "Call tavily_search now.",
        "no function call",
        "function call is not",
        "not needed for this prompt",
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


async def run_property_search(question: str, session_id: str | None = None) -> str:
    """Answer a one-off question about a specific address/building via the search agent.

    session_id is optional: pass it to persist this Q&A in that session's conversation
    memory (used when routed to from handle_intake_message); omit it for a stateless,
    single-turn answer (used by orchestrator.py and the plain /property-search endpoint).
    """
    if _is_outside_davis(question):
        return _outside_davis_reply()
    followup = _davis_search_followup(question)
    if followup:
        return followup
    memory = _chat_db_session(session_id) if session_id else None
    result = await Runner.run(
        search_agent,
        question,
        session=memory,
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


def _intake_done_message(ctx: HousingContext, listings: list) -> str:
    n = len(listings)
    base = (
        f"Perfect. I saved your filters: budget ${ctx.price}, "
        f"{ctx.bedrooms} bedroom(s), within "
        f"{ctx.distance_from_campus} miles from campus."
    )
    if n:
        return f"{base} I found {n} matching listings."
    return f"{base} No listings matched — try a higher budget or more miles from campus."


def _next_question(ctx: HousingContext) -> str:
    """The next intake question to ask, based on which of the 3 fields is still missing."""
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
    """Heuristic check for a local-model reply that leaked tool-call syntax or refused to answer."""
    if not text or len(text.strip()) < 8:
        return True
    lower = text.lower()
    bad_bits = (
        '{"',
        "set_budget",
        "set_bedrooms",
        "set_distance",
        "tool_call",
        "tavily",
        "no function call",
        "function call is not",
        "function call needed",
        "cannot proceed",
        "i cannot proceed",
        "not needed for this prompt",
        "please provide more details about your housing needs",
    )
    return any(b in lower for b in bad_bits)


def _intake_starter_reply() -> str:
    return (
        "I can help you find a place in Davis. Tell me your max monthly budget, "
        "how many bedrooms you want (0 for studio), and how far from campus "
        "you are willing to live in miles."
    )


def _clean_intake_reply(user_message: str, raw_assistant: str, ctx: HousingContext) -> str:
    """Pick the best reply to show: the LLM's, or a deterministic fallback if it looks bad."""
    text = (user_message or "").lower()
    if "name" in text and not any(ch.isdigit() for ch in text):
        return f"I'm Hone, your housing assistant. {_next_question(ctx)}"

    reply = _clean_assistant_text((raw_assistant or "").strip())

    if is_ready(ctx):
        if reply and not _intake_reply_looks_bad(reply):
            return reply
        return (
            f"Perfect. I saved your filters: budget ${ctx.price}, "
            f"{ctx.bedrooms} bedroom(s), within {ctx.distance_from_campus} miles."
        )

    if reply and not _intake_reply_looks_bad(reply):
        return reply

    if _wants_to_find_place(user_message):
        return _intake_starter_reply()

    return _next_question(ctx)


def _apply_regex_intake(message: str, ctx: HousingContext) -> None:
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

    collected = to_frontend_collected(ctx)
    parsed = intake_step(normalized, collected).get("collected", {})

    budget = parsed.get("budget")
    if budget is not None and budget_signal:
        if ctx.price is None or wants_update("budget"):
            ctx.price = budget

    bedrooms = parsed.get("bedrooms")
    if bedrooms is not None and bedroom_signal:
        if ctx.bedrooms is None or wants_update("bedrooms"):
            ctx.bedrooms = bedrooms

    distance = parsed.get("distance")
    if distance is not None and distance_signal:
        if ctx.distance_from_campus is None or wants_update("distance"):
            ctx.distance_from_campus = distance


def _field_signals(message: str) -> tuple[bool, bool, bool]:
    """Whether the message even mentions budget/bedrooms/distance at all (word-level, not values)."""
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


def _is_off_topic(message: str) -> bool:
    """True for general-knowledge questions (population, geography, etc.) with no housing angle."""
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


def _route_intent_fallback(message: str, ctx: HousingContext) -> str:
    """Deterministic routing used only if the router agent call fails."""
    if _is_off_topic(message):
        return "off_topic"
    budget, bedrooms, distance = _field_signals(message)
    if is_ready(ctx) and (budget or bedrooms or distance):
        return "intake_filter"
    return "intake"


async def route_intent(message: str, ctx: HousingContext) -> str:
    """Ask the router agent which flow this message belongs to: search / intake / intake_filter / off_topic."""
    routing = RoutingContext()
    ready = is_ready(ctx)
    prompt = (
        f"criteria_complete={'yes' if ready else 'no'}\n"
        f"budget={ctx.price}\n"
        f"bedrooms={ctx.bedrooms}\n"
        f"miles_from_campus={ctx.distance_from_campus}\n\n"
        f"User: {message}"
    )
    try:
        await Runner.run(
            router_agent,
            prompt,
            context=routing,
            session=None,
            run_config=RunConfig(tracing_disabled=True),
        )
        intent = routing.intent
        if intent in ("intake", "intake_filter", "search", "off_topic"):
            if intent == "intake" and ready:
                return "intake_filter"
            return intent
    except Exception:
        pass
    return _route_intent_fallback(message, ctx)


def _listings_for_response(ctx: HousingContext) -> list:
    """Whatever we already matched, or a fresh search if criteria are complete but nothing's cached."""
    listings = list(ctx.matched_listings)
    if listings:
        return listings
    if not is_ready(ctx):
        return []
    listings = search_listings(ctx.price, ctx.bedrooms, ctx.distance_from_campus)
    ctx.matched_listings = listings
    return listings


def _wants_to_find_place(message: str) -> bool:
    text = (message or "").lower()
    return any(
        p in text
        for p in ("find", "looking for", "help me", "need a", "search for", "house", "apartment", "place")
    )


async def run_intake_turn(message: str, session_id: str) -> str:
    """One intake turn: apply regex parsing, then ask the supervisor agent if fields are still missing."""
    ctx = _get_session(session_id).search_criteria
    _apply_regex_intake(message, ctx)
    if is_ready(ctx):
        _save_numbers_to_disk(session_id)
        return _clean_intake_reply(message, "", ctx)

    budget_signal, bedroom_signal, distance_signal = _field_signals(message)
    if (
        not budget_signal
        and not bedroom_signal
        and not distance_signal
        and _wants_to_find_place(message)
    ):
        return _intake_starter_reply()

    before_price = ctx.price
    before_bedrooms = ctx.bedrooms
    before_distance = ctx.distance_from_campus
    raw_assistant = await ask_supervisor(message, session_id)
    _apply_regex_intake(message, ctx)
    budget_signal, bedroom_signal, distance_signal = _field_signals(message)
    if not budget_signal:
        ctx.price = before_price
    if not bedroom_signal:
        ctx.bedrooms = before_bedrooms
    if not distance_signal:
        ctx.distance_from_campus = before_distance
    return _clean_intake_reply(message, raw_assistant, ctx)


def _response(
    assistant: str,
    ctx: HousingContext,
    listings: list | None = None,
    *,
    warning: str | None = None,
) -> dict:
    """Same shape Home.jsx already expects."""
    done = is_ready(ctx)
    out = {
        "assistant": assistant,
        "collected": to_frontend_collected(ctx),
        "complete": done,
        "intake_complete": done,
        "listings": listings or [],
    }
    if warning:
        out["warning"] = warning
    return out


async def _finish_response(
    assistant: str, ctx: HousingContext, ui_messages: list[dict], listings: list | None = None, **extra
) -> dict:
    body = _response(assistant, ctx, listings, warning=extra.get("warning"))
    body["messages"] = list(ui_messages)
    return body


# ---------------------------------------------------------------------------
# What main.py calls
# ---------------------------------------------------------------------------


async def get_current_chat(session_id: str = DEFAULT_SESSION_ID) -> dict:
    """Everything the frontend needs to redraw this session's chat on page load."""
    state = _get_session(session_id)
    ctx = state.search_criteria
    done = is_ready(ctx)
    listings = []
    if done:
        listings = search_listings(ctx.price, ctx.bedrooms, ctx.distance_from_campus)
        ctx.matched_listings = listings
    return {
        "collected": to_frontend_collected(ctx),
        "complete": done,
        "intake_complete": done,
        "listings": listings,
        "messages": list(state.ui_messages),
    }


async def handle_intake_message(message: str, session_id: str = DEFAULT_SESSION_ID, *, new_chat: bool = False) -> dict:
    """
    POST /api/chat/search-intake — one user message, one JSON response, scoped to session_id.

    new_chat=True  →  wipe this session's old chat first (frontend "New chat" button)
    """
    if new_chat:
        await start_new_chat(session_id)

    state = _get_session(session_id)
    ctx = state.search_criteria
    had_all_three_before = is_ready(ctx)
    _ui_add(state.ui_messages, "user", message)

    try:
        intent = await route_intent(message, ctx)
        listings = []
        assistant = ""

        if intent == "off_topic":
            assistant = _off_topic_reply()
            listings = []

        elif intent == "search":
            assistant = await run_property_search(message, session_id=session_id)
            listings = _listings_for_response(ctx)

        elif intent == "intake":
            assistant = await run_intake_turn(message, session_id)
            if is_ready(ctx) and not had_all_three_before:
                assistant, listings = await find_matching_listings(session_id)

        elif intent == "intake_filter":
            assistant = await run_intake_turn(message, session_id)
            assistant, listings = await find_matching_listings(session_id)

        if not assistant.strip() and listings:
            assistant = f"I found {len(listings)} listings matching your search."

        assistant = _clean_assistant_text(assistant)
        _ui_add(state.ui_messages, "assistant", assistant)
        return await _finish_response(assistant, ctx, state.ui_messages, listings)

    except Exception as error:
        intent = await route_intent(message, ctx)
        warning = f"Ollama/agents unavailable ({error}). Used simple parsing instead."

        if intent == "off_topic":
            assistant = _off_topic_reply()
            listings = []
        elif intent == "search":
            assistant = _outside_davis_reply() if _is_outside_davis(message) else (
                "I need Ollama running for property questions. "
                "You can still search listings by sending budget, bedrooms, and miles from campus."
            )
            listings = _listings_for_response(ctx)
        else:
            collected = to_frontend_collected(ctx)
            fallback = intake_step(message, collected)
            ctx.price = fallback["collected"].get("budget")
            ctx.bedrooms = fallback["collected"].get("bedrooms")
            ctx.distance_from_campus = fallback["collected"].get("distance")
            listings = fallback.get("listings") or []
            if not listings and is_ready(ctx):
                listings = search_listings(ctx.price, ctx.bedrooms, ctx.distance_from_campus)
            ctx.matched_listings = listings
            _save_numbers_to_disk(session_id)
            assistant = fallback.get("assistant", "")
            if is_ready(ctx):
                assistant = _intake_done_message(ctx, listings)

        assistant = _clean_assistant_text(assistant)
        _ui_add(state.ui_messages, "assistant", assistant)
        body = _response(assistant, ctx, listings, warning=warning)
        body["intake_complete"] = body["complete"]
        body["messages"] = list(state.ui_messages)
        return body
