import logging
from telegram import Update
from telegram.ext import ContextTypes
from config import ALLOWED_USER_ID
from database import get_or_create_user_settings
from keyboards import get_main_menu_keyboard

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
    currency = settings.get("currency", "EGP")

    welcome_text = (
        f"👋 *Welcome, {user.first_name}! Your Personal Salary Tracker is Ready.*\n\n"
        f"📅 *Salary Cycle:* Day 5 of every month (adjusted if Friday/Saturday).\n"
        f"💱 *Current Currency:* `{currency}`\n\n"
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
        "• The cycle runs around Day 5 of each month.\n"
        "• If Day 5 is Friday or Saturday, it automatically shifts to business day (Thursday).\n"
        "• At the start of each cycle, set your salary and fixed expenses (Rent, Bills, etc.).\n"
        "• The remaining amount becomes your discretionary spending budget!\n\n"
        "📊 *3. Analytics & Savings:*\n"
        "• Check *📊 Dashboard* anytime to see where your money goes.\n"
        "• View your *#1 Highest Expense Category* to discover where to cut spending.\n"
        "• Tap *📈 Send Visual Chart* for a beautiful pie & bar breakdown.\n\n"
        "⚙️ *4. Commands:*\n"
        "• `/start` — Open main menu\n"
        "• `/balance` — Check remaining balance\n"
        "• `/dashboard` — View current cycle overview\n"
        "• `/newcycle` — Setup new salary & fixed expenses\n"
        "• `/statement` — View itemized transactions\n"
        "• `/export` — Download CSV of current cycle\n"
        "• `/help` — Show this message"
    )
    await update.message.reply_text(
        help_text,
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown"
    )
