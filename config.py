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
DEFAULT_CURRENCY = os.getenv("DEFAULT_CURRENCY", "EGP")
CYCLE_DAY = int(os.getenv("CYCLE_DAY", "5"))

# Weekend settings: Friday = 4, Saturday = 5 (Standard in Egypt and Gulf region)
# If 5th falls on Friday or Saturday:
# 'previous' -> shift back to Thursday (e.g. 5th Fri -> 4th Thu, 5th Sat -> 3rd Thu)
# 'next' -> shift forward to Sunday (e.g. 5th Fri -> 7th Sun, 5th Sat -> 6th Sun)
WEEKEND_DAYS = [4, 5]  # Friday (4), Saturday (5)
WEEKEND_SHIFT = os.getenv("WEEKEND_SHIFT", "next").lower()

# Daily notification check hour (24-hour format, e.g. 9 for 09:00 AM)
NOTIFICATION_HOUR = int(os.getenv("NOTIFICATION_HOUR", "9"))
NOTIFICATION_MINUTE = int(os.getenv("NOTIFICATION_MINUTE", "0"))

# AI Summary Configuration (Optional — falls back to Smart Built-In Analyzer if unset)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
