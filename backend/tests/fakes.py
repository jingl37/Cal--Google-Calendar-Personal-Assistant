"""In-memory stand-ins for Supabase's Data API and Google Calendar."""

import copy
import itertools
import uuid
from datetime import datetime, timezone

from dateutil.rrule import rrulestr
from googleapiclient.errors import HttpError
from httplib2 import Response


def _match(row: dict, key: str, cond: str) -> bool:
    if key in ("select", "order", "limit", "offset", "on_conflict"):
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
        return str(actual) in [v.strip('"') for v in value.strip("()").split(",")]
    if op == "not":
        return not _match(row, key, value)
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
                   "description": "", "location": "", "origin_note": "", "recurrence": None, "etag": None, "link_group": None,
                   "timezone": "UTC"},
        "inbox_items": {"status": "pending", "payload": {}, "body": ""},
        "action_log": {"undone_at": None, "target_ref": {}},
        "profiles": {"facts": [], "display_name": "Sam", "timezone": "America/Toronto"},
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
            at = int(params.get("offset", 0))
            return copy.deepcopy(hits[at:at + int(params.get("limit", 1000))])
        if method == "POST":
            if isinstance(payload, list):
                assert len({tuple(sorted(p)) for p in payload}) <= 1, "a bulk insert needs the same columns in every row"
                return [(await self.admin_rest(method, table, payload=p))[0] for p in payload]
            conflict = params.get("on_conflict")
            if conflict:
                existing = [r for r in rows if r.get(conflict) == payload.get(conflict)]
                if existing:
                    existing[0].update(copy.deepcopy(payload))
                    return copy.deepcopy(existing)
            row = self._with_defaults(table, payload)
            if table == "events" and row["external_id"]:
                assert not any((r["calendar_id"], r["external_id"]) == (row["calendar_id"], row["external_id"]) for r in rows), "stored twice"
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
            if table == "events":
                for task in self.rows("tasks"):  # on delete set null
                    if task.get("block_event_id") in {r["id"] for r in hits}:
                        task["block_event_id"] = None
            if table in ("calendars", "calendar_accounts"):
                left = {r["id"] for r in self.rows("calendars")}
                self.tables["events"] = [r for r in self.rows("events") if r["calendar_id"] in left]
            return None
        raise AssertionError(method)


class _Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


def _gone(status):
    return HttpError(Response({"status": status}), b"{}")


