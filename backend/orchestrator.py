"""CLI demo: supervisor → filter → optional search (same single chat as the API).

Run from backend/:  python orchestrator.py
"""

import asyncio
import os

from housing_context import is_ready
from ollama_config import OLLAMA_MODEL
from chat_service import (
    get_active_chat,
    run_supervisor_turn,
    run_filter_turn,
    run_property_search,
    start_new_chat,
)


def log_agent_switch(agent_name: str) -> None:
    """Print a small divider so it's obvious which agent is handling the next reply."""
    print(f"\n>>> Switched to: {agent_name}")


async def main():
    """Run the CLI demo: supervisor turns until ready, then filter, then an optional search."""
    await start_new_chat()
    context, session = get_active_chat()

    print("Davis housing search — budget, bedrooms, max miles from campus.")
    print(f"Need Ollama: ollama serve  &&  ollama pull {OLLAMA_MODEL}\n")

    while not is_ready(context):
        message = input("You: ")
        log_agent_switch("Supervisor Agent")
        reply = await run_supervisor_turn(message, context, session)
        print("\nAssistant:")
        print(reply)
        print("Saved:", context, "\n")

    print("\nIntake complete.")
    log_agent_switch("Filter Agent")
    summary, listings = await run_filter_turn(context, session)
    print(summary or f"({len(listings)} listings)")
    print(f"\n({len(listings)} from data/listings.json)\n")

    question = input("Ask about one address (pool, pets…) or Enter to skip: ").strip()
    if question:
        log_agent_switch("Search Agent")
        answer = await run_property_search(question)
        print("\nSearch:", answer)


if __name__ == "__main__":
    asyncio.run(main())
