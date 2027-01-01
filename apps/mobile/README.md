# Lately for iPhone

Expo (SDK 58) app in the "fresh greens, yellow Nico" design: Chat (Nico's
home), To-do, Calendar and Me tabs, a full-screen chat with Nico, and an
Inbox sheet. It talks to the FastAPI backend in `../../backend`.

Nico lives in `src/components/nico`: three sprite sheets in `assets/nico`
(gaze, expressions, tap reaction) and a small "brain" that picks the pose.
Home asks `/api/home` every minute for Nico's mood (asleep in quiet hours,
ready before an event, quiet during one, happy when every to-do is done).

## Run it

1. Apply `supabase/migrations/202612180001_unified_store.sql` and then
   `202612200001_dado_settings.sql` to your Supabase project (SQL editor or
   `supabase db push`).
2. Start the backend from the project root:
   `.venv/bin/python -m uvicorn chatbot:app --app-dir backend --host 0.0.0.0 --port 8000 --reload`
3. Copy `.env.example` to `.env` here and fill it in. On a real iPhone,
   `EXPO_PUBLIC_API_URL` must be your Mac's LAN address (for example
   `http://192.168.1.20:8000`), not `localhost`.
4. `npm install`, then `npx expo start` and open it in Expo Go.

Expo Go is enough for sign-in, Home, To-do, Calendar, Inbox and the chat.

## Sign-in

There is one sign-in screen for new and returning people: Apple, Google, or a
6-digit code sent to a phone number or email. In Supabase (Authentication):

- Email: in Email Templates, add `{{ .Token }}` to both "Magic Link" and
  "Confirm signup" so the email carries the code.
- Phone: turn on the Phone provider with an SMS service such as Twilio.
- Apple: turn on the Apple provider and add `host.exp.Exponent` (Expo Go)
  and your bundle id as client ids.
- Redirect URLs: `exp://**` and `cal://auth-callback` (for Google).

## Connecting Google from the app

Google's iOS sign-in returns to the app through a URL scheme, which Expo Go
can't register, so this part needs a development build:

1. Google Cloud console > APIs & Services > Credentials > Create OAuth client
   ID > **iOS**. Use the bundle id from `app.config.ts` (`IOS_BUNDLE_ID`, or
   change the default to one you own).
2. Put the client id in `EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID` here and in
   `GOOGLE_IOS_CLIENT_ID` in the root `.env` (and on Render).
3. `npx expo run:ios` (needs Xcode), or `npx eas-cli@latest build --profile development --platform ios`.

On the website, Connect Google uses the web OAuth client instead. Add the
site's address plus `/google-callback` to that client's authorized redirect
URIs, such as `http://localhost:8081/google-callback` in development.

While the OAuth consent screen is in Testing, add each Google account you
connect as a test user.

## Put the website online

`vercel.json` holds the build settings for Vercel. In the Vercel project:

1. Set Root Directory to `apps/mobile`.
2. Add `EXPO_PUBLIC_API_URL` (the backend's https address), `EXPO_PUBLIC_SUPABASE_URL`
   and `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. They end up in the page, so
   never add a secret key there.

Then allow the site's address in three places:

- Backend: set `FRONTEND_URL` to it.
- Supabase redirect URLs: the address plus `/auth-callback`.
- Google web OAuth client redirect URIs: the address plus `/google-callback`.

## Alerts while the app is closed

Push notifications don't work in Expo Go. They need:

1. An Expo project id: run `npx eas-cli@latest init`, then put the id in
   `EXPO_PUBLIC_EAS_PROJECT_ID`.
2. A development build on a real phone, with push credentials from a paid Apple
   Developer account (`npx eas-cli@latest build --profile development --platform ios`).
3. A backend that never sleeps, with `ALERTS_ENABLED=true`. Turn it on in one
   server only, or every alert arrives twice.

Without these, the phone still schedules its own local reminders.

## Checks

`npm run typecheck` and `npx expo lint`.
