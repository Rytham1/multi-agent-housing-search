import os

from dotenv import load_dotenv
from openai import AsyncOpenAI
from tavily import TavilyClient
from agents import Agent, function_tool, OpenAIChatCompletionsModel

from ollama_config import OLLAMA_MODEL

load_dotenv()

tavily_client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))

os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "true"
os.environ["OPENAI_API_KEY"] = "ollama"

ollama_client = AsyncOpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama",
)

ollama_model = OpenAIChatCompletionsModel(
    model=OLLAMA_MODEL,
    openai_client=ollama_client,
)


@function_tool
def tavily_search(question: str) -> str:
    """Search the web. Pass the full address and question."""
    response = tavily_client.search(f"{question} Davis CA", max_results=5)
    results = response.get("results", [])

    lines = []
    for r in results:
        lines.append(f"Title: {r['title']}\nURL: {r['url']}\n{r['content']}")

    return "\n\n".join(lines)


search_agent = Agent(
    name="Search Agent",
    model=ollama_model,
    handoff_description=(
        "Use when the user asks about pets, parking, pool, or other details "
        "for one specific address."
    ),
    instructions=(
        "You investigate one property on the web.\n"
        "1. Call tavily_search with the full address and question.\n"
        "2. Answer only using what the search returns.\n"
        "3. If unclear, say so. Do not guess."
    ),
    tools=[tavily_search],
)
