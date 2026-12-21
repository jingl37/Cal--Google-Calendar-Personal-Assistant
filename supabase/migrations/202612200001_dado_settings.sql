-- Settings for the Dado redesign (Dec 20): Dado's voice, reminders and quiet hours.
alter table public.profiles
  add column if not exists dado_voice text not null default 'cheerful'
    check (dado_voice in ('cheerful', 'calm', 'sleepy')),
  add column if not exists reminders boolean not null default true,
  add column if not exists quiet_start time not null default '21:00',
  add column if not exists quiet_end time not null default '08:00';
