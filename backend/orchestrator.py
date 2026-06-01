"""Supervisor → filter → optional search. One run = fresh start.

Run from backend/:  python orchestrator.py
"""

import asyncio
import os

os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "true"
os.environ["OPENAI_API_KEY"] = "ollama"

from agents import Runner, RunConfig
from agents.memory import SQLiteSession

from housing_context import HousingContext, is_ready
from listings import search_listings
from housing_agents.supervisor_agent import supervisor_agent
from housing_agents.search_agent import search_agent


def log_agent_switch(agent_name: str) -> None:
    print(f"\n>>> Switched to: {agent_name}")


def format_listings(listings: list) -> str:
    """Plain summary from real JSON results (no LLM)."""
    if not listings:
        return "No listings matched. Try a higher budget or more miles from campus."

    lines = []
    for home in listings[:5]:
        lines.append(
            f"- {home.get('address')} | ${home.get('priceMin')}/mo | "
            f"{home.get('bedroomsMin')} bed | {home.get('distanceMiles')} mi"
        )
    text = f"Found {len(listings)} listings:\n" + "\n".join(lines)
    if len(listings) > 5:
        text += f"\n...and {len(listings) - 5} more."
    return text


def _context_snapshot(context: HousingContext) -> tuple:
    return (context.price, context.bedrooms, context.distance_from_campus)


async def run_intake_turn(message: str, context: HousingContext, session) -> str:
    log_agent_switch(supervisor_agent.name)
    before = _context_snapshot(context)

    result = await Runner.run(
        supervisor_agent,
        message,
        context=context,
        session=session,
        run_config=RunConfig(tracing_disabled=True),
    )

    after = _context_snapshot(context)
    if before != after:
        print("(tools ran — context updated)")
    else:
        print(
            "(warning: context unchanged — the model may have printed a tool call as text "
            "instead of using it. Try again or: ollama pull llama3.1)"
        )

    return result.final_output or "(no reply from model)"


def run_filter(context: HousingContext) -> tuple[str, list]:
    """Filter step = search listings.json (filter agent uses the same tool)."""
    log_agent_switch("Filter Agent")
    listings = search_listings(
        context.price, context.bedrooms, context.distance_from_campus
    )
    context.matched_listings = listings
    return format_listings(listings), listings


async def run_search(question: str) -> str:
    log_agent_switch(search_agent.name)
    result = await Runner.run(
        search_agent,
        question,
        run_config=RunConfig(tracing_disabled=True),
    )
    return result.final_output


async def main():
    context = HousingContext()
    session = SQLiteSession("davis-housing-chat")

    print("Davis housing search — budget, bedrooms, max miles from campus.")
    print("Need Ollama: ollama serve  &&  ollama pull llama3.1\n")

    while not is_ready(context):
        message = input("You: ")
        reply = await run_intake_turn(message, context, session)
        print("\nAssistant (final reply after tools):")
        print(reply)
        print("Saved:", context, "\n")

    print("\nIntake complete.")
    summary, listings = run_filter(context)
    print(summary)
    print(f"\n({len(listings)} from data/listings.json)\n")

    question = input("Ask about one address (pool, pets…) or Enter to skip: ").strip()
    if question:
        answer = await run_search(question)
        print("\nSearch:", answer)


if __name__ == "__main__":
    asyncio.run(main())
