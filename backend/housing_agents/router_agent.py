"""Router Agent — the first stop for every chat message; picks which flow handles it."""

from dataclasses import dataclass

from openai import AsyncOpenAI
from agents import Agent, function_tool, OpenAIChatCompletionsModel
from agents.run_context import RunContextWrapper

from ollama_config import OLLAMA_MODEL

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model=OLLAMA_MODEL,
    openai_client=ollama_client,
)


@dataclass
class RoutingContext:
    """Scratch value the router agent writes its decision into (see chat_service.route_intent)."""

    intent: str = "intake"


@function_tool
def pick_intake(ctx: RunContextWrapper[RoutingContext]) -> str:
    """Route to the intake flow: user is still giving budget/bedrooms/distance."""
    ctx.context.intent = "intake"
    return "ok"


@function_tool
def pick_intake_filter(ctx: RunContextWrapper[RoutingContext]) -> str:
    """Route to intake-then-filter: criteria are already complete, re-run the search."""
    ctx.context.intent = "intake_filter"
    return "ok"


@function_tool
def pick_search(ctx: RunContextWrapper[RoutingContext]) -> str:
    """Route to the web-search flow: user is asking about one specific address/building."""
    ctx.context.intent = "search"
    return "ok"


@function_tool
def pick_off_topic(ctx: RunContextWrapper[RoutingContext]) -> str:
    """Route to the off-topic reply: message isn't about Davis student housing at all."""
    ctx.context.intent = "off_topic"
    return "ok"


router_agent = Agent[RoutingContext](
    name="Router Agent",
    model=ollama_model,
    instructions=(
        "You route each user message to exactly one handler. Call exactly one pick_* tool.\n\n"
        "pick_intake — User wants to FIND rentals in Davis. They need listing matches. "
        "Examples: help me find a house/apartment, looking for a place, under $2000, "
        "2 bedroom, miles from campus, show me listings. "
        "Also use when they are still giving budget, bedrooms, or distance.\n\n"
        "pick_intake_filter — User already finished intake (criteria_complete=yes) and is "
        "updating budget/bedrooms/miles or asking to search again with saved filters.\n\n"
        "pick_search — User wants INFO from the web, not our listing search. "
        "Examples: popular apartments in Davis, does a building allow pets, rent at Identity, "
        "what is Sol like, compare complexes, leasing start dates.\n\n"
        "pick_off_topic — Not about Davis student housing (e.g. geography trivia, other cities).\n\n"
        "When unsure between intake and search: if they want YOU to find places for them → intake. "
        "If they want to learn about an area or building → search."
    ),
    tools=[pick_intake, pick_intake_filter, pick_search, pick_off_topic],
)
