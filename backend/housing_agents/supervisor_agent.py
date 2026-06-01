import os

from dotenv import load_dotenv
from openai import AsyncOpenAI
from agents import Agent, function_tool, OpenAIChatCompletionsModel
from agents.model_settings import ModelSettings
from agents.run_context import RunContextWrapper

from housing_context import HousingContext

load_dotenv()

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model="llama3.1",
    openai_client=ollama_client,
)


@function_tool
def set_budget(ctx: RunContextWrapper[HousingContext], max_price: int) -> str:
    """Save max monthly rent in dollars. Call when they mention budget, rent, price, or phrases like 'under 1000' or '$1300' — pass the number only (1000, not 1000/mo text)."""
    ctx.context.price = int(max_price * 1.1)
    if ctx.context.bedrooms is None:
        return "Budget saved. Ask the student: How many bedrooms do you need?"
    if ctx.context.distance_from_campus is None:
        return "Budget saved. Ask the student: How far from campus (miles)?"
    return "Budget saved. Great, I have everything I need to search."


@function_tool
def set_bedrooms(ctx: RunContextWrapper[HousingContext], bedrooms: int) -> str:
    """Save bedroom count. Call for '1 bed', '2 bedrooms', 'studio' → use 0 for studio."""
    ctx.context.bedrooms = bedrooms
    if ctx.context.distance_from_campus is None:
        return "Number of bedrooms saved. Ask the student: How far from campus (miles)?"
    if ctx.context.price is None:
        return "Number of bedrooms saved. Ask the student: What is your max monthly budget (in dollars)?"
    return "Number of bedrooms saved. Great, I have everything I need to search."


@function_tool
def set_distance_from_campus(
    ctx: RunContextWrapper[HousingContext], distance_from_campus: float
) -> str:
    """Save max miles from campus. Call when they give miles or say '2 miles from campus'."""
    ctx.context.distance_from_campus = distance_from_campus
    if ctx.context.price is None:
        return "Distance from campus saved. Ask the student: What is your max monthly budget (in dollars)?"
    if ctx.context.bedrooms is None:
        return "Distance from campus saved. Ask the student: How many bedrooms do you need?"
    return "Distance from campus saved. Great, I have everything I need to search."


@function_tool
def get_housing_context(ctx: RunContextWrapper[HousingContext]) -> str:
    """Get the housing context."""
    return (
        f"Max price: ${ctx.context.price}\n"
        f"Number of bedrooms: {ctx.context.bedrooms}\n"
        f"Distance from campus: {ctx.context.distance_from_campus} miles"
    )


supervisor_agent = Agent[HousingContext](
    name="Supervisor Agent",
    model=ollama_model,
    model_settings=ModelSettings(tool_choice="required", parallel_tool_calls=False),
    instructions=(
        "You are the intake agent. Use the tool API to call functions — never print JSON or {\"name\": ...} in your reply.\n"
        "Every turn: (1) call get_housing_context, (2) if the latest message has info, call the right save tool.\n"
        "Examples:\n"
        "- 'under 1000' or '$1300/mo' → set_budget(max_price=1000 or 1300)\n"
        "- '1 bedroom' → set_bedrooms(1)\n"
        "- '2 miles' → set_distance_from_campus(2)\n"
        "If a bare number could be dollars or miles, use get_housing_context to see what is still missing.\n"
        "After each save tool, ask for ONE missing field: bedrooms, miles, or budget.\n"
        "When all three are saved, confirm the three values and say you are ready to search."
    ),
    tools=[set_budget, set_bedrooms, set_distance_from_campus, get_housing_context],
)
