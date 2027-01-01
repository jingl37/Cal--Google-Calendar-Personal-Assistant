# Lately backend

FastAPI app. `chatbot.py` is the entry point (`uvicorn chatbot:app`); each
area of the API lives in `routes/`.

| Module | What it does |
| --- | --- |
| `accounts.py` | Connected Google accounts, encrypted tokens, calendar lists |
| `calendar_assist.py` | Google Calendar reads/writes across every account; the agent's tools |
| `store.py` | Lately's own tasks, events, inbox and the action log behind Undo |
| `proactive.py` | Plain rules for the morning brief, conflicts and deadlines at risk |
| `guardrails.py` | Conflict and preference checks before a write |
| `schedule_import.py` | Class-schedule image/PDF to weekly classes |
| `llm.py` | Meta Muse client (OpenAI-compatible), retry/fallback and the agent's tool loop |

From the project root, start the API server with:

```bash
.venv/bin/python -m uvicorn chatbot:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

Then start the web frontend (`cd frontend && npm run dev`) or the iPhone app
(see `apps/mobile/README.md`).

Run the tests from `backend/`: `python -m pytest`. They use in-memory fakes
for Supabase and Google, so they need no keys or network.

Before deploying this version, apply
`supabase/migrations/202612180001_unified_store.sql`. It copies each existing
Google connection into the new `calendar_accounts` table, so nobody has to
reconnect.
