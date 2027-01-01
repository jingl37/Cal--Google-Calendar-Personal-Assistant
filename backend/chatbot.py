"""Lately API entry point.

Render starts this with `uvicorn chatbot:app`. Each area of the API lives in
its own module under routes/.
"""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import config  # noqa: F401  (loads .env before anything reads settings)
import alerts
from routes import (
    accounts, actions, brief, chat, conversations, device_calendar, devices, events, extract, google_push, ideas, inbox, memory,
    profile, schedule, tasks, voice,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    worker = asyncio.create_task(alerts.run_forever()) if config.ALERTS_ENABLED else None
    yield
    if worker:
        worker.cancel()


app = FastAPI(title="Lately API", lifespan=lifespan)

# Let the local Vite app and the deployed frontend call this API. The iPhone
# app is not a browser, so CORS doesn't apply to it.
allowed_origins = [
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8081",  # Expo web preview
]
if config.FRONTEND_URL:
    allowed_origins.append(config.FRONTEND_URL)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# device_calendar goes before accounts, whose /{account_id} paths would catch "device".
for module in (profile, device_calendar, accounts, events, tasks, inbox, actions, brief, conversations, schedule, chat,
               devices, extract, google_push, ideas, memory, voice):
    app.include_router(module.router)


@app.get("/test")
async def test():
    # Small health-check route used to confirm the backend is running.
    return {"ok": True}
