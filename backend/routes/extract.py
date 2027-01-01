"""Plans from a shared message or screenshot, as cards to say yes to."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

import capture
import store
from config import DEFAULT_TIMEZONE
from deps import any_calendar_user
from routes.common import zone_for
from routes.events import check_time, load_user_facts
from schedule_import import MAX_SCHEDULE_SIZE, SUPPORTED_SCHEDULE_TYPES, image_urls
from supabase_store import AuthUser

router = APIRouter()
MAX_TEXT = 12_000


def _same(card: dict) -> tuple:
    payload = card.get("payload") or {}
    return card["kind"], (payload.get("title") or "").lower(), payload.get("start") or payload.get("due_at")


async def offer(user: AuthUser, plans: list[dict], timezone: str) -> tuple[list[dict], list[dict]]:
    """Save plans as cards to say yes to: (new ones, ones that were already waiting)."""
    waiting = {_same(card): card for card in await store.list_inbox(user)}
    new, known = [], []
    for card in filter(None, (capture.to_card(plan, timezone) for plan in plans)):
        if _same(card) in waiting:
            known.append(waiting[_same(card)])
            continue
        payload = card["payload"]
        if card["kind"] == "proposed_event" and not payload.get("all_day"):
            try:
                await check_time(user, payload["start"], payload["end"], timezone, payload["location"])
            except HTTPException as exc:
                if isinstance(exc.detail, dict):
                    card["body"] += f' {exc.detail["reason"]}'
        saved = await store.create_inbox_item(user, **card)
        waiting[_same(card)] = saved
        new.append(saved)
    return new, known


@router.post("/api/extract")
async def extract(text: str = Form(""), file: UploadFile | None = File(None), timezone: str = Form(DEFAULT_TIMEZONE),
                  user: AuthUser = Depends(any_calendar_user)):
    """Read a message once and propose what's in it. The message is not saved or logged."""
    zone_for(timezone)
    if len(text) > MAX_TEXT:
        raise HTTPException(status_code=413, detail="That's a long one. Share just the part with the plan.")
    images = []
    if file:
        if (file.content_type or "") not in SUPPORTED_SCHEDULE_TYPES:
            raise HTTPException(status_code=415, detail="I can read photos (JPG, PNG or WEBP) and PDFs. Try one of those.")
        data = await file.read(MAX_SCHEDULE_SIZE + 1)
        if not data or len(data) > MAX_SCHEDULE_SIZE:
            raise HTTPException(status_code=413, detail="That file is too big. Keep it under 15 MB.")
        try:
            images = await run_in_threadpool(image_urls, data, file.content_type)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="I couldn't open that PDF. Try another file, or a photo of it.") from exc
    if not text.strip() and not images:
        raise HTTPException(status_code=422, detail="Paste a message or choose a screenshot first.")
    try:
        plans = await run_in_threadpool(capture.find_plans, text, images, timezone)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="I couldn't make sense of that one. Try again, or add it by hand.") from exc
    except Exception as exc:  # the reason may quote the message, so it isn't passed on
        raise HTTPException(status_code=503, detail="Lately is busy right now. Try again in a moment.") from exc

    await load_user_facts(user)
    items, _ = await offer(user, plans, timezone)
    return {"items": items, "found": len(plans)}
