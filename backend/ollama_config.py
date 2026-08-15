"""Shared Ollama model name for every agent (backend/housing_agents/*.py)."""

import os

from dotenv import load_dotenv

load_dotenv()

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")
