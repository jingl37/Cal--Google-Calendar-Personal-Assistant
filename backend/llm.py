"""Gemini client with retry and fallback across Flash tiers."""

import json
import os
import time

from google import genai
from google.genai.errors import APIError

import config  # noqa: F401  (loads .env)

api_key = os.getenv("API_KEY")
if not api_key:
    raise ValueError("API_KEY not found — check your .env file")

# A pinned version eventually stops being offered to new API keys, which looks
# like a broken app. The alias tracks Google's current Flash model instead.
MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
# The full Flash models shed load with 503s and burn free-tier quota with 429s.
# The Lite tier stays available, so fall back to it rather than failing a chat.
MODEL_CHAIN = list(dict.fromkeys([MODEL, "gemini-flash-lite-latest", "gemini-3.1-flash-lite"]))

client = genai.Client(api_key=api_key)


class GeminiUnavailable(Exception):
    """Every model in the chain was overloaded or rate limited."""


def call_gemini(make_call, attempts: int = 2, delay: float = 1.5):
    """Run a Gemini call, retrying overload and then falling back a tier.

    `make_call` takes a model name. Flash returns 503 UNAVAILABLE under load
    and 429 once free-tier quota is gone; both are transient for that model
    but can persist for minutes, so after a brief retry we move down the
    chain to a Lite model rather than failing the user's message.
    """
    last = None
    for model in MODEL_CHAIN:
        for attempt in range(attempts):
            try:
                return make_call(model)
            except APIError as exc:
                status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                if status not in (429, 503, 404):
                    raise
                last = exc
                if status != 404 and attempt < attempts - 1:
                    time.sleep(delay * (attempt + 1))
                if status == 404:
                    break
    raise GeminiUnavailable(str(last))


def clean_json(text):
    """Handle a model response whether it is plain JSON or wrapped in a code block."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text)