class FakeGoogle:
    """One Google account: calendars, their events, and Google's change log."""

    def __init__(self, email, calendars):
        self.email = email
        # calendars: {calendar_id: {"accessRole": ..., "primary": bool}}
        self.calendar_meta = calendars
        self.store = {cid: {} for cid in calendars}
        self.log = {cid: {} for cid in calendars}  # event id -> version of its last change
        self.dead = {cid: {} for cid in calendars}  # deleted events, which Google keeps for a while
        self.version = 0
        self.expired = False  # answer the next sync token with 410
        self.lists = []  # every events.list call's kind: "full", "changes" or "live"
        self.watched = []

    # --- what other people do, outside Lately ---
    def add(self, calendar_id, summary, start, end, **extra):
        event_id = uuid.uuid4().hex[:12]
        kind = "dateTime" if "T" in start else "date"
        self._save(calendar_id, event_id, {"summary": summary, "start": {kind: start}, "end": {kind: end}, **extra})
        return event_id

    def change(self, calendar_id, event_id, **fields):
        self._save(calendar_id, event_id, {**self._read(calendar_id, event_id), **fields})

    def remove(self, calendar_id, event_id):
        for key in [k for k in self.store[calendar_id] if k == event_id or k.startswith(event_id + "_")]:
            self.dead[calendar_id][key] = self.store[calendar_id].pop(key)
        if event_id not in self.dead[calendar_id]:
            self._read(calendar_id, event_id)  # one meeting of a series, or an error
            self.dead[calendar_id][event_id] = self._read(calendar_id, event_id)
        self._bump(calendar_id, event_id)

    # --- internals ---
    def _bump(self, calendar_id, event_id):
        self.version += 1
        self.log[calendar_id][event_id] = self.version

    def _save(self, calendar_id, event_id, body):
        self._bump(calendar_id, event_id)
        clean = {k: v for k, v in copy.deepcopy(body).items() if v is not None}
        for side in ("start", "end"):
            clean[side] = {k: v for k, v in clean[side].items() if v is not None}
            assert len({"date", "dateTime"} & set(clean[side])) == 1, "Google wants a date or a time"
        self.dead[calendar_id].pop(event_id, None)
        self.store[calendar_id][event_id] = {**clean, "id": event_id, "etag": f'"{self.version}"'}
        return copy.deepcopy(self.store[calendar_id][event_id])

    def _meetings(self, calendar_id, master):
        """A repeating event as Google lists it with singleEvents."""
        start = datetime.fromisoformat(master["start"]["dateTime"])
        length = datetime.fromisoformat(master["end"]["dateTime"]) - start
        for moment in rrulestr(master["recurrence"][0].removeprefix("RRULE:"), dtstart=start):
            key = f'{master["id"]}_{moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}'
            if key in self.store[calendar_id] or key in self.dead[calendar_id]:
                continue  # changed or deleted on its own
            yield {**{k: v for k, v in master.items() if k != "recurrence"}, "id": key, "recurringEventId": master["id"],
                   "start": {"dateTime": moment.isoformat()}, "end": {"dateTime": (moment + length).isoformat()}}

    def _all(self, calendar_id):
        for event in list(self.store[calendar_id].values()):
            yield from self._meetings(calendar_id, event) if event.get("recurrence") else [event]

    def _read(self, calendar_id, event_id):
        found = self.store[calendar_id].get(event_id) or next((e for e in self._all(calendar_id) if e["id"] == event_id), None)
        if not found:
            raise _gone(404)
        return copy.deepcopy(found)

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

        def real(calendar_id):
            return outer.email if calendar_id == "primary" else calendar_id

        class E:
            def list(self, calendarId, timeMin=None, timeMax=None, syncToken=None, orderBy=None, **_):
                def run():
                    if syncToken:
                        outer.lists.append("changes")
                        if outer.expired:
                            outer.expired = False
                            raise _gone(410)
                        since = int(syncToken)
                        log = outer.log[calendarId]
                        items = [copy.deepcopy(e) for e in outer._all(calendarId)
                                 if max(log.get(e["id"], 0), log.get(e.get("recurringEventId"), 0)) > since]
                        for key, event in outer.dead[calendarId].items():
                            if log.get(key, 0) > since:
                                gone = outer._meetings(calendarId, event) if event.get("recurrence") else [event]
                                items += [{"id": e["id"], "status": "cancelled"} for e in gone]
                    else:
                        outer.lists.append("live" if orderBy else "full")
                        lo, hi = datetime.fromisoformat(timeMin), datetime.fromisoformat(timeMax)

                        def moment(side):
                            value = datetime.fromisoformat(side.get("dateTime") or side["date"])
                            return value if value.tzinfo else value.replace(tzinfo=lo.tzinfo)
                        items = [copy.deepcopy(e) for e in outer._all(calendarId) if moment(e["start"]) < hi and moment(e["end"]) > lo]
                    return {"items": items, "nextSyncToken": str(outer.version)}
                return _Call(run)

            def get(self, calendarId, eventId):
                return _Call(lambda: outer._read(real(calendarId), eventId))

            def insert(self, calendarId, body):
                return _Call(lambda: outer._save(real(calendarId), uuid.uuid4().hex[:12], body))

            def update(self, calendarId, eventId, body):
                def run():
                    outer._read(real(calendarId), eventId)
                    return outer._save(real(calendarId), eventId, body)
                return _Call(run)

            def patch(self, calendarId, eventId, body):
                def run():
                    cid = real(calendarId)
                    old = outer.dead[cid].get(eventId) if body.get("status") == "confirmed" else None
                    old = copy.deepcopy(old) if old else outer._read(cid, eventId)
                    merged = {**old, **body}
                    for side in ("start", "end"):
                        merged[side] = {**old[side], **(body.get(side) or {})}
                    return outer._save(cid, eventId, merged)
                return _Call(run)

            def delete(self, calendarId, eventId):
                return _Call(lambda: outer.remove(real(calendarId), eventId))

            def watch(self, calendarId, body):
                def run():
                    outer.watched.append((calendarId, body))
                    return {"resourceId": "res", "expiration": "4000000000000"}
                return _Call(run)
        return E()
