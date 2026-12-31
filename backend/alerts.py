"""Alerts, in the app and on the phone while the app is closed.

J's policy (Dec 18): a new conflict or a deadline at risk alerts right away.
Everything else waits for the morning brief. Quiet hours hold alerts until
they end.

`run_forever` runs inside the API process when ALERTS_ENABLED is set. It only
looks at people who have a phone registered and Reminders on. An alert's card
in the Inbox remembers whether its notification went out, so a restart
doesn't send it twice.
"""

import asyncio
import logging
from datetime import datetime, time, timedelta, timezone as tz
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import proactive
import push
import store
from accounts import bound_google_accounts
from calendar_assist import set_calendar_accounts
from config import DEFAULT_TIMEZONE
from routes.events import agenda_items
from supabase_store import AuthUser, admin_rest, rest

log = logging.getLogger("cal.alerts")

TICK = 60  # seconds between looks at the clock, for morning briefs
CHECK_EVERY = 5  # ticks between looks at everyone's calendars
LOOK_AHEAD = timedelta(days=7)
MISSED_BRIEF = timedelta(minutes=10)  # after a restart, still send a brief this late
KINDS = ("conflict", "deadline_risk")
AT_ONCE = 5

_locks: dict[str, asyncio.Lock] = {}


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------

def risk_key(risk: dict) -> str:
    return f"risk:{risk['task']['id']}:{risk['task']['due_at']}"


def conflict_key(conflict: dict) -> str:
    """The same clash gets the same key in any order and any time zone."""
    pair = sorted((conflict["first"], conflict["second"]), key=lambda item: item["id"])
    start = datetime.fromisoformat(conflict["start"])
    if all(item.get("repeats") for item in pair):
        # Two weekly events that always overlap are one problem, not one a week.
        titles = ":".join(sorted(item["title"] for item in pair))
        return f"conflict:weekly:{titles}:{start:%a %H:%M}"
    return f"conflict:{pair[0]['id']}:{pair[1]['id']}:{start.astimezone(tz.utc).isoformat()}"


async def _known_keys(user: AuthUser) -> set[str]:
    rows = await rest(user, "GET", "inbox_items", params={
        "user_id": f"eq.{user.id}", "select": "payload", "kind": f"in.({','.join(KINDS)})",
    }) or []
    return {(row.get("payload") or {}).get("key") for row in rows}


async def raise_alerts(user: AuthUser, conflicts: list[dict], risks: list[dict], now: datetime, timezone: str,
                       in_app: bool = True) -> list[dict]:
    """Turn findings into Inbox cards, once each.

    `in_app` means the person has Cal open and sees the card there, so it
    needs no notification.
    """
    zone = ZoneInfo(timezone)
    created = []
    async with _locks.setdefault(user.id, asyncio.Lock()):
        seen = await _known_keys(user)
        for risk in risks:
            task, key = risk["task"], risk_key(risk)
            if key in seen:
                continue
            seen.add(key)
            block = risk["proposed_block"]
            when = datetime.fromisoformat(block["start"]).strftime("%a %-I:%M %p") if block else None
            created.append(await store.create_inbox_item(
                user, "deadline_risk",
                title=f'"{task["title"]}" is due soon',
                body=f"No time is blocked for it yet. Block {when}?" if when else "No free time is left before it's due.",
                payload={"key": key, "task_id": task["id"], "proposed_block": block, "timezone": timezone, "in_app": in_app},
                task_id=task["id"],
            ))
        for conflict in conflicts:
            first, second, key = conflict["first"], conflict["second"], conflict_key(conflict)
            if key in seen:
                continue
            seen.add(key)
            start = datetime.fromisoformat(conflict["start"]).astimezone(zone)
            day = "" if start.date() == now.astimezone(zone).date() else f"{start:%a} at "
            created.append(await store.create_inbox_item(
                user, "conflict",
                title="You're double booked",
                body=f'{first["title"]} and {second["title"]} overlap {day or "at "}{start:%-I:%M %p}.',
                payload={"key": key, "first": first, "second": second, "in_app": in_app},
            ))
    return created


def with_waiting_changes(items: list[dict], cards: list[dict]) -> list[dict]:
    """The agenda as it really is, counting outside changes not accepted yet.

    A meeting someone moved on top of another one is a clash worth an alert
    even while Cal's own copy waits for a yes.
    """
    changes = {c["external_id"]: c for card in cards if card["kind"] == "outside_change"
               for c in card["payload"].get("changes") or [] if not card["payload"].get("applied")}
    kept = [item for item in items if item["id"] not in changes]
    for event_id, change in changes.items():
        after = change["after"]
        if after:
            kept.append({
                "id": event_id, "kind": "event", "title": after["title"], "allDay": after["all_day"],
                "start": after["starts_at"], "end": after["ends_at"], "repeats": change["series"] != event_id,
            })
    return kept


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

def _zone_name(profile: dict) -> str:
    name = profile.get("timezone") or DEFAULT_TIMEZONE
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return DEFAULT_TIMEZONE
    return name


