-- Phase 0: one store for every account, calendar, event, task and agent action.
--
-- Safe to run on the live project: it only adds tables and copies each
-- existing Google connection into calendar_accounts. The old
-- google_connections table is left in place until the new backend has run in
-- production for a while; a later migration drops it.

-- ---------------------------------------------------------------------------
-- Types
-- ---------------------------------------------------------------------------

create type public.account_provider as enum ('google', 'apple');
-- Where an item came from, so every event can show its receipt.
create type public.item_origin as enum (
  'manual', 'agent', 'schedule', 'syllabus', 'message', 'email', 'sync', 'block'
);
create type public.task_status as enum ('open', 'done', 'dropped');
create type public.inbox_kind as enum (
  'proposed_event',   -- caught from a share, email or import; accept to add
  'proposed_task',
  'outside_change',   -- an event changed in Google/Apple; accept to update Cal
  'deadline_risk',    -- a committed task is at risk; accept to block time
  'conflict'          -- a new double booking
);
create type public.inbox_status as enum ('pending', 'accepted', 'dismissed');

-- ---------------------------------------------------------------------------
-- Accounts and calendars
-- ---------------------------------------------------------------------------

-- One row per connected outside account. A user can link several Google
-- accounts (personal, work, club) and, from the iPhone app, Apple Calendar.
create table public.calendar_accounts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  provider public.account_provider not null,
  account_email text not null default '',
  label text not null default '',
  color text not null default '#7C6CF2',
  status text not null default 'active' check (status in ('active', 'needs_reconnect')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, provider, account_email)
);

