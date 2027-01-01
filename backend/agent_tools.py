"""What Nico can do during a chat: see, add, change and delete events and to-dos.

The agent loop runs in a worker thread and calls these as plain functions, so
each one hands its async work back to the server's event loop. Events and
to-dos are shown to the model under short names (e1, t1) that only last for
the turn; the real ids stay here.
"""

from datetime import datetime, timedelta

import anyio.from_thread
from fastapi import HTTPException

import planner
import store
from routes.common import day_window, zone_for
from routes.extract import offer
from routes.inbox import accept_item
from routes.events import CAL_ACCOUNT, NewEventInput, agenda_items, change_event, check_time, create_event_everywhere, drop_event
from supabase_store import AuthUser

MAX_DAYS = 62
MAX_SHOWN = 120


class Refused(Exception):
    """Something the model should read and act on, not a crash."""


class Turn:
    """One chat turn: its short names, and the changes it made."""

    def __init__(self, user: AuthUser, timezone: str):
        self.user, self.timezone = user, timezone
        self.entries: list[dict] = []
        self.plans: list[dict] = []  # cards for plans found in a shared message
        self.answered: dict[str, bool] = {}  # waiting plans they said yes (True) or no to
        self.shared = False  # someone else's words: use them now, don't keep them
        self._names: dict[str, dict] = {}
        self._by_id: dict[tuple, str] = {}

    def name(self, prefix: str, key: str, item: dict) -> str:
        known = self._by_id.get((prefix, key))
        if not known:
            known = f"{prefix}{sum(p == prefix for p, _ in self._by_id) + 1}"
            self._by_id[(prefix, key)] = known
        self._names[known] = item
        return known

    def find(self, prefix: str, name: str) -> dict:
        item = self._names.get(str(name).strip()) if str(name).strip().startswith(prefix) else None
        if not item:
            raise Refused("No such id. Look it up first with " + ({"e": "get_schedule.", "t": "list_tasks."}.get(prefix, "the list of waiting plans.")))
        return item

    # --- shapes shown to the model ---

    def event(self, item: dict) -> dict:
        source, zone = item["source"], zone_for(self.timezone)
        key = f'{source.get("accountId")}/{source.get("calendarId")}/{item["id"]}'

        def local(text: str) -> str:
            return text if item["allDay"] else datetime.fromisoformat(text).astimezone(zone).strftime("%a %Y-%m-%dT%H:%M")
        shown = {"id": self.name("e", key, item), "title": item["title"], "start": local(item["start"]), "end": local(item["end"]),
                 "calendar": source.get("calendarName") or "Lately", "can_change": source.get("writable", False)}
        if item["allDay"]:
            shown["all_day"] = "yes, the end date is the day after the last day"
        if item.get("location"):
            shown["location"] = item["location"]
        if item.get("description"):
            shown["notes"] = item["description"][:300]
        if item.get("repeats"):
            shown["repeats"] = True
        return shown

    def task(self, row: dict) -> dict:
        shown = {"id": self.name("t", row["id"], row), "title": row["title"], "status": row.get("status", "open")}
        if row.get("due_at"):
            shown["due"] = datetime.fromisoformat(row["due_at"]).astimezone(zone_for(self.timezone)).strftime("%a %Y-%m-%dT%H:%M")
        if row.get("estimate_minutes"):
            shown["estimate_minutes"] = row["estimate_minutes"]
        return shown

    def local_iso(self, text: str) -> str:
        """The model sometimes leaves the offset out; it then means the user's own time."""
        moment = datetime.fromisoformat(text)
        return (moment if moment.tzinfo else moment.replace(tzinfo=zone_for(self.timezone))).isoformat()


def _same_wall_length(item: dict, start: str) -> str:
    length = datetime.fromisoformat(item["end"]) - datetime.fromisoformat(item["start"])
    return (datetime.fromisoformat(start) + length).isoformat()


