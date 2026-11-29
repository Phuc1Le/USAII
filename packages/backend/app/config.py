import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy.engine import URL

# Process/container environment wins, then service-local overrides, then root.
load_dotenv(Path(__file__).resolve().parents[1] / '.env')
if len(Path(__file__).resolve().parents) > 3:
    load_dotenv(Path(__file__).resolve().parents[3] / '.env')

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./app.db")
if os.environ.get("POSTGRES_HOST"):
    # Compose supplies separate credentials, avoiding duplicated passwords and
    # handling reserved URL characters (e.g. @, :, /, %) correctly.
    DATABASE_URL = URL.create(
        "postgresql+psycopg2",
        username=os.environ.get("POSTGRES_USER", "postgres"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        database=os.environ.get("POSTGRES_DB", "usaii"),
    ).render_as_string(hide_password=False)
AGENT_URL = os.environ.get("AGENT_URL", "http://localhost:8001")
USE_MOCK_AGENT = os.environ.get("USE_MOCK_AGENT", "").lower() == "true"
CHAT_SUMMARY_TRIGGER = int(os.environ.get("CHAT_SUMMARY_TRIGGER", "6"))
CHAT_SUMMARY_KEEP = int(os.environ.get("CHAT_SUMMARY_KEEP", "3"))
CHAT_SUMMARY_RE_EVERY = int(os.environ.get("CHAT_SUMMARY_RE_EVERY", "2"))
DECISION_SEARCH_MIN_SCORE = float(os.environ.get("DECISION_SEARCH_MIN_SCORE", "0.5"))

# Comma-separated list of browser origins allowed to call this API. The default
# covers a local Vite dev server; a deployed frontend must be added here.
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "ALLOWED_ORIGINS",
        "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,http://127.0.0.1:5174",
    ).split(",")
    if origin.strip()
]

# Shared secret the agent service sends on /internal/* calls. Those routes expose
# project data with no user check, so they must not be reachable from the internet.
# Empty means "not configured" — the routes stay open and startup logs a warning,
# so local development keeps working without extra setup.
INTERNAL_API_TOKEN = os.environ.get("INTERNAL_API_TOKEN", "")

# Key the login tokens are signed with. Anyone holding it can mint a token for
# any account, so it must not be committed and must differ per environment.
# Empty in dev falls back to a fixed dev-only value; startup warns about it.
JWT_SECRET = os.environ.get("JWT_SECRET", "")

JWT_ALGORITHM = "HS256"
# How long a login lasts before the user has to sign in again
JWT_EXPIRE_MINUTES = int(os.environ.get("JWT_EXPIRE_MINUTES", str(60 * 24 * 7)))
