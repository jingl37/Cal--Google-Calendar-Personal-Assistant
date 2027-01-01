# Lately

Lately brings your personal, work, and school calendars together in one place. With Nico, its AI assistant, you can find time for meetings, schedule events, manage tasks, and stay on top of your day just by asking.

![Home, to-do and calendar tabs in Lately, shown with sample data](docs/images/app-tabs.png)

## What it does

Instead of clicking through menus to manage your schedule, you can tell Nico what you need in plain language. Ask it to find an open hour, schedule lunch with a friend, move a meeting, or add a task. Nico figures out what needs to happen and takes action.

<img src="docs/images/chat-undo.png" width="320" alt="Nico confirms a coffee on Monday at 2:00 with an Undo button, shown with sample data">

- See all your calendars in one agenda.
- Keep Lately in sync both ways with Google Calendar and Apple Calendar. When an event changes in one of them, Lately shows you what moved, and you keep the change or put it back.
- Add or edit events by hand, make them repeat, or keep them in Lately and off Google.
- Hold a button and talk to Nico instead of typing.
- Send Nico a photo or PDF, such as a flyer or a syllabus. Nico lists the classes, events and deadlines it finds and asks before adding them. There is also a class schedule import where you check and edit each class first.
- Turn messages into plans. Share a text or screenshot from your phone, forward an email, connect Gmail, or use the bot for Discord, Slack and GroupMe.
- Block time for to-dos. Say how long something takes and Lately reserves time before it's due, splitting long work into sessions. If the deadline is close, Lately asks first.
- Get alerts for clashes and deadlines while the app is closed. Everything else waits for one morning brief and an evening check-in, and alerts wait until your quiet hours end.
- Get plans for your free time, based on your open slots, habits, interests, the weather and what's on nearby.
- Let Nico draft messages to other people. Nothing goes out until you tap Send.
- See what Nico remembers about you, and make it forget any of it.

Nico's mood follows your day. It sleeps during your quiet hours, gets ready before an event, stays quiet while you're in one, and celebrates when your to-dos are done.

## How it works

```mermaid
flowchart LR
    App["Expo app<br/>iPhone and web"] --> API["FastAPI backend"]
    App --> Auth["Supabase Auth"]
    API --> DB["Supabase Postgres"]
    API --> Google["Google Calendar API"]
    API --> Muse["Meta Muse model"]
```

| Part | Built with |
| --- | --- |
| App | Expo, React Native, TypeScript |
| Backend | Python, FastAPI |
| Database and sign-in | Supabase (Postgres, Auth) |
| Assistant | Meta Muse, called through the OpenAI SDK |
| Calendars | Google Calendar API, Apple EventKit |

A few decisions shaped the code:

- The model never writes to a calendar directly. It calls Python functions, and adding or moving a timed event first checks for overlaps, to-dos set for the same time and short gaps between locations ([`guardrails.py`](backend/guardrails.py)).
- Changes are saved to an action log with a before and after copy, so you can undo what Nico did. That is why Nico can act on a clear request without asking "are you sure?" ([`store.py`](backend/store.py)).
- Conflicts, deadline warnings and Nico's moods come from ordinary code with no AI call, which keeps them predictable and cheap ([`proactive.py`](backend/proactive.py)).
- Lately keeps its own copy of your Google events and asks Google only for what changed since the last look. Lately recognizes its own edits, so it doesn't ask you about them ([`sync.py`](backend/sync.py)).
- If the main model is overloaded, the request is retried and then sent to a lighter one. Only the model call repeats, so an event can't be added twice by a retry ([`llm.py`](backend/llm.py)).

## Privacy

Calendars are personal, so each user's rows are protected by Postgres row-level security, and Google tokens are encrypted before they are stored. Lately's database holds a copy of your Google events, and of Apple Calendar events if you turn that on, so Nico can plan around them. Chat messages, attached files, voice clips from the phone and the calendar details Nico needs are sent to Meta's API to get an answer. Lately doesn't store the voice clips.

Keys live in `.env` files that Git ignores. The `.env.example` files list the settings with placeholder values.

## Run it locally

You need Python, Node.js, a Supabase project, a Meta Model API key and a Google OAuth client.

1. Run the SQL files in `supabase/migrations` on your Supabase project, in filename order.
2. Copy `.env.example` to `.env` and fill it in. Do the same in `apps/mobile`.
3. Start the backend from the project root:

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r backend/requirements-dev.txt
   .venv/bin/python -m uvicorn chatbot:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
   ```

4. In a second terminal, start the app:

   ```bash
   cd apps/mobile
   npm install
   npx expo start
   ```

Press `w` for the website, or scan the QR code with Expo Go on a phone on the same Wi-Fi. Connecting more Google accounts from inside the iPhone app needs a development build, because Expo Go can't handle Google's return link. Push alerts need one too.

The backend tests use stand-ins for Supabase, Google and the model, so they need no keys:

```bash
cd backend
../.venv/bin/python -m pytest
```

## Project layout

```
apps/mobile/   the app (iPhone and web)
backend/       API, assistant and calendar code
supabase/      database migrations
frontend/      the first web version, being replaced by apps/mobile
render.yaml    backend hosting config, with no keys in it
```
