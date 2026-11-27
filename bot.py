import logging
import sys
from datetime import time
import pytz
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    filters,
    ContextTypes
)

from config import (
    TELEGRAM_BOT_TOKEN,
    NOTIFICATION_HOUR,
    NOTIFICATION_MINUTE,
    ALLOWED_USER_ID
)
from database import init_db
from handlers.start import start_command, help_command, is_authorized
from handlers.cycle_setup import get_cycle_setup_handler
from handlers.transactions import (
    get_transaction_flow_handler,
    handle_quick_message,
    quick_expense_command,
    quick_credit_command,
    check_balance_command,
    handle_undo_callback
)
from handlers.dashboard import (
    show_current_dashboard,
    show_specific_cycle_dashboard,
    handle_month_selector,
    handle_chart_request,
    handle_spending_insights
)
from handlers.statement import (
    show_statement_menu,
    handle_statement_callbacks,
    handle_csv_export
)
from handlers.settings import (
    show_settings_menu,
    handle_settings_callbacks,
    custom_currency_input,
    CURRENCY_INPUT
)
from scheduler import daily_cycle_check

# Configure Logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

async def generic_callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Central router for inline callback queries."""
    if not is_authorized(update):
        await update.callback_query.answer("⛔ Unauthorized", show_alert=True)
        return

    data = update.callback_query.data
    logger.info(f"Callback received: {data}")

    if data.startswith("undo_"):
        await handle_undo_callback(update, context)
    elif data.startswith("chart_"):
        await handle_chart_request(update, context)
    elif data.startswith("stmt_") or data.startswith("stmtpage_"):
        await handle_statement_callbacks(update, context)
    elif data.startswith("csv_"):
        await handle_csv_export(update, context)
    elif data.startswith("tips_"):
        await handle_spending_insights(update, context)
    elif data.startswith("view_dash_"):
        cycle_id = int(data.replace("view_dash_", ""))
        await show_specific_cycle_dashboard(update, context, cycle_id)
    elif data == "choose_month_dash":
        await handle_month_selector(update, context)
    elif data in ["set_currency", "set_shift_rule", "set_notify_hour", "back_to_settings", "back_to_menu"] or \
         data.startswith("curr_set_") or data.startswith("shift_to_") or data.startswith("hour_set_"):
        await handle_settings_callbacks(update, context)
    else:
        await update.callback_query.answer()

async def button_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Routes messages sent by pressing the main reply keyboard buttons."""
    if not is_authorized(update):
        return

    text = update.message.text.strip()
    if text == "📊 Dashboard":
        await show_current_dashboard(update, context)
    elif text == "💰 Balance":
        await check_balance_command(update, context)
    elif text == "📜 Detailed Statement":
        await show_statement_menu(update, context)
    elif text == "📅 Select Month":
        await handle_month_selector(update, context)
    elif text == "💡 Spending Insights":
        await handle_spending_insights(update, context)
    elif text == "⚙️ Settings":
        await show_settings_menu(update, context)
    elif text == "❓ Help & Shortcuts":
        await help_command(update, context)
    else:
        # Pass to quick transaction message parser
        await handle_quick_message(update, context)

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Log errors caused by updates."""
    logger.error("Exception while handling an update:", exc_info=context.error)

def main():
    """Initializes and runs the Salary Tracker Telegram bot."""
    print("=" * 60)
    print("💼 Starting Salary Tracker Telegram Bot...")
    print("=" * 60)

    # 1. Initialize SQLite Database
    init_db()
    print("✅ Database initialized successfully.")

    # 2. Check Bot Token
    if not TELEGRAM_BOT_TOKEN:
        print("\n❌ ERROR: TELEGRAM_BOT_TOKEN is not set!")
        print("Please create a .env file based on .env.example and insert your bot token from @BotFather.\n")
        sys.exit(1)

    # 3. Build Application
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    # 4. Register Conversation Handlers
    cycle_setup_handler = get_cycle_setup_handler()
    app.add_handler(cycle_setup_handler)

    transaction_flow_handler = get_transaction_flow_handler()
    app.add_handler(transaction_flow_handler)

    currency_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(handle_settings_callbacks, pattern="^curr_set_custom$")],
        states={
            CURRENCY_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, custom_currency_input)]
        },
        fallbacks=[CommandHandler("cancel", lambda u, c: ConversationHandler.END)],
        allow_reentry=True
    )
    app.add_handler(currency_conv_handler)

    # 5. Register Command Handlers
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("balance", check_balance_command))
    app.add_handler(CommandHandler("dashboard", show_current_dashboard))
    app.add_handler(CommandHandler("statement", show_statement_menu))
    app.add_handler(CommandHandler("export", handle_csv_export))
    app.add_handler(CommandHandler("settings", show_settings_menu))
    app.add_handler(CommandHandler("e", quick_expense_command))
    app.add_handler(CommandHandler("c", quick_credit_command))

    # 6. Register Central Callback Query Router
    app.add_handler(CallbackQueryHandler(generic_callback_router))

    # 7. Register Reply Keyboard & Message Router
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, button_router))

    # 8. Register Error Handler
    app.add_error_handler(error_handler)

    # 9. Setup Daily Notification Job in JobQueue
    if app.job_queue:
        notification_time = time(hour=NOTIFICATION_HOUR, minute=NOTIFICATION_MINUTE)
        app.job_queue.run_daily(
            daily_cycle_check,
            time=notification_time,
            name="daily_cycle_check"
        )
        print(f"⏰ Daily cycle check scheduled at {NOTIFICATION_HOUR:02d}:{NOTIFICATION_MINUTE:02d} daily.")
    else:
        print("⚠️ Warning: JobQueue is not available. Scheduled daily alerts won't fire automatically.")

    print(f"🚀 Bot is running and polling for updates! Press Ctrl+C to stop.")
    if ALLOWED_USER_ID:
        print(f"🔒 Secured: Authorized user ID is set to {ALLOWED_USER_ID}.")
    else:
        print("🔓 Notice: ALLOWED_USER_ID is not set in .env. The bot will accept commands from anyone.")

    app.run_polling()

if __name__ == "__main__":
    main()
