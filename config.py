import os
from pathlib import Path
from dotenv import load_dotenv

# Base Directory
BASE_DIR = Path(__file__).resolve().parent

# Load .env file
load_dotenv(BASE_DIR / ".env")

# Telegram Bot Configuration
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
# Allowed user ID for security (optional but strongly recommended for personal finances)
ALLOWED_USER_ID = os.getenv("ALLOWED_USER_ID", "").strip()
ALLOWED_USER_ID = int(ALLOWED_USER_ID) if ALLOWED_USER_ID.isdigit() else None

# Database Configuration
custom_db_path = os.getenv("DB_PATH", "").strip()
DB_PATH = Path(custom_db_path) if custom_db_path else (BASE_DIR / "salary_tracker.db")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

# Web App / Mini App Configuration
PORT = int(os.getenv("PORT", "8080"))
WEB_APP_URL = (os.getenv("WEB_APP_URL", "") or os.getenv("RENDER_EXTERNAL_URL", "")).strip().rstrip("/")
WEB_APP_SECRET = os.getenv("WEB_APP_SECRET", "").strip()

# Financial & Cycle Defaults
DEFAULT_CURRENCY = os.getenv("DEFAULT_CURRENCY", "USD")
DEFAULT_LANGUAGE = os.getenv("DEFAULT_LANGUAGE", "en").strip().lower() or "en"
CYCLE_DAY = int(os.getenv("CYCLE_DAY", "1"))

# Separate Owner / Admin Dashboard Password (for /admin route)
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()

# Weekend adjustment settings:
# WEEKEND_RULE: 'none' (exact calendar date), 'sat_sun' (Saturday & Sunday), 'fri_sat' (Friday & Saturday)
# WEEKEND_SHIFT: 'none' (no shift), 'previous' (preceding business day), 'next' (following business day)
WEEKEND_RULE = os.getenv("WEEKEND_RULE", "sat_sun").lower()
WEEKEND_SHIFT = os.getenv("WEEKEND_SHIFT", "none").lower()

# Daily notification check hour (24-hour format, e.g. 9 for 09:00 AM)
NOTIFICATION_HOUR = int(os.getenv("NOTIFICATION_HOUR", "9"))
NOTIFICATION_MINUTE = int(os.getenv("NOTIFICATION_MINUTE", "0"))

# AI Summary Configuration (Optional — falls back to Smart Built-In Analyzer if unset)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"

def get_gemini_models():
    """Return prioritized Gemini model IDs, falling back cleanly if a model is retired."""
    candidates = [GEMINI_MODEL, "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-flash-latest"]
    seen = []
    for m in candidates:
        if m and m not in seen:
            seen.append(m)
    return seen
