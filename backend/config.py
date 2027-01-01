"""Settings shared by every backend module.

Importing this first loads the root .env, so modules that read settings at
import time (Supabase, the model client) see them.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR.parent / ".env")

DEFAULT_TIMEZONE = "America/Toronto"

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
# The iPhone app signs in to Google with its own iOS OAuth client.
GOOGLE_IOS_CLIENT_ID = os.getenv("GOOGLE_IOS_CLIENT_ID", "")

FRONTEND_URL = os.getenv("FRONTEND_URL", "").rstrip("/")

TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY", "")

# This backend's own https address. Set it on Render so Google can send change
# notices; without it Lately still syncs whenever the app is open.
PUBLIC_API_URL = os.getenv("PUBLIC_API_URL", "").rstrip("/")

# Sends notifications while the app is closed. Turn this on in one always-on
# server only: two servers would each send every alert.
ALERTS_ENABLED = os.getenv("ALERTS_ENABLED", "").lower() in ("1", "true", "yes")
