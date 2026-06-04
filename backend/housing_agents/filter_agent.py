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
    for i, home in enumerate(results[:12], 1):
        address = home.get("address", "Unknown address")
        price = home.get("priceMin", "?")
        beds = home.get("bedroomsMin", "?")
        dist = home.get("distanceMiles", "?")
        lines.append(f"{i}. {address} | ${price}/mo | {beds} bed | {dist} mi")

    more = ""
    if len(results) > 12:
        more = f"\n({len(results) - 12} more in the database — student sees all {len(results)} in the UI.)"

    return f"Found {len(results)} listings:\n" + "\n".join(lines) + more


filter_agent = Agent[HousingContext](
    name="Filter Agent",
    model=ollama_model,
    handoff_description=(
        "Use when budget, bedrooms, and max distance from campus are already saved. "
        "Searches the local listing database."
    ),
    instructions=(
        "You are a Davis student housing advisor.\n"
        "1. Call find_listings once.\n"
        "2. Pick your top 3 to 5 favorites from those results.\n"
        "3. For each pick: address, rent, bedrooms, miles from campus, and one short reason.\n"
        "4. Say how many listings matched total.\n"
        "5. Tell the student every match is in the results panel on the right.\n"
        "Only mention listings from the tool. Keep your reply short."
    ),
    tools=[find_listings],
)
