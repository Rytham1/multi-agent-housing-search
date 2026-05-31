import os
from dotenv import load_dotenv
from agents import Agent, Runner, RunConfig, function_tool, OpenAIChatCompletionsModel
from openai import AsyncOpenAI
import asyncio

from dataclasses import dataclass
from agents.run_context import RunContextWrapper

# load_dotenv()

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
    return f"Saved max rent: ${int(max_price * 1.1)}"


supervisor_agent = Agent[HousingContext](
    name="Supervisor Agent",
    model=ollama_model,
    instructions=(
        "You help UC Davis students with housing questions.\n"
        "Be friendly and brief.\n"
        "If they ask about a specific property detail (pool, pets, parking), say you will connect them to the search specialist (coming soon).\n"
        "When the student gives a max monthly budget, call set_budget with the number they said.\n"
        "For now, answer simple questions yourself.\n"
        "If they ask about a specific property, say you will connect them to the search specialist (coming soon)."
    ),
    tools=[set_budget],
)


async def main():
    housing_context = HousingContext()
    user_message = input("Student: ")

    result = await Runner.run(
        supervisor_agent,
        user_message, 
        context=housing_context,
        run_config=RunConfig(tracing_disabled=True),
    )
    
    print("\n--- FINAL OUTPUT ---")
    print(result.final_output)
    print("Context:", housing_context)
    print("Max price (with buffer):", housing_context.price)

if __name__ == "__main__":
    asyncio.run(main())