"""Send notifications to phones through Expo's push service.

https://docs.expo.dev/push-notifications/sending-notifications/
"""

import logging
import time

import httpx

import store

log = logging.getLogger("lately.push")

URL = "https://exp.host/--/api/v2/push/"
RECEIPTS_AFTER = 15 * 60  # seconds; Expo knows by then whether Apple took it
_waiting: list[tuple[float, str, str]] = []  # (check at, ticket id, token)


async def _post(path: str, body):
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(URL + path, json=body, headers={"Accept": "application/json"})
    response.raise_for_status()
    return response.json().get("data")


async def _note_error(token: str, result: dict):
    error = (result.get("details") or {}).get("error")
    log.warning("A push was refused: %s", error or result.get("message"))
    if error == "DeviceNotRegistered":
        await store.forget_push_token(token)


async def send(tokens: list[str], title: str, body: str, url: str, ttl: int, collapse: str | None = None) -> bool:
    """Send one notification to each phone. True if Expo accepted any of them."""
    message = {"title": title, "body": body, "sound": "default", "ttl": ttl, "data": {"url": url}}
    if collapse:  # a repeat replaces the one already showing
        message |= {"collapseId": collapse, "tag": collapse}
    accepted = False
    for at in range(0, len(tokens), 100):
        batch = tokens[at:at + 100]
        for token, ticket in zip(batch, await _post("send", [{**message, "to": t} for t in batch])):
            if ticket.get("status") == "ok":
                accepted = True
                _waiting.append((time.time() + RECEIPTS_AFTER, ticket["id"], token))
            else:
                await _note_error(token, ticket)
    return accepted


async def check_receipts():
    """Find out about phones that no longer have Lately, and stop sending to them."""
    now = time.time()
    ready = [w for w in _waiting if w[0] <= now][:1000]
    if not ready:
        return
    receipts = await _post("getReceipts", {"ids": [ticket for _, ticket, _ in ready]}) or {}
    for entry in ready:
        _waiting.remove(entry)
        receipt = receipts.get(entry[1]) or {}
        if receipt.get("status") == "error":
            await _note_error(entry[2], receipt)
