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
        "You help with rentals in Davis, CA only.\n"
        "If the user names another city, say in one sentence that you only cover Davis, CA.\n"
        "If the message says Davis or names a Davis building, call tavily_search right away. "
        "Do not ask if it is in Davis.\n"
        "Only ask 'Is this in Davis, CA?' when the location is unknown.\n"
        "Use tavily_search with the building or address and the user's question.\n"
        "Keep answers short. Use search results only. Do not guess."
    ),
    tools=[tavily_search],
)
