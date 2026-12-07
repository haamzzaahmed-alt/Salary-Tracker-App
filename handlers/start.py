import logging
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from telegram.ext import ContextTypes
from config import ALLOWED_USER_ID, WEB_APP_URL, PORT, DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from database import get_or_create_user_settings, set_user_web_pin
from keyboards import get_main_menu_keyboard
from web_app import create_session_token

logger = logging.getLogger(__name__)

def is_authorized(update: Update) -> bool:
    """Check if the sender is authorized to use the bot."""
    if not update.effective_user:
        return False
    if ALLOWED_USER_ID is None:
        # If no user ID configured, allow first user or notify
        return True
    return update.effective_user.id == ALLOWED_USER_ID

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles the /start command."""
    user = update.effective_user
    if not is_authorized(update):
        await update.message.reply_text(
            f"⛔ *Unauthorized Access*\n\n"
            f"This bot is a private personal salary tracker.\n"
            f"Your Telegram User ID is: `{user.id}`\n\n"
            f"To authorize yourself, add this ID to your `.env` file as:\n"
            f"`ALLOWED_USER_ID={user.id}`",
            parse_mode="Markdown"
        )
        return

    # Ensure settings exist
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
    weekend_shift = settings.get("weekend_shift", WEEKEND_SHIFT)
    if weekend_shift == "none" or weekend_rule == "none":
        rule_note = "exact calendar date"
    else:
        wk = "Sat/Sun" if weekend_rule == "sat_sun" else "Fri/Sat"
        dir_lbl = "previous" if weekend_shift == "previous" else "next"
        rule_note = f"shifts to {dir_lbl} business day if {wk}"

    welcome_text = (
        f"👋 *Welcome, {user.first_name}! Your Personal Salary Tracker is Ready.*\n\n"
        f"📅 *Salary Cycle:* Starts Day {cycle_day} of every month ({rule_note}).\n"
        f"💱 *Current Currency:* `{currency}`\n\n"
        f"💡 Tap *⚙️ Settings* anytime to customize your start day (1–28), weekend rule, or currency.\n\n"
        f"⚡ *Quick Fast-Track Entry (Type anytime):*\n"
        f"• `50 coffee` → Logs 50 {currency} expense\n"
        f"• `-120 groceries` → Logs 120 {currency} expense\n"
        f"• `+500 bonus` → Logs 500 {currency} credit\n\n"
        f"Use the menu buttons below to manage your cycle, view your dashboard, or see full statements!"
    )

    await update.message.reply_text(
        welcome_text,
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown"
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays detailed help and shortcut instructions."""
    if not is_authorized(update):
        return

    help_text = (
        "📖 *Salary Tracker — Help & Shortcuts Guide*\n\n"
        "✨ *1. Fast Adding (Direct Messages):*\n"
        "You don't need to navigate menus to add expenses! Simply send:\n"
        "• `<amount> <note>` (e.g. `45 Starbucks`)\n"
        "• `-<amount> <note>` (e.g. `-150 Uber ride`)\n"
        "• `+<amount> <note>` (e.g. `+300 Freelance task`)\n"
        "• `credit 200 Refund` (for income/credit)\n\n"
        "🔄 *Remaining balance is recalculated instantly after every entry!*\n\n"
        "🎯 *2. Salary Cycle Logic:*\n"
        "• Choose any salary start day from Day 1 to Day 28 in *⚙️ Settings* or during cycle setup.\n"
        "• Optionally auto-shift weekends (Sat/Sun or Fri/Sat) to the previous or next business day, or keep the exact date.\n"
        "• At the start of each cycle, set your salary and fixed expenses (Rent, Bills, etc.).\n"
        "• The remaining amount becomes your discretionary spending budget!\n\n"
        "📊 *3. Analytics & Savings:*\n"
        "• Check *📊 Dashboard* anytime to see where your money goes.\n"
        "• View your *#1 Highest Expense Category* to discover where to cut spending.\n"
        "• Tap *📈 Send Visual Chart* for a beautiful pie & bar breakdown.\n\n"
        "• `50 cash coffee` — Log from Cash wallet (`atm 2000` moves Card → Cash)\n"
        "• `lent Ahmed 500 cash` — Track money lent/borrowed\n"
        "• Send a 📷 *Receipt Photo* or 🎤 *Voice Note* — AI logs it automatically!\n\n"
        "⚙️ *4. Commands:*\n"
        "• `/start` — Open main menu\n"
        "• `/balance` — Check remaining, Card & Cash balances\n"
        "• `/dashboard` — View current cycle overview\n"
        "• `/trend` — View 6-month Spent vs. Saved chart\n"
        "• `/savings` — Open Cumulative Savings Vault\n"
        "• `/budgets` — Set monthly category spending caps\n"
        "• `/installments` — Track installments & countdown\n"
        "• `/ious` — Track money lent & borrowed\n"
        "• `/aisummary` — Get AI financial summary & savings plan\n"
        "• `/newcycle` — Setup new salary & fixed expenses\n"
        "• `/statement` — View itemized transactions\n"
        "• `/export` — Download CSV of current cycle\n"
        "• `/app` — Open Web App / Phone PWA link\n"
        "• `/pin 1234` — Set PIN for browser login\n"
        "• `/help` — Show this message"
    )
    await update.message.reply_text(
        help_text,
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown"
    )

