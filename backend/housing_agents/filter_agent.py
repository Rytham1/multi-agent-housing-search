import os

from openai import AsyncOpenAI
from agents import Agent, function_tool, OpenAIChatCompletionsModel
from agents.run_context import RunContextWrapper

from housing_context import HousingContext
from listings import search_listings
from ollama_config import OLLAMA_MODEL


ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model=OLLAMA_MODEL,
    openai_client=ollama_client,
)


@function_tool
def find_listings(ctx: RunContextWrapper[HousingContext]) -> str:
    """Find rentals matching budget, bedrooms, and max miles from campus in context."""
    budget = ctx.context.price
    bedrooms = ctx.context.bedrooms
    miles = ctx.context.distance_from_campus

    if budget is None or bedrooms is None or miles is None:
        return (
            "Cannot search yet. Need all three: max budget, bedrooms, "
            "and max miles from campus."
        )

    results = search_listings(budget, bedrooms, miles)
    ctx.context.matched_listings = results

    if not results:
        return "No listings matched. Try a higher budget or more miles from campus."

    lines = []
    for home in results[:5]:
        address = home.get("address", "Unknown address")
        price = home.get("priceMin", "?")
        beds = home.get("bedroomsMin", "?")
        dist = home.get("distanceMiles", "?")
        lines.append(f"- {address} | ${price}/mo | {beds} bed | {dist} mi from campus")

    more = ""
    if len(results) > 5:
        more = f"\n...plus {len(results) - 5} more."

    return f"Found {len(results)} listings:\n" + "\n".join(lines) + more


filter_agent = Agent[HousingContext](
    name="Filter Agent",
    model=ollama_model,
    handoff_description=(
        "Use when budget, bedrooms, and max distance from campus are already saved. "
        "Searches the local listing database."
    ),
    instructions=(
        "You are the Filter Agent. You search the Davis rental database.\n"
        "Call find_listings when price, bedrooms, and distance_from_campus are set.\n"
        "Then summarize the results clearly for the student."
    ),
    tools=[find_listings],
)
