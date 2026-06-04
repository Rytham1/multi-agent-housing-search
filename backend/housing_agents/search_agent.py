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
    """Search the web for a property in Davis, CA only. Pass address and question."""
    query = question.strip()
    lower = query.lower()
    if "davis" not in lower:
        query = f"{query} Davis, CA rental"
    else:
        query = f"{query} Davis, CA rental housing"
    response = tavily_client.search(query, max_results=5)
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
        "You answer questions about Davis, CA student housing using tavily_search.\n"
        "Good for: popular buildings, rents, pets, amenities, comparisons, one address.\n"
        "If the user wants to FIND rentals matching budget and bedrooms, do NOT list Zillow, "
        "Redfin, or other sites. Tell them to share max budget, bedroom count, and miles from "
        "campus so the app can search listings.\n"
        "If the user names another city, say you only cover Davis, CA.\n"
        "Call tavily_search for Davis questions. Keep answers short. Use results only."
    ),
    tools=[tavily_search],
)