-- OAuth secrets live apart from the account row so the app can read its
-- accounts without ever being able to read a token. Backend-only.
create table public.calendar_account_secrets (
  account_id uuid primary key references public.calendar_accounts(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  encrypted_access_token text,
  encrypted_refresh_token text,
  token_expiry timestamptz,
  scopes text[] not null default '{}',
  -- Tokens minted for the iPhone client must be refreshed with that client id.
  oauth_client_id text,
  updated_at timestamptz not null default now()
);

-- Every calendar Cal knows about. account_id is null for Cal's own calendar,
-- which holds Cal-only events.
create table public.calendars (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  account_id uuid references public.calendar_accounts(id) on delete cascade,
  external_id text not null,
  name text not null default '',
  color text not null default '#7C6CF2',
  -- Google reports owner, writer, reader or freeBusyReader.
  access_role text not null default 'owner'
    check (access_role in ('owner', 'writer', 'reader', 'freeBusyReader')),
  writable boolean generated always as (access_role in ('owner', 'writer')) stored,
  visible boolean not null default true,
  is_default boolean not null default false,
  -- Filled in by the sync engine (next milestone).
  sync_token text,
  watch_channel_id text,
  watch_resource_id text,
  watch_expires_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create unique index calendars_account_external_idx
  on public.calendars (account_id, external_id) where account_id is not null;
create unique index calendars_one_cal_calendar_idx
  on public.calendars (user_id) where account_id is null;
create unique index calendars_one_default_idx
  on public.calendars (user_id) where is_default;

-- ---------------------------------------------------------------------------
-- Events, tasks, inbox
-- ---------------------------------------------------------------------------

create table public.events (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  calendar_id uuid not null references public.calendars(id) on delete cascade,
  -- The provider's event id; null for Cal-only events.
  external_id text,
  -- Copies of one real event on several calendars share a link_group.
  link_group uuid,
  title text not null default 'Untitled event',
  description text not null default '',
  location text not null default '',
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  all_day boolean not null default false,
  timezone text not null default 'UTC',
  recurrence text[],
  status text not null default 'confirmed' check (status in ('confirmed', 'tentative', 'cancelled')),
  origin public.item_origin not null default 'manual',
  origin_note text not null default '',
  etag text,
  external_updated_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (ends_at >= starts_at)
);

create unique index events_calendar_external_idx
  on public.events (calendar_id, external_id) where external_id is not null;
create index events_user_start_idx on public.events (user_id, starts_at);
create index events_link_group_idx on public.events (link_group) where link_group is not null;

create table public.tasks (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  title text not null,
  notes text not null default '',
  due_at timestamptz,
  estimate_minutes integer check (estimate_minutes is null or estimate_minutes > 0),
  status public.task_status not null default 'open',
  -- Committed tasks get time blocked automatically; others only when asked.
  committed boolean not null default false,
  remind_at timestamptz,
  completed_at timestamptz,
  rolled_over_count integer not null default 0,
  origin public.item_origin not null default 'manual',
  origin_note text not null default '',
  block_event_id uuid references public.events(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index tasks_user_status_due_idx on public.tasks (user_id, status, due_at);

create table public.inbox_items (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  kind public.inbox_kind not null,
  status public.inbox_status not null default 'pending',
  title text not null default '',
  body text not null default '',
  payload jsonb not null default '{}'::jsonb,
  event_id uuid references public.events(id) on delete cascade,
  task_id uuid references public.tasks(id) on delete cascade,
  created_at timestamptz not null default now(),
  resolved_at timestamptz
);

create index inbox_user_pending_idx on public.inbox_items (user_id, created_at desc) where status = 'pending';

-- ---------------------------------------------------------------------------
-- Action log (Undo) and push tokens
-- ---------------------------------------------------------------------------

-- Every write by the user or the agent, with enough state to reverse it.
create table public.action_log (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  actor text not null check (actor in ('user', 'agent', 'sync')),
  action text not null check (action in ('create', 'update', 'delete')),
  -- 'task', 'event' (Cal store) or 'google_event' (written straight to Google).
  target_type text not null,
  target_id text not null,
  -- For google_event: {"account_id": ..., "calendar_id": ...}.
  target_ref jsonb not null default '{}'::jsonb,
  summary text not null default '',
  before jsonb,
  after jsonb,
  created_at timestamptz not null default now(),
  undone_at timestamptz
);

create index action_log_user_created_idx on public.action_log (user_id, created_at desc);

create table public.push_tokens (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  token text not null unique,
  platform text not null default 'ios',
  created_at timestamptz not null default now()
);

-- Morning brief time and onboarding state.
alter table public.profiles
  add column if not exists morning_brief_time time not null default '08:00',
  add column if not exists onboarded boolean not null default false;

-- ---------------------------------------------------------------------------
-- Row-level security: every row belongs to exactly one user.
-- ---------------------------------------------------------------------------

alter table public.calendar_accounts enable row level security;
alter table public.calendar_account_secrets enable row level security;
alter table public.calendars enable row level security;
alter table public.events enable row level security;
alter table public.tasks enable row level security;
alter table public.inbox_items enable row level security;
alter table public.action_log enable row level security;
alter table public.push_tokens enable row level security;

revoke all on public.calendar_account_secrets from anon, authenticated;
grant select, insert, update, delete on public.calendar_account_secrets to service_role;

do $$
declare
  t text;
begin
  foreach t in array array[
    'calendar_accounts', 'calendars', 'events', 'tasks', 'inbox_items', 'action_log', 'push_tokens'
  ] loop
    execute format('grant select, insert, update, delete on public.%I to authenticated', t);
    execute format('grant select, insert, update, delete on public.%I to service_role', t);
    execute format(
      'create policy "Users manage their own %1$s" on public.%1$I for all to authenticated
         using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id)', t);
  end loop;
end $$;

-- updated_at triggers reuse set_updated_at() from the first migration.
create trigger calendar_accounts_set_updated_at before update on public.calendar_accounts
  for each row execute function public.set_updated_at();
create trigger calendar_account_secrets_set_updated_at before update on public.calendar_account_secrets
  for each row execute function public.set_updated_at();
create trigger calendars_set_updated_at before update on public.calendars
  for each row execute function public.set_updated_at();
create trigger events_set_updated_at before update on public.events
  for each row execute function public.set_updated_at();
create trigger tasks_set_updated_at before update on public.tasks
  for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Copy existing Google connections into the new tables.
-- ---------------------------------------------------------------------------

insert into public.calendar_accounts (user_id, provider, account_email, label)
select user_id, 'google', coalesce(google_account_email, ''), 'Personal'
from public.google_connections
on conflict (user_id, provider, account_email) do nothing;

insert into public.calendar_account_secrets
  (account_id, user_id, encrypted_access_token, encrypted_refresh_token, token_expiry, scopes)
select a.id, g.user_id, g.encrypted_access_token, g.encrypted_refresh_token, g.token_expiry, g.scopes
from public.google_connections g
join public.calendar_accounts a
  on a.user_id = g.user_id and a.provider = 'google' and a.account_email = coalesce(g.google_account_email, '')
on conflict (account_id) do nothing;
