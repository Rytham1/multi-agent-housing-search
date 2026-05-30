import os
from dotenv import load_dotenv
from tavily import TavilyClient
from agents import Agent, Runner, RunConfig, function_tool, OpenAIChatCompletionsModel
from openai import AsyncOpenAI
import asyncio


load_dotenv()
API_KEY = os.getenv("TAVILY_API_KEY")

tavily_client = TavilyClient(api_key=API_KEY)

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model="llama3.1",
    openai_client=ollama_client,
)

@function_tool
def tavily_search(question: str) -> str:
    """Search the web. Pass the FULL query string, e.g. 
'1506 Manzanita Ln Davis CA have a pool?' — include address AND what to find."""
    print(f"🔍 Search Tool called: {question}")
    response = run_tavily_search(f"{question} Davis CA")
    results = response.get("results", [])
    
    lines = []
    for r in results:
        lines.append(f"Title: {r['title']}\nURL: {r['url']}\n{r['content']}")

    text = "\n\n".join(lines)
    print("\n--- TAVILY RAW ---")
    print(text[:1500])   # first 1500 chars so terminal doesn't explode
    print("--- END TAVILY ---\n")

    return text


def run_tavily_search(query: str) -> dict:
    """Call Tavily and return the raw response."""
    return tavily_client.search(query, max_results=5)

search_agent = Agent(
    name="Search Agent",
    model=ollama_model,
    handoff_description="Use when the user asks about pets, parking, pool, or other details (this does not include price, location, room count, bathroom count).",
    instructions=(
        "You are Agent 3 (The Search Agent). You investigate one property on the web.\n"
        "1. Always call tavily_search with the full address and question.\n"
        "2. Answer only using what the search returns.\n"
        "3. If unclear, say so. Do not guess."
    ),
    tools=[tavily_search],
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