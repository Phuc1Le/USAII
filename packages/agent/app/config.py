from pathlib import Path
import os
from dotenv import load_dotenv


# Same precedence as the backend: process > service-local .env > root .env.
load_dotenv(Path(__file__).resolve().parents[1] / '.env')
if len(Path(__file__).resolve().parents) > 3:
    load_dotenv(Path(__file__).resolve().parents[3] / '.env')

GEMINI_API_KEY = ""
SERP_API_KEY = ""
GEMINI_MODEL = "gemini-3.6-flash"
EMBEDDING_MODEL = "gemini-embedding-001"
CHAT_HISTORY_LIMIT = 20
CHAT_HISTORY_ESTIMATED_TOKEN_BUDGET = 4000
CLARITY_THRESHOLD = 0.7
CHAT_SUMMARY_TRIGGER = 6
CHAT_SUMMARY_KEEP = 3
CHAT_SUMMARY_RE_EVERY = 2
BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8000")
# Sent as X-Internal-Token on every backend /internal/* call. Must match the
# backend's INTERNAL_API_TOKEN; empty means the backend has it disabled too.
INTERNAL_API_TOKEN = os.environ.get("INTERNAL_API_TOKEN", "")

def _int_from_env(name: str, default: int) -> int:
    import os

    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc


def _float_from_env(name: str, default: float) -> float:
    import os

    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number") from exc


def _load_settings() -> None:
    import os
    import sys

    global GEMINI_API_KEY, SERP_API_KEY, GEMINI_MODEL, CHAT_HISTORY_LIMIT, CLARITY_THRESHOLD
    global CHAT_SUMMARY_TRIGGER, CHAT_SUMMARY_KEEP, CHAT_SUMMARY_RE_EVERY
    global EMBEDDING_MODEL

    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    if not GEMINI_API_KEY and "pytest" not in sys.modules:
        raise RuntimeError("GEMINI_API_KEY is required to start the agent service")
    # Optional: only web_search needs it, so a missing key must not take down
    # the whole agent service (every other route works fine without it).
    SERP_API_KEY = os.environ.get("SERP_API_KEY", "")
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL", GEMINI_MODEL)
    EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", EMBEDDING_MODEL)
    CHAT_HISTORY_LIMIT = _int_from_env("CHAT_HISTORY_LIMIT", CHAT_HISTORY_LIMIT)
    CLARITY_THRESHOLD = _float_from_env("CLARITY_THRESHOLD", CLARITY_THRESHOLD)
    CHAT_SUMMARY_TRIGGER = _int_from_env("CHAT_SUMMARY_TRIGGER", CHAT_SUMMARY_TRIGGER)
    CHAT_SUMMARY_KEEP = _int_from_env("CHAT_SUMMARY_KEEP", CHAT_SUMMARY_KEEP)
    CHAT_SUMMARY_RE_EVERY = _int_from_env("CHAT_SUMMARY_RE_EVERY", CHAT_SUMMARY_RE_EVERY)


_load_settings()
