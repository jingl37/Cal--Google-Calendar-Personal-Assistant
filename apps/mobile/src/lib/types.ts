export type Source =
  | { type: 'google'; accountId: string; accountLabel: string; calendarId: string; calendarName: string; writable: boolean }
  | { type: 'cal'; calendarId: string; writable: true }
  | { type: 'device'; calendarId: string; calendarName: string; writable: false; accountId?: string };

export type EventItem = {
  id: string;
  kind: 'event';
  title: string;
  description: string;
  location: string;
  start: string;
  end: string;
  allDay: boolean;
  repeats?: boolean;
  timezone: string;
  color: string;
  origin: string;
  originNote?: string;
  source: Source;
};

export type TaskItem = {
  id: string;
  kind: 'task';
  title: string;
  notes: string;
  due: string | null;
  status: 'open' | 'done' | 'dropped';
  estimateMinutes: number | null;
  committed: boolean;
  blocked: boolean;
  origin: string;
};

/** What a to-do change did: Undo ids, and any time blocked, freed or waiting for a yes. */
export type TaskResult = {
  task: TaskItem;
  action_ids: string[];
  blocks: { start: string; end: string }[];
  freed: number;
  note: string | null;
  ask: { id: string; title: string; body: string; can_block: boolean } | null;
};

export type AgendaItem = EventItem | TaskItem;

export type Agenda = {
  date: string;
  days: number;
  items: AgendaItem[];
  undated_tasks: TaskItem[];
  google_connected: boolean;
};

export type Brief = {
  greeting: string;
  line: string;
  event_count: number;
  tasks_due_today: number;
  free_evening: boolean;
  new_alerts: { id: string; kind: string; title: string; policy: 'instant' | 'brief' }[];
};

export type Calendar = {
  id: string;
  account_id: string | null;
  external_id: string;
  name: string;
  color: string;
  access_role: string;
  writable: boolean;
  visible: boolean;
  is_default: boolean;
};

export type Account = {
  id: string;
  provider: 'google' | 'apple';
  account_email: string;
  label: string;
  color: string;
  status: 'active' | 'needs_reconnect';
  calendars: Calendar[];
};

export type AccountsPayload = {
  accounts: Account[];
  cal_calendar: Calendar | null;
  default_calendar_id: string | null;
};

export type InboxItem = {
  id: string;
  kind: 'proposed_event' | 'proposed_task' | 'outside_change' | 'deadline_risk' | 'conflict';
  title: string;
  body: string;
  payload: Record<string, unknown>;
  created_at: string;
};

export type Mood = 'gasp' | 'cover' | 'sleep' | 'focus' | 'happy' | 'clash' | 'run' | 'newday' | 'ready' | 'nope' | 'drowsy';

export type ChatCard = {
  kind: 'event' | 'task';
  action: 'create' | 'update' | 'delete';
  title: string;
  start: string | null;
  end: string | null;
  action_id: string;
};

/** Something fun that fits a free stretch. */
export type Idea = { title: string; why: string; start: string; end: string };

export type ChatReply = {
  response: string;
  conversation_id: string;
  title: string;
  action_ids: string[];
  cards: ChatCard[];
  /** Plans found in a pasted message or screenshot, waiting for a yes. */
  plans?: InboxItem[];
  /** Plans answered in words: true for yes. */
  answered?: Record<string, boolean>;
  mood: Mood;
};

export type Home = {
  mood: Mood | null;
  line: string;
  greeting: string;
  brief: string;
  name: string;
  voice: 'cheerful' | 'calm' | 'sleepy';
  alerts: number;
  google_connected: boolean;
  todo: { done: number; total: number; left: number };
  next_event: { title: string; start: string; now: boolean; label: string } | null;
};

export type Profile = {
  display_name: string;
  onboarded?: boolean;
  facts?: string[];
  dado_voice: 'cheerful' | 'calm' | 'sleepy';
  reminders: boolean;
  quiet_start: string;
  quiet_end: string;
  morning_brief_time: string;
};
