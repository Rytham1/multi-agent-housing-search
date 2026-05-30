import os
from dotenv import load_dotenv
from tavily import TavilyClient
from agents import Agent, Runner, RunConfig, function_tool, OpenAIChatCompletionsModel
from openai import AsyncOpenAI
import asyncio

# load_dotenv()

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model="llama3.1",
    openai_client=ollama_client,
)

search_agent = Agent(
    name="Supervisor Agent",
    model=ollama_model,
    handoff_description="",
    instructions=(
        "You help UC Davis students with housing questions.\n"
        "Be friendly and brief.\n"
        "If they ask about a specific property detail (pool, pets, parking), say you will connect them to the search specialist (coming soon).\n"
        "For now, answer simple questions yourself.\n"
        "If they ask about a specific property, say you will connect them to the search specialist (coming soon).")
)


async def main():
    result = await Runner.run(
        search_agent,
        "Does 1506 Manzanita Ln, Davis, CA 95618 have a pool?",
        run_config=RunConfig(tracing_disabled=True),
    )
    print("\n--- SEARCH REPORT ---")
    print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())