async def _look(user: AuthUser, now: datetime, timezone: str) -> tuple[list[dict], list[dict], list[dict]]:
    """This person's (events, open to-dos, waiting cards) for the days ahead."""
    accounts, target = await bound_google_accounts(user)
    set_calendar_accounts(accounts, target)
    start = now.astimezone(ZoneInfo(timezone)).replace(hour=0, minute=0, second=0, microsecond=0)
    items = await agenda_items(user, start, start + LOOK_AHEAD, timezone, include_tasks=False)
    cards = await store.list_inbox(user)
    return with_waiting_changes(items, cards), await store.list_tasks(user, status="open"), cards


async def check_alerts(user: AuthUser, tokens: list[str], profile: dict, now: datetime) -> int:
    """Look for new problems and notify about them. Returns how many were sent."""
    timezone = _zone_name(profile)
    items, tasks, _ = await _look(user, now, timezone)
    conflicts = [c for c in proactive.find_conflicts(items, timezone) if datetime.fromisoformat(c["end"]) > now]
    risks = proactive.deadlines_at_risk(tasks, items, now, timezone)
    await raise_alerts(user, conflicts, risks, now, timezone, in_app=False)
    if proactive.quiet_now(profile, now, timezone):
        return 0
    # A clash that was fixed overnight is no longer worth a buzz.
    current = {conflict_key(c) for c in conflicts} | {risk_key(r) for r in risks}
    cards = [card for card in await store.list_inbox(user) if card["kind"] in KINDS
             and card["payload"].get("in_app") is False and not card["payload"].get("pushed_at")
             and card["payload"]["key"] in current]
    if not cards:
        return 0
    if len(cards) == 1:
        title, body = cards[0]["title"], cards[0]["body"]
    else:
        title = f"{len(cards)} things need a look"
        body = "\n".join(c["body"] if c["kind"] == "conflict" else f'{c["title"]}.' for c in cards[:3])
    if not await push.send(tokens, title, body, "/inbox", ttl=4 * 3600):
        return 0
    for card in cards:
        await rest(user, "PATCH", "inbox_items", params={"id": f'eq.{card["id"]}', "user_id": f"eq.{user.id}"},
                   payload={"payload": {**card["payload"], "pushed_at": now.isoformat()}})
    return len(cards)


async def send_brief(user: AuthUser, tokens: list[str], profile: dict, now: datetime) -> None:
    timezone = _zone_name(profile)
    items, tasks, cards = await _look(user, now, timezone)
    brief = proactive.build_brief(items, tasks, now, timezone, profile.get("display_name") or "")
    line = proactive.brief_line(brief)
    if cards:
        line += f" {len(cards)} thing{'s are' if len(cards) != 1 else ' is'} waiting for you."
    await push.send(tokens, brief["greeting"], line, "/", ttl=3 * 3600, collapse="morning-brief")


def brief_due(profile: dict, last: datetime, now: datetime) -> bool:
    """Whether this person's brief time fell between two looks at the clock."""
    zone = ZoneInfo(_zone_name(profile))
    at = datetime.combine(now.astimezone(zone).date(), proactive.clock_time(profile.get("morning_brief_time"), time(8, 0)), zone)
    return last < at <= now


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------

async def _everyone() -> dict[str, tuple[dict, list[str]]]:
    """Everyone with a phone registered and Reminders on: user id -> (profile, tokens)."""
    tokens: dict[str, list[str]] = {}
    offset = 0
    while True:
        rows = await admin_rest("GET", "push_tokens", params={
            "select": "user_id,token", "order": "id.asc", "limit": "1000", "offset": str(offset)}) or []
        for row in rows:
            tokens.setdefault(row["user_id"], []).append(row["token"])
        if len(rows) < 1000:
            break
        offset += 1000
    ids, people = list(tokens), {}
    for at in range(0, len(ids), 100):
        for profile in await admin_rest("GET", "profiles", params={
                "select": "*", "user_id": f"in.({','.join(ids[at:at + 100])})"}) or []:
            if profile.get("reminders", True):
                people[profile["user_id"]] = (profile, tokens[profile["user_id"]])
    return people


async def tick(last: datetime, now: datetime, look: bool) -> None:
    """One round: briefs that came due since `last`, and alerts when `look`."""
    people = await _everyone()
    gate = asyncio.Semaphore(AT_ONCE)

    async def one(user_id: str, profile: dict, tokens: list[str]):
        user = AuthUser(id=user_id, email="", token="", service=True)
        async with gate:
            for wanted, job in ((brief_due(profile, last, now), send_brief), (look, check_alerts)):
                if not wanted:
                    continue
                try:
                    await job(user, tokens, profile, now)
                except Exception:  # one person's trouble must not stop the rest
                    log.exception("%s failed", job.__name__)

    # Each runs as its own task, which keeps people's calendar accounts apart.
    await asyncio.gather(*(one(user_id, *rest_of) for user_id, rest_of in people.items()))


async def run_forever() -> None:
    last, count = datetime.now(tz.utc) - MISSED_BRIEF, 0
    while True:
        now = datetime.now(tz.utc)
        try:
            await tick(last, now, look=count % CHECK_EVERY == 0)
            last = now
            await push.check_receipts()
        except Exception:
            log.exception("Alert check failed")
        count += 1
        await asyncio.sleep(TICK)
