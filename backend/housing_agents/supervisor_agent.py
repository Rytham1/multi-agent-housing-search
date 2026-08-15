"""Supervisor Agent — chats with the student to collect budget, bedrooms, and distance."""

import os

from dotenv import load_dotenv
from openai import AsyncOpenAI
from agents import Agent, function_tool, OpenAIChatCompletionsModel
from agents.model_settings import ModelSettings
from agents.run_context import RunContextWrapper

from housing_context import HousingContext
from ollama_config import OLLAMA_MODEL

load_dotenv()

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model=OLLAMA_MODEL,
    openai_client=ollama_client,
)


@function_tool
def set_budget(ctx: RunContextWrapper[HousingContext], max_price: int) -> str:
    """Save max monthly rent in dollars. Call when they mention budget, rent, price, or phrases like 'under 1000' or '$1300' — pass the number only (1000, not 1000/mo text)."""
    ctx.context.price = int(max_price)
    if ctx.context.bedrooms is None:
        return f"Saved max rent ${int(max_price)}/mo. Still need bedroom count."
    if ctx.context.distance_from_campus is None:
        return f"Saved max rent ${int(max_price)}/mo. Still need max miles from campus."
    return f"Saved max rent ${int(max_price)}/mo. All three filters are set."


@function_tool
def set_bedrooms(ctx: RunContextWrapper[HousingContext], bedrooms: int) -> str:
    """Save bedroom count. Call for '1 bed', '2 bedrooms', 'studio' → use 0 for studio."""
    ctx.context.bedrooms = bedrooms
    if ctx.context.distance_from_campus is None:
        return f"Saved {int(bedrooms)} bedroom(s). Still need max miles from campus."
    if ctx.context.price is None:
        return f"Saved {int(bedrooms)} bedroom(s). Still need max monthly budget."
    return f"Saved {int(bedrooms)} bedroom(s). All three filters are set."


@function_tool
def set_distance_from_campus(
    ctx: RunContextWrapper[HousingContext], distance_from_campus: float
) -> str:
    """Save max miles from campus. Call when they give miles or say '2 miles from campus'."""
    ctx.context.distance_from_campus = distance_from_campus
    if ctx.context.price is None:
        return f"Saved within {distance_from_campus} miles. Still need max monthly budget."
    if ctx.context.bedrooms is None:
        return f"Saved within {distance_from_campus} miles. Still need bedroom count."
    return f"Saved within {distance_from_campus} miles. All three filters are set."


@function_tool
def get_housing_context(ctx: RunContextWrapper[HousingContext]) -> str:
    """Read back whatever budget/bedrooms/distance have been saved so far."""
    return (
        f"Max price: ${ctx.context.price}\n"
        f"Number of bedrooms: {ctx.context.bedrooms}\n"
        f"Distance from campus: {ctx.context.distance_from_campus} miles"
    )


supervisor_agent = Agent[HousingContext](
    name="Supervisor Agent",
    model=ollama_model,
    model_settings=ModelSettings(tool_choice="auto", parallel_tool_calls=False),
    instructions=(
        "You are Hone, a friendly Davis student housing assistant. Talk only to the student.\n"
        "You need three things to search listings: max monthly budget, bedroom count (0 = studio), "
        "and max miles from UC Davis campus.\n"
        "If they want to find a place but have not given numbers yet, welcome them and ask for "
        "those three in plain English. Example tone: "
        "'I can help you find a place in Davis. What is your max monthly budget, "
        "how many bedrooms, and how far from campus in miles?'\n"
        "When they give a number, call the matching save tool, then reply warmly.\n"
        "Never mention tools, function calls, APIs, prompts, or internal steps. "
        "Never say 'no function call' or 'I cannot proceed'. "
        "When all three are saved, confirm the three values and say you will search."
    ),
    tools=[set_budget, set_bedrooms, set_distance_from_campus, get_housing_context],
)
