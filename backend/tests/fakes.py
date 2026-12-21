"""In-memory stand-ins for Supabase's Data API and Google Calendar."""

import copy
import itertools
import uuid
from datetime import datetime


def _match(row: dict, key: str, cond: str) -> bool:
    if key in ("select", "order", "limit", "on_conflict"):
        return True
    op, _, value = cond.partition(".")
    if "->>" in key:
        column, field = key.split("->>")
        actual = (row.get(column) or {}).get(field)
    else:
        actual = row.get(key)
    if op == "eq":
        return str(actual).lower() == value.lower() if isinstance(actual, bool) else str(actual) == value
    if op == "neq":
        return str(actual) != value
    if op == "is":
        return {"null": actual is None, "true": actual is True, "false": actual is False}[value]
    if op == "in":
        return str(actual) in value.strip("()").split(",")
    if op in ("lt", "gt"):
        if actual is None:
            return False
        a, b = datetime.fromisoformat(str(actual)), datetime.fromisoformat(value)
        return a < b if op == "lt" else a > b
    raise AssertionError(f"unsupported filter {key}={cond}")


class FakeSupabase:
    DEFAULTS = {
        "calendar_accounts": {"status": "active", "label": "", "color": "#7C6CF2"},
        "calendars": {"visible": True, "is_default": False, "color": "#7C6CF2"},
        "tasks": {"status": "open", "committed": False, "rolled_over_count": 0, "origin": "manual",
                  "block_event_id": None, "due_at": None, "notes": "", "estimate_minutes": None},
        "events": {"external_id": None, "status": "confirmed", "origin": "manual", "all_day": False,
                   "description": "", "location": "", "origin_note": ""},
        "inbox_items": {"status": "pending", "payload": {}, "body": ""},
        "action_log": {"undone_at": None, "target_ref": {}},
        "profiles": {"facts": [], "display_name": "J", "timezone": "America/Toronto"},
    }

    def __init__(self):
        self.tables: dict[str, list[dict]] = {}
        self.clock = itertools.count()

    def rows(self, table):
        return self.tables.setdefault(table, [])

    def _with_defaults(self, table, payload):
        row = {**copy.deepcopy(self.DEFAULTS.get(table, {})), **copy.deepcopy(payload)}
        row.setdefault("id", str(uuid.uuid4()))
        row["created_at"] = f"2026-12-18T00:00:{next(self.clock) % 60:02d}+00:00"
        if table == "calendars":
            row["writable"] = row.get("access_role", "owner") in ("owner", "writer")
        return row

    async def rest(self, _user, method, table, *, params=None, payload=None, prefer=None):
        return await self.admin_rest(method, table, params=params, payload=payload, prefer=prefer)

    async def admin_rest(self, method, table, *, params=None, payload=None, prefer=None):
        params = params or {}
        rows = self.rows(table)
        hits = [r for r in rows if all(_match(r, k, v) for k, v in params.items())]
        if method == "GET":
            return copy.deepcopy(hits)
        if method == "POST":
            conflict = params.get("on_conflict")
            if conflict:
                existing = [r for r in rows if r.get(conflict) == payload.get(conflict)]
                if existing:
                    existing[0].update(copy.deepcopy(payload))
                    return copy.deepcopy(existing)
            row = self._with_defaults(table, payload)
            rows.append(row)
            return [copy.deepcopy(row)]
        if method == "PATCH":
            for r in hits:
                r.update(copy.deepcopy(payload))
                if table == "calendars":
                    r["writable"] = r.get("access_role", "owner") in ("owner", "writer")
            return copy.deepcopy(hits)
        if method == "DELETE":
            self.tables[table] = [r for r in rows if r not in hits]
            if table == "calendar_accounts":
                ids = {r["id"] for r in hits}
                for child in ("calendars", "calendar_account_secrets"):
                    self.tables[child] = [r for r in self.rows(child) if r.get("account_id") not in ids]
            return None
        raise AssertionError(method)


class _Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeGoogle:
    """One Google account: a few calendars and their events."""

    def __init__(self, email, calendars):
        self.email = email
        # calendars: {calendar_id: {"accessRole": ..., "primary": bool}}
        self.calendar_meta = calendars
        self.store = {cid: {} for cid in calendars}

    def add(self, calendar_id, summary, start, end, **extra):
        event_id = uuid.uuid4().hex[:12]
        self.store[calendar_id][event_id] = {"id": event_id, "summary": summary,
                                             "start": {"dateTime": start}, "end": {"dateTime": end}, **extra}
        return event_id

    # --- service surface used by the backend ---
    def calendarList(self):
        outer = self

        class CL:
            def list(self, **_):
                return _Call(lambda: {"items": [
                    {"id": cid, "summary": cid, "accessRole": meta["accessRole"], "primary": meta.get("primary", False),
                     "backgroundColor": "#123456"} for cid, meta in outer.calendar_meta.items()]})
        return CL()

    def calendars(self):
        outer = self

        class C:
            def get(self, calendarId):
                return _Call(lambda: {"id": outer.email})
        return C()

    def events(self):
        outer = self

        class E:
            def list(self, calendarId, timeMin, timeMax, **_):
                def run():
                    lo, hi = datetime.fromisoformat(timeMin), datetime.fromisoformat(timeMax)
                    items = [copy.deepcopy(e) for e in outer.store[calendarId].values()
                             if datetime.fromisoformat(e["start"]["dateTime"]) < hi
                             and datetime.fromisoformat(e["end"]["dateTime"]) > lo]
                    return {"items": items}
                return _Call(run)

            def get(self, calendarId, eventId):
                return _Call(lambda: copy.deepcopy(outer.store[calendarId][eventId]))

            def insert(self, calendarId, body):
                def run():
                    event_id = uuid.uuid4().hex[:12]
                    outer.store[calendarId][event_id] = {**copy.deepcopy(body), "id": event_id}
                    return copy.deepcopy(outer.store[calendarId][event_id])
                return _Call(run)

            def update(self, calendarId, eventId, body):
                def run():
                    outer.store[calendarId][eventId] = {**copy.deepcopy(body), "id": eventId}
                    return copy.deepcopy(outer.store[calendarId][eventId])
                return _Call(run)

            def patch(self, calendarId, eventId, body):
                def run():
                    outer.store[calendarId][eventId].update(copy.deepcopy(body))
                    return copy.deepcopy(outer.store[calendarId][eventId])
                return _Call(run)

            def delete(self, calendarId, eventId):
                return _Call(lambda: outer.store[calendarId].pop(eventId))
        return E()