def build_tools(turn: Turn) -> list:
    user, timezone = turn.user, turn.timezone

    def run(work, *args, **kwargs):
        """Do async work on the server's loop, and turn refusals into answers."""
        async def call():
            return await work(*args, **kwargs)
        try:
            return anyio.from_thread.run(call)
        except Refused as exc:
            return {"error": str(exc)}
        except HTTPException as exc:
            if isinstance(exc.detail, dict):
                return {"needs_confirmation": True, "concern": exc.detail["reason"], "open_times_nearby": exc.detail["alternatives"]}
            return {"error": exc.detail}

    async def window(start_date: str, end_date: str | None, include_tasks: bool = False) -> list[dict]:
        first = datetime.fromisoformat(start_date[:10])
        days = (datetime.fromisoformat((end_date or start_date)[:10]) - first).days + 1
        if not 1 <= days <= MAX_DAYS:
            raise Refused(f"Ask for 1 to {MAX_DAYS} days at a time, with the end date after the start.")
        return await agenda_items(user, *day_window(start_date[:10], days, timezone), timezone, include_tasks)

    def get_schedule(start_date: str, end_date: str = None, search: str = ""):
        """
        Lists the user's events from every connected calendar for some days, plus the to-dos due then, with the id each one is changed by.

        Args:
            start_date: First day, YYYY-MM-DD.
            end_date: Last day, YYYY-MM-DD. Leave out for a single day.
            search: Only events whose title, place or notes contain this text.
        """
        async def work():
            wanted = search.strip().lower()
            found = [i for i in await window(start_date, end_date, include_tasks=True)
                     if wanted in f'{i["title"]} {i.get("location", "")} {i.get("description", "")}'.lower()]
            items = [i for i in found if i["kind"] == "event"]
            result = {"events": [turn.event(i) for i in items[:MAX_SHOWN]]}
            due = [turn.task({**i, "due_at": i["due"], "estimate_minutes": i["estimateMinutes"]})
                   for i in found if i["kind"] == "task" and i["status"] == "open"]
            if due:
                result["to_dos_due"] = due[:MAX_SHOWN]
            if len(items) > MAX_SHOWN:
                result["more"] = f"{len(items) - MAX_SHOWN} later events left out. Ask for fewer days."
            return result
        return run(work)

    def find_free_time(start_date: str, duration_minutes: int, end_date: str = None, earliest: str = "08:00", latest: str = "22:00"):
        """
        Finds gaps between events that are long enough for something.

        Args:
            start_date: First day to look at, YYYY-MM-DD.
            duration_minutes: How long the gap has to be.
            end_date: Last day to look at, YYYY-MM-DD. Leave out for a single day.
            earliest: Earliest time of day, HH:MM.
            latest: Latest time of day, HH:MM.
        """
        async def work():
            zone, need = zone_for(timezone), timedelta(minutes=duration_minutes)
            busy = sorted((datetime.fromisoformat(i["start"]), datetime.fromisoformat(i["end"]))
                          for i in await window(start_date, end_date) if not i["allDay"])
            low, high = (datetime.strptime(t, "%H:%M").time() for t in (earliest, latest))
            now, gaps = datetime.now(zone), []
            day, last = datetime.fromisoformat(start_date[:10]).date(), datetime.fromisoformat((end_date or start_date)[:10]).date()
            while day <= last and len(gaps) < 30:
                at = max(datetime.combine(day, low, tzinfo=zone), now)
                close = datetime.combine(day, high, tzinfo=zone)
                for starts, ends in [*busy, (close, close)]:
                    if min(starts, close) - at >= need:
                        gaps.append({"from": at.strftime("%a %Y-%m-%dT%H:%M"), "to": min(starts, close).astimezone(zone).strftime("%H:%M")})
                    at = max(at, ends.astimezone(zone))
                day += timedelta(days=1)
            return {"free": gaps}
        return run(work)

    def create_event(title: str, start_time: str, end_time: str, location: str = "", notes: str = "", all_day: bool = False,
                     repeat: str = None, only_in_cal: bool = False, confirmed: bool = False):
        """
        Adds an event. Checks for clashes first, and answers needs_confirmation if there is a concern.

        Args:
            title: Name of the event.
            start_time: Start in ISO 8601 with offset, or YYYY-MM-DD for an all-day event.
            end_time: End in ISO 8601 with offset. For an all-day event, the day after its last day.
            location: Where it is.
            notes: Anything else worth keeping.
            all_day: True for all-day events.
            repeat: For repeating events, an RFC 5545 rule such as RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270430T235959Z.
            only_in_cal: True to keep it in Lately and off Google Calendar.
            confirmed: True only after the user has said yes to the concern you told them about.
        """
        async def work():
            start, end = (start_time, end_time) if all_day else (turn.local_iso(start_time), turn.local_iso(end_time))
            if not confirmed and not all_day:
                await check_time(user, start, end, timezone, location)
            result = await create_event_everywhere(user, NewEventInput(
                title=title, start=start, end=end, location=location, description=notes, all_day=all_day, timezone=timezone,
                calendar=CAL_ACCOUNT if only_in_cal else "default",
                recurrence=[line for line in repeat.splitlines() if line.strip()] if repeat else None,
            ), origin="agent", actor="agent")
            turn.entries.extend(result["entries"])
            return {"added": turn.event(result["item"])}
        return run(work)

    def update_event(event_id: str, title: str = None, start_time: str = None, end_time: str = None, location: str = None,
                     notes: str = None, confirmed: bool = False):
        """
        Changes one event. For a repeating event, only that one meeting changes. Leave out whatever stays the same.

        Args:
            event_id: The id from get_schedule, such as e3.
            title: New name.
            start_time: New start in ISO 8601 with offset.
            end_time: New end. Leave out to keep the same length.
            location: New place.
            notes: New notes.
            confirmed: True only after the user has said yes to the concern you told them about.
        """
        async def work():
            item = turn.find("e", event_id)
            if not item["source"].get("writable"):
                raise Refused("That calendar is read-only, so it has to be changed where it came from.")
            changes = {k: v for k, v in (("title", title), ("location", location), ("description", notes)) if v is not None}
            if start_time or end_time:
                if item["allDay"]:
                    start = (start_time or item["start"])[:10]
                    end = end_time[:10] if end_time else _same_wall_length(item, start)[:10]
                else:
                    start = turn.local_iso(start_time or item["start"])
                    end = turn.local_iso(end_time) if end_time else _same_wall_length(item, start)
                    if not confirmed:
                        await check_time(user, start, end, timezone, location or item.get("location", ""), item["id"])
                changes.update({"start": start, "end": end, "all_day": item["allDay"]})
            if not changes:
                raise Refused("Say what should change.")
            result = await change_event(user, item["id"], changes, timezone, item["source"]["calendarId"],
                                        item["source"].get("accountId") or CAL_ACCOUNT, actor="agent")
            turn.entries.extend(result["entries"])
            return {"changed": turn.event(result["item"])}
        return run(work)

    def delete_event(event_id: str, whole_series: bool = False):
        """
        Deletes one event. Undo brings it back.

        Args:
            event_id: The id from get_schedule, such as e3.
            whole_series: True to delete every meeting of a repeating event. Only when the user asked for that.
        """
        async def work():
            item = turn.find("e", event_id)
            if not item["source"].get("writable"):
                raise Refused("That calendar is read-only, so it has to be deleted where it came from.")
            turn.entries.extend(await drop_event(user, item["id"], item["source"]["calendarId"],
                                                 item["source"].get("accountId") or CAL_ACCOUNT, whole_series, actor="agent"))
            return {"deleted": item["title"]}
        return run(work)

    def list_tasks(include_done: bool = False):
        """
        Lists the user's to-dos, with the id each one is changed by.

        Args:
            include_done: True to include finished ones.
        """
        async def work():
            return {"tasks": [turn.task(t) for t in await store.list_tasks(user, status=None if include_done else "open")][:MAX_SHOWN]}
        return run(work)

    def planned(result: dict) -> dict:
        """What time blocking did, for the model to pass on."""
        turn.entries.extend(result["entries"])
        told = {}
        if result["blocks"]:
            zone = zone_for(timezone)
            told["time_blocked"] = [f'{datetime.fromisoformat(b["start"]).astimezone(zone):%a %Y-%m-%d %H:%M} to '
                                    f'{datetime.fromisoformat(b["end"]).astimezone(zone):%H:%M}' for b in result["blocks"]]
        if result["ask"]:
            told["ask_first"] = f'{result["ask"]["body"]} If they say yes, call block_time.'
        if result["note"]:
            told["note"] = result["note"]
        return told

    def add_task(title: str, due_at: str = None, estimate_minutes: int = None, block_time: bool = None):
        """
        Adds a to-do to the user's Lately task list (not to their calendar).

        Args:
            title: What needs doing (e.g., 'Finish CS 101 problem set').
            due_at: Optional deadline in ISO 8601 with offset (e.g., '2026-06-09T23:59:00-04:00').
            estimate_minutes: Optional estimate of how long it will take, in minutes.
            block_time: Whether to reserve time for it on the calendar. Left out, that happens when there is both a deadline and an estimate. False if they don't want time blocked.
        """
        async def work():
            values = {"title": title, "origin": "agent"}
            if due_at:
                values["due_at"] = turn.local_iso(due_at)
            if estimate_minutes:
                values["estimate_minutes"] = estimate_minutes
            values["committed"] = bool(due_at and estimate_minutes) if block_time is None else block_time
            row, action = await store.create_task(user, values, actor="agent")
            turn.entries.append(action)
            return {"added": turn.task(row), **planned(await planner.settle(user, None, row, timezone, actor="agent"))}
        return run(work)

    def update_task(task_id: str, title: str = None, due_at: str = None, estimate_minutes: int = None, done: bool = None):
        """
        Changes a to-do, or checks it off. Leave out whatever stays the same.

        Args:
            task_id: The id from list_tasks, such as t2.
            title: New wording.
            due_at: New deadline in ISO 8601 with offset.
            estimate_minutes: New estimate, in minutes.
            done: True to check it off, false to open it again.
        """
        async def work():
            row = await store.get_task(user, turn.find("t", task_id)["id"])
            changes = {k: v for k, v in (("title", title), ("estimate_minutes", estimate_minutes)) if v}
            if due_at:
                changes["due_at"] = turn.local_iso(due_at)
            if done is not None:
                changes.update({"status": "done" if done else "open", "completed_at": store.now_iso() if done else None})
            if not changes:
                raise Refused("Say what should change.")
            fresh, action = await store.update_task(user, row["id"], changes, actor="agent",
                                                    summary=f'Checked off "{row["title"]}"' if done else None)
            turn.entries.append(action)
            return {"changed": turn.task(fresh), **planned(await planner.settle(user, row, fresh, timezone, actor="agent"))}
        return run(work)

    def block_time(task_id: str, estimate_minutes: int = None):
        """
        Reserves time on the calendar for a to-do before it's due, splitting long work into sessions. Use it when the user asks for that, or says yes after you asked.

        Args:
            task_id: The id from list_tasks or add_task, such as t2.
            estimate_minutes: How long the work takes, if they said so. Ask when nobody has said.
        """
        async def work():
            row = await store.get_task(user, turn.find("t", task_id)["id"])
            if row["status"] != "open":
                raise Refused("That to-do is already finished.")
            changes = {"committed": True, **({"estimate_minutes": estimate_minutes} if estimate_minutes else {})}
            if any(row.get(k) != v for k, v in changes.items()):
                row, action = await store.update_task(user, row["id"], changes, actor="agent")
                turn.entries.append(action)
            result = await planner.plan(user, row, timezone, actor="agent", agreed=True)
            told = planned(result)
            return told or {"note": "Its time was already blocked."}
        return run(work)

    def delete_task(task_id: str):
        """
        Deletes a to-do. Undo brings it back.

        Args:
            task_id: The id from list_tasks, such as t2.
        """
        async def work():
            row = await store.get_task(user, turn.find("t", task_id)["id"])
            turn.entries.append(await store.delete_task(user, row["id"], actor="agent"))
            planned(await planner.settle(user, row, None, timezone, actor="agent"))
            return {"deleted": row["title"]}
        return run(work)

    def forget_message():
        """
        Keeps the user's message or picture out of the saved chat. Call it whenever it holds words written by someone else, such as a pasted text, email or a screenshot of a chat, even when there is no plan in it.
        """
        turn.shared = True
        return {"ok": "It won't be saved. Don't quote private parts of it in your reply."}

    def propose_plan(title: str, kind: str = "event", date: str = None, start_time: str = None, end_time: str = None, location: str = None):
        """
        Offers one plan found in a message or screenshot someone else wrote. The user sees a card with Add and Not now, and nothing is added until they say yes. Call it once for each plan.

        Args:
            title: Short name, with the people when that helps ("Dinner with Maya").
            kind: "event" for something at a time or on a day, "todo" for something to do or hand in.
            date: The day, YYYY-MM-DD. Leave out if the message doesn't say. Never guess.
            start_time: Start, or when a to-do is due, as HH:MM in 24-hour time. Leave out if the message doesn't say.
            end_time: End, as HH:MM. Leave out if the message doesn't say.
            location: Where it is, if the message says.
        """
        async def work():
            turn.shared = True
            new, known = await offer(user, [{"kind": kind, "title": title, "date": date, "start_time": start_time,
                                             "end_time": end_time, "location": location}], timezone)
            if not new and not known:
                raise Refused("Give it a title.")
            [card] = new or known
            if card["id"] not in {c["id"] for c in turn.plans}:
                turn.plans.append(card)
            return {"offered": card["title"], "details": card["body"], "id": turn.name("p", card["id"], card)}
        return run(work)

    def answer_plan(plan_id: str, add: bool):
        """
        Answers a waiting plan for the user, after they said yes or no to it. If they want it changed, answer with add=false and then use create_event or add_task with the change.

        Args:
            plan_id: The id from the list of waiting plans, such as p1.
            add: True to add it, false to drop it.
        """
        async def work():
            card = await store.get_inbox_item(user, turn.find("p", plan_id)["id"])
            if card["status"] != "pending":
                raise Refused("That one was already answered.")
            if any(card["id"] == found["id"] for found in turn.plans):
                raise Refused("You only just found that one. Wait for the user to answer.")
            if not add:
                await store.resolve_inbox_item(user, card["id"], "dismissed")
                turn.answered[card["id"]] = False
                return {"dropped": card["title"]}
            turn.entries.extend((await accept_item(user, card))["entries"])
            turn.answered[card["id"]] = True
            return {"added": card["title"]}
        return run(work)

    return [forget_message, propose_plan, answer_plan, get_schedule, find_free_time, create_event, update_event, delete_event, list_tasks, add_task, update_task, block_time, delete_task]
