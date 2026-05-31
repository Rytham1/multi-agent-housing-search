import asyncio
import json
import math
import os
import sys
from pathlib import Path
from openai import AsyncOpenAI
from agents import Agent, Runner, RunConfig, function_tool, OpenAIChatCompletionsModel

# Compute project root from this file location
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = PROJECT_ROOT / "data" / "listings.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "affordable_listings.json"

# Center anchor point for spatial filtering (UC Davis Memorial Union)
CAMPUS_LAT = 38.5382
CAMPUS_LNG = -121.7617


def _haversine_miles(lat1, lng1, lat2, lng2):
    """Pure backend math utility: Great-circle distance calculation in miles."""
    if None in (lat1, lng1, lat2, lng2):
        return None
    r = 3958.8  # Earth radius in miles
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return round(r * 2 * math.asin(math.sqrt(a)), 1)


@function_tool
def filter_listings_agent_tool(max_price: int, max_distance: float = None) -> str:
    """
    Filters the raw listings database by price and distance from the UC Davis campus.
    Saves the subset to disk and returns a JSON payload summary for agent reasoning.
    
    Args:
        max_price: The maximum rent price ceiling allowed.
        max_distance: Optional maximum radius in miles from UC Davis campus center.
    """
    if not DEFAULT_INPUT.exists():
        return json.dumps({"error": f"Source listings file missing at {DEFAULT_INPUT}"})

    with open(DEFAULT_INPUT, "r") as f:
        listings = json.load(f)

    filtered_listings = []

    for house in listings:
        # 1. Price filtering condition
        price = house.get("price")
        if price is None or price > max_price:
            continue

        # 2. Distance filtering condition (Calculated on the fly)
        distance = _haversine_miles(
            house.get("latitude"), house.get("longitude"), CAMPUS_LAT, CAMPUS_LNG
        )
        
        if max_distance is not None:
            if distance is None or distance > max_distance:
                continue

        # Append raw dictionary data with the newly added backend distance metric
        house_copy = house.copy()
        house_copy["distanceFromCampusMiles"] = distance
        filtered_listings.append(house_copy)

    # Sort results by proximity to campus
    filtered_listings.sort(key=lambda x: (x.get("distanceFromCampusMiles") is None, x.get("distanceFromCampusMiles") or 0))

    # Write data snapshot out for other pipeline agents to access
    DEFAULT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with open(DEFAULT_OUTPUT, "w") as f:
        json.dump(filtered_listings, f, indent=4)

    # Return structured data to the LLM agent context window
    return json.dumps(filtered_listings)


# --- Multi-Agent Node Architecture ---

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model="llama3.1",
    openai_client=ollama_client,
)

search_agent = Agent(
    name="Filter Agent",
    model=ollama_model,
    instructions=(
        "You are the Filter Agent. Your objective is to filter a raw dataset matching user criteria.\n"
        "1. Extract numerical budget limits and maximum distance requirements from incoming requests.\n"
        "2. Execute 'filter_listings_agent_tool' using those parameters to run the database check.\n"
        "3. Provide a concise summaries of properties matching the criteria to pass along to the next agent."
    ),
    tools=[filter_listings_agent_tool],
)


async def main():
    # Example input targeting your raw dataset attributes
    user_query = "Give me all listings under $3600 that are within 1.5 miles of campus."
    
    result = await Runner.run(
        search_agent,
        user_query,
        run_config=RunConfig(tracing_disabled=True),
    )
    print("\n--- AGENT SEARCH OUTPUT ---")
    print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())