async def app_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sends a 1-tap Telegram Mini App button and browser/PWA login link."""
    if not is_authorized(update):
        return

    user = update.effective_user
    get_or_create_user_settings(user.id)
    magic_token = create_session_token(user.id, ttl_seconds=7 * 86400)

    if WEB_APP_URL.startswith("https://"):
        magic_url = f"{WEB_APP_URL}/?t={magic_token}"
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("📱 Open App Inside Telegram", web_app=WebAppInfo(url=WEB_APP_URL))],
            [InlineKeyboardButton("🌐 Open in Phone Browser (Add to Home Screen)", url=magic_url)]
        ])
        msg = (
            f"📱 *Salary Tracker App — Synced Everywhere*\n\n"
            f"• Tap *Open App Inside Telegram* for instant access here.\n"
            f"• Or tap *Open in Phone Browser* → *Share / Menu → Add to Home Screen* to install it as a standalone phone app!\n\n"
            f"🔐 Your browser PIN login ID is `{user.id}` (set a PIN anytime with `/pin 1234`)."
        )
        await update.message.reply_text(msg, reply_markup=keyboard, parse_mode="Markdown")
    else:
        local_url = f"http://localhost:{PORT}/?t={magic_token}"
        msg = (
            f"📱 *Salary Tracker Web App*\n\n"
            f"Your local app server is running at:\n`{local_url}`\n\n"
            f"💡 Once you deploy to the cloud (Render / Koyeb / VPS) and set `WEB_APP_URL=https://...`, "
            f"this command will also give you an instant *Open Inside Telegram* Mini App button and installable phone PWA link!"
        )
        await update.message.reply_text(msg, parse_mode="Markdown")

async def pin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sets the user's personal Web App login PIN (/pin 1234)."""
    if not is_authorized(update):
        return

    user = update.effective_user
    args = context.args
    if not args or len(args[0].strip()) < 4:
        await update.message.reply_text(
            "🔐 Usage: `/pin 1234` (at least 4 characters).\n"
            f"Then log in from any browser using ID `{user.id}` and your PIN.",
            parse_mode="Markdown"
        )
        return

    pin = args[0].strip()
    set_user_web_pin(user.id, pin)
    await update.message.reply_text(
        f"✅ *Web App PIN saved!*\n\n"
        f"You can now sign in from any browser using:\n"
        f"• ID: `{user.id}`\n"
        f"• PIN: _(the one you just set)_",
        parse_mode="Markdown"
    )
