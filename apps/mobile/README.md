# Cal for iPhone

Expo (SDK 58) app with Today, Calendar, Inbox and Me tabs, plus the mascot
button that opens Ask Cal. It talks to the FastAPI backend in `../../backend`.

## Run it

1. Apply `supabase/migrations/202612180001_unified_store.sql` to your Supabase
   project (SQL editor or `supabase db push`).
2. Start the backend from the project root:
   `.venv/bin/python -m uvicorn chatbot:app --app-dir backend --host 0.0.0.0 --port 8000 --reload`
3. Copy `.env.example` to `.env` here and fill it in. On a real iPhone,
   `EXPO_PUBLIC_API_URL` must be your Mac's LAN address (for example
   `http://192.168.1.20:8000`), not `localhost`.
4. `npm install`, then `npx expo start` and open it in Expo Go.

Expo Go is enough for sign-in, Today, Calendar, Inbox, tasks and Ask Cal.

## Connecting Google from the app

Google's iOS sign-in returns to the app through a URL scheme, which Expo Go
can't register, so this part needs a development build:

1. Google Cloud console > APIs & Services > Credentials > Create OAuth client
   ID > **iOS**. Use the bundle id from `app.config.ts` (`IOS_BUNDLE_ID`, or
   change the default to one you own).
2. Put the client id in `EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID` here and in
   `GOOGLE_IOS_CLIENT_ID` in the root `.env` (and on Render).
3. `npx expo run:ios` (needs Xcode), or `npx eas-cli@latest build --profile development --platform ios`.

While the OAuth consent screen is in Testing, add each Google account you
connect as a test user.

## Checks

`npm run typecheck` and `npx expo lint`.
