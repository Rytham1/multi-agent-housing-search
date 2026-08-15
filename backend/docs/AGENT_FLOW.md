# Multi-agent flow (beginner guide)

This backend helps Davis students find housing with **three agents** and one shared notebook (`HousingContext`).

## The three agents

| Agent | File | Job |
| ----- | ---- | --- |
| **Supervisor** | `housing_agents/supervisor_agent.py` | Chat with the student. Save **budget**, **bedrooms**, and **max miles from campus** using tools. |
| **Filter** | `housing_agents/filter_agent.py` | When all three are saved, search `data/listings.json` and return matches. |
| **Search** | `housing_agents/search_agent.py` | Optional later step: web search about one address (pets, pool, etc.). Needs `TAVILY_API_KEY`. |

## How they share state

```
Student message
      │
      ▼
┌─────────────────┐     writes price, bedrooms, distance
│ Supervisor Agent│ ───────────────────────────────► HousingContext
└─────────────────┘
      │  (when all 3 fields are set)
      ▼
┌─────────────────┐     reads context, fills matched_listings
│  Filter Agent   │ ───────────────────────────────► HousingContext
└─────────────────┘
      │
      ▼
  listings[]  →  frontend cards
```

- **`HousingContext`** (`housing_context.py`) — the shared notebook.
- **`is_ready(context)`** — `True` when budget + bedrooms + distance are all set.
- **`SQLiteSession`** — stores the **conversation** (what was said), partitioned by session id inside `agent_chat.db`. The three numbers live in `chat_context.json`, a dict keyed by session id.

## One chat per visitor (per session id)

Each browser tab gets its own chat. The frontend generates a random id per tab
(`sessionStorage`, see `frontend/src/api/client.js`) and sends it as the
**`X-Session-Id`** header on every `/api/chat/*` request; the backend
(`backend/chat_service.py`) keeps a separate `HousingContext`, conversation
history, and transcript per session id, so two visitors chatting at the same
time don't see or overwrite each other's progress. If a request arrives with
no header (curl, tests), it falls back to one shared `"default"` session.

Starting a new chat **deletes only that session's** history:

- Call **`POST /api/chat/new`**, or send **`"new_chat": true`** on the first message of a new search.
- The frontend “New chat” button should use one of those before the first message.

## Intake complete → slide the results panel

The frontend waits for **`complete: true`** (alias **`intake_complete`**) before sliding in listing cards.

That flag is set when:

```python
context.price is not None
context.bedrooms is not None
context.distance_from_campus is not None
```

The API also returns **`collected`** in the shape the React app already uses:

```json
{
  "budget": 2000,
  "bedrooms": 2,
  "distance": 3
}
```

## HTTP API (for the frontend teammate)

### `POST /api/chat/search-intake`

One turn of chat.

**Request:**

```json
{
  "message": "2 bedroom under 1500, within 3 miles",
  "new_chat": false
}
```

Set `"new_chat": true` on the first message when the user clicks **New chat** (wipes the previous thread).

**Response:**

```json
{
  "assistant": "Got it — …",
  "collected": { "budget": 1650, "bedrooms": 2, "distance": 3 },
  "complete": true,
  "intake_complete": true,
  "listings": [ /* ListingCard shape */ ],
  "messages": [
    { "role": "user", "text": "..." },
    { "role": "assistant", "text": "..." }
  ],
  "agent": "supervisor"
}
```

**Frontend tips:**

1. On **New chat**: `POST /api/chat/new` (or `new_chat: true` on the first message), then clear local React state.
2. Use `complete` to show the results panel (already wired in `Home.jsx`).
3. Optionally use `messages` from the API instead of only local state.
4. On page refresh: `GET /api/chat/session` (there is only one active chat).

### `POST /api/chat/new`

Clears conversation + intake fields. Call when the user starts over.

### `GET /api/chat/session`

Returns `collected`, `complete`, `listings`, and `messages` for the current chat.

### `POST /api/chat/property-search`

After results are shown, ask about one listing:

```json
{ "question": "Does 123 Main St allow pets?" }
```

## Run locally

**API (frontend):**

```bash
cd backend
uvicorn main:app --reload --port 5050
```

**CLI (test agents in the terminal):**

```bash
cd backend
python orchestrator.py
```

**Ollama (required for real agents):**

```bash
ollama serve
ollama pull llama3.1
```

If Ollama is not running, `search-intake` still works using regex parsing (`adapter.intake_step`) and sets `warning` in the response.

## Suggested work split

| Who | Task |
| --- | ---- |
| **Backend (you)** | Agents, `HousingContext`, sessions, API shape above |
| **Frontend** | `new_chat` / `POST /api/chat/new`, read `complete` + `listings` + `messages` |
| **Later** | Speed, handoffs, better prompts, Search agent in the UI |

## Files to know

| File | Purpose |
| ---- | ------- |
| `chat_service.py` | Sessions + wires agents to HTTP |
| `main.py` | FastAPI routes |
| `orchestrator.py` | Terminal demo (same logic as API) |
| `adapter.py` | Regex intake fallback + listing helpers |
| `listings.py` | Load/filter `data/listings.json` |
