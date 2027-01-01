"""The morning brief for the Today screen, plus the alerts it raises."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends

import proactive
import store
from alerts import raise_alerts
from config import DEFAULT_TIMEZONE
from calendar_assist import CURRENT_ACCOUNTS
from deps import any_calendar_user
from routes.common import zone_for
from routes.events import agenda_items
from supabase_store import AuthUser, get_profile

router = APIRouter()


@router.get("/api/brief")
async def get_brief(timezone: str = DEFAULT_TIMEZONE, user: AuthUser = Depends(any_calendar_user)):
    zone = zone_for(timezone)
    now = datetime.now(zone)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # Look two days ahead so deadline risks can find a slot to block.
    items = await agenda_items(user, start, start + timedelta(days=3), timezone, include_tasks=False)
    tasks = await store.list_tasks(user, status="open")
    profile = await get_profile(user)
    brief = proactive.build_brief(items, tasks, now, timezone, profile.get("display_name") or "", proactive.work_hours(profile))
    new_alerts = await raise_alerts(user, brief["conflicts"], brief["deadlines_at_risk"], now, timezone)
    return {
        "greeting": brief["greeting"],
        "line": proactive.brief_line(brief),
        "event_count": brief["event_count"],
        "next_event": brief["next_event"],
        "tasks_due_today": len(brief["tasks_due_today"]),
        "free_evening": brief["free_evening"],
        "new_alerts": [{"id": a["id"], "kind": a["kind"], "title": a["title"], "policy": proactive.ALERT_POLICY[a["kind"]]} for a in new_alerts],
    }


@router.get("/api/home")
async def get_home(timezone: str = DEFAULT_TIMEZONE, user: AuthUser = Depends(any_calendar_user)):
    """Everything the Home screen shows: Nico's pose and line, and its bubbles.

    The app asks again every minute, so Nico wakes up, perks up before an
    event and keeps quiet during one without the app knowing the rules.
    """
    zone = zone_for(timezone)
    now = datetime.now(zone)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    items = await agenda_items(user, start, start + timedelta(days=3), timezone, include_tasks=False)
    open_tasks = await store.list_tasks(user, status="open")
    day_tasks = await store.list_tasks(user, status=None, due_before=(start + timedelta(days=1)).isoformat())
    profile = await get_profile(user)
    name = profile.get("display_name") or ""
    brief = proactive.build_brief(items, open_tasks, now, timezone, name, proactive.work_hours(profile))
    await raise_alerts(user, brief["conflicts"], brief["deadlines_at_risk"], now, timezone)
    moment = proactive.nico_moment(items, day_tasks, now, timezone, name,
                                   profile.get("quiet_start"), profile.get("quiet_end"))
    pending = await store.list_inbox(user)
    return {
        **moment,
        "greeting": brief["greeting"],
        "brief": proactive.brief_line(brief),
        "name": name,
        "voice": profile.get("dado_voice") or "cheerful",
        "alerts": len(pending),
        "google_connected": bool(CURRENT_ACCOUNTS.get()),
    }
