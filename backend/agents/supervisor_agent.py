import os
from dotenv import load_dotenv
from agents import Agent, Runner, RunConfig, function_tool, OpenAIChatCompletionsModel
from openai import AsyncOpenAI
import asyncio

from dataclasses import dataclass
from agents.run_context import RunContextWrapper
from agents.memory import SQLiteSession

session = SQLiteSession("davis-housing-chat")  # in-memory unless you pass a file path

# load_dotenv()
# CONSIDER ADDING SESSIONS FOR MEMORY PERSISTENCE (DONE)
# ADD caching, for houses we've alredy looked at with search, imagine we do search for pool, save the result in the listings.json (in our data), so we dont have to websearch again and cna get faster results 
# Perform data loading evrey week, so we only hit rentcast api once a week
# Help find contact informaitn for the owner/manager of the house or share website detials for the house.

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model="llama3.1",
    openai_client=ollama_client,
)

@dataclass
class HousingContext:
    price: int | None = None
    bedrooms: int | None = None
    distance_from_campus: int | None = None


@function_tool
def set_budget(ctx: RunContextWrapper[HousingContext], max_price: int) -> str:
    """Save the student's max monthly rent in dollars."""
    ctx.context.price = int(max_price * 1.1)
    if ctx.context.bedrooms is None:
        return "Budget saved. Ask the student: How many bedrooms do you need?"
    if ctx.context.distance_from_campus is None:
        return "Budget saved. Ask the student: How far from campus (miles)?"
    return "Budget saved. Great, I have everything I need to search."


@function_tool
def set_bedrooms(ctx: RunContextWrapper[HousingContext], bedrooms: int) -> str:
    """Save the number of bedrooms the student is looking for."""
    ctx.context.bedrooms = bedrooms
    if ctx.context.distance_from_campus is None:
        return "Number of bedrooms saved. Ask the student: How far from campus (miles)?"
    if ctx.context.price is None:
        return "Number of bedrooms saved. Ask the student: What is your max monthly budget (in dollars)?"
    return "Number of bedrooms saved. Great, I have everything I need to search."


@function_tool
def set_distance_from_campus(ctx: RunContextWrapper[HousingContext], distance_from_campus: float) -> str:
    # THEY CAN GIVE A TIME, IF THEY DO, ASK THEM ARE THEY BIKING, WALKING, DRIVING, ETC.?? and convert to miles accordingly.

    """Save the distance from campus the student is willing to live."""
    ctx.context.distance_from_campus = distance_from_campus
    if ctx.context.price is None:
        return "Distance from campus saved. Ask the student: What is your max monthly budget (in dollars)?"
    if ctx.context.bedrooms is None:
        return "Distance from campus saved. Ask the student: How many bedrooms do you need?"
    return "Distance from campus saved. Great, I have everything I need to search."


@function_tool
def get_housing_context(ctx: RunContextWrapper[HousingContext]) -> str:
    """Get the housing context."""
    return f"Max price: ${ctx.context.price}\nNumber of bedrooms: {ctx.context.bedrooms}\nDistance from campus: {ctx.context.distance_from_campus} miles"


supervisor_agent = Agent[HousingContext](
    name="Supervisor Agent",
    model=ollama_model,
    instructions=(
        "EVERY turn, your FIRST action must be call get_housing_context. Then: - If the student's message contains a number or answer, call the matching tool (budget → set_budget, bedrooms → set_bedrooms, miles → set_distance_from_campus). - If a bare number could mean miles OR dollars, use get_housing_context: if distance is missing and they were just asked about miles, use set_distance_from_campus. - After saving, ask for ONE still-missing field (any order is OK). \n"
        "You collect 3 things: budget, bedrooms, max miles from campus.\n"
        "After each tool call, your reply MUST ask for the NEXT missing item:\n"
        "- Missing bedrooms → ask: How many bedrooms do you need?\n"
        "- Missing distance → ask: How far from campus are you willing to live (in miles)?\n"
        "- All three saved → say: Great, I have everything I need to search.\n"
        "Never end with 'what else can I help with?' until all three are saved.\n"
        "Always end your message with a direct question if something is still missing.\n"
        "In the end, confirm with the student with what you have collected and ask to proceed with the search."
    ),
    tools=[set_budget, set_bedrooms, set_distance_from_campus, get_housing_context],
)


def is_ready(ctx: HousingContext) -> bool:
    return (
        ctx.price is not None
        and ctx.bedrooms is not None
        and ctx.distance_from_campus is not None
    )


async def main():
    housing_context = HousingContext()

    while not is_ready(housing_context):
        user_message = input("Student: ")
        result = await Runner.run(
            supervisor_agent,
            user_message, 
            context=housing_context,
            session=session,
            run_config=RunConfig(tracing_disabled=True),
        )

        print("\n--- RESPONSE ---")
        print(result.final_output)
        print("\n--- CONTEXT SO FAR ---")
        print(housing_context)  
    
    print("\n✅ Ready to search listings!")
    print(housing_context)

if __name__ == "__main__":
    asyncio.run(main())