import logging
import sys
from telegram import Update, MenuButtonWebApp, WebAppInfo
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
    ALLOWED_USER_ID,
    PORT,
    WEB_APP_URL
)
from database import init_db, is_postgres
from handlers.start import start_command, help_command, app_command, pin_command, is_authorized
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
    handle_trend_chart_request,
    handle_spending_insights,
    handle_ai_summary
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
    custom_cycle_day_input,
    CURRENCY_INPUT,
    CYCLE_DAY_INPUT
)
from handlers.savings import (
    show_savings_menu,
    handle_savings_callbacks,
    get_savings_flow_handler
)
from handlers.extras import (
    handle_media_entry,
    budgets_command,
    installments_command,
    lent_command,
    borrowed_command,
    ious_command,
    handle_iou_settle_callback,
)
from scheduler import start_scheduler_task
from web_app import start_web_server_in_background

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
    elif data == "trend_chart":
        await handle_trend_chart_request(update, context)
    elif data.startswith("iousettle_"):
        await handle_iou_settle_callback(update, context)
    elif data.startswith("stmt_") or data.startswith("stmtpage_"):
        await handle_statement_callbacks(update, context)
    elif data.startswith("csv_"):
        await handle_csv_export(update, context)
    elif data.startswith("tips_"):
        await handle_spending_insights(update, context)
    elif data.startswith("aisum_"):
        cycle_id = int(data.replace("aisum_", ""))
        await handle_ai_summary(update, context, cycle_id=cycle_id)
    elif data.startswith("sav_collect_") or data == "sav_undo_last" or data.startswith("savecyc_"):
        await handle_savings_callbacks(update, context)
    elif data.startswith("view_dash_"):
        cycle_id = int(data.replace("view_dash_", ""))
        await show_specific_cycle_dashboard(update, context, cycle_id)
    elif data == "choose_month_dash":
        await handle_month_selector(update, context)
    elif data in ["set_currency", "set_cycle_day", "set_shift_rule", "set_notify_hour", "back_to_settings", "back_to_menu"] or \
         data.startswith("curr_set_") or data.startswith("cday_set_") or data.startswith("wrule_") or data.startswith("shift_to_") or data.startswith("hour_set_"):
        await handle_settings_callbacks(update, context)
    else:
        await update.callback_query.answer()

async def button_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Routes messages sent by pressing the main reply keyboard buttons."""
    if not is_authorized(update):
        return

    text = update.message.text.strip()
    if text == "📱 Open App":
        await app_command(update, context)
    elif text == "📊 Dashboard":
        await show_current_dashboard(update, context)
    elif text == "💰 Balance":
        await check_balance_command(update, context)
    elif text == "📜 Detailed Statement":
        await show_statement_menu(update, context)
    elif text == "📅 Select Month":
        await handle_month_selector(update, context)
    elif text == "💡 Spending Insights":
        await handle_spending_insights(update, context)
    elif text == "🤖 AI Summary":
        await handle_ai_summary(update, context)
    elif text == "🏦 Savings":
        await show_savings_menu(update, context)
    elif text == "⚙️ Settings":
        await show_settings_menu(update, context)
    elif text == "❓ Help & Shortcuts":
        await help_command(update, context)
    else:
        await handle_quick_message(update, context)

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Log errors caused by updates."""
    logger.error("Exception while handling an update:", exc_info=context.error)

async def on_post_init(app):
    """Starts the daily cycle scheduler and configures the Telegram Mini App menu button."""
    await start_scheduler_task(app)
    if WEB_APP_URL.startswith("https://"):
        try:
            await app.bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="📱 App", web_app=WebAppInfo(url=WEB_APP_URL))
            )
            logger.info(f"📱 Telegram Mini App Menu Button configured: {WEB_APP_URL}")
        except Exception as e:
            logger.warning(f"Could not set Mini App menu button: {e}")

def main():
    """Initializes and runs both the Web App server and the Telegram bot."""
    print("=" * 60)
    print("💼 Starting Salary Tracker Bot & Web App...")
    print("=" * 60)

    # 1. Initialize Database (PostgreSQL if DATABASE_URL set, else SQLite)
    init_db()
    db_mode = "PostgreSQL (Cloud Permanent)" if is_postgres() else "SQLite (Local)"
    print(f"✅ Database initialized ({db_mode}).")

    # 2. Start Embedded Web App / PWA / Healthcheck Server
    start_web_server_in_background(PORT)
    print(f"🌐 Web App & Mini App server listening on port {PORT}")

    # 3. Check Bot Token
    if not TELEGRAM_BOT_TOKEN:
        print("\n⚠️ TELEGRAM_BOT_TOKEN is not set! Running Web App only on http://localhost:" + str(PORT))
        import threading
        threading.Event().wait()
        return

    # 4. Build Telegram Application
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).post_init(on_post_init).build()

    # 5. Register Conversation Handlers
    app.add_handler(get_cycle_setup_handler())
    app.add_handler(get_transaction_flow_handler())
    app.add_handler(get_savings_flow_handler())

    currency_conv_handler = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(handle_settings_callbacks, pattern="^curr_set_custom$"),
            CallbackQueryHandler(handle_settings_callbacks, pattern="^cday_set_custom$"),
        ],
        states={
            CURRENCY_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, custom_currency_input)],
            CYCLE_DAY_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, custom_cycle_day_input)],
        },
        fallbacks=[CommandHandler("cancel", lambda u, c: ConversationHandler.END)],
        allow_reentry=True,
        per_message=False
    )
    app.add_handler(currency_conv_handler)

    # 6. Register Command Handlers
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("app", app_command))
    app.add_handler(CommandHandler("pin", pin_command))
    app.add_handler(CommandHandler("balance", check_balance_command))
    app.add_handler(CommandHandler("dashboard", show_current_dashboard))
    app.add_handler(CommandHandler("trend", handle_trend_chart_request))
    app.add_handler(CommandHandler("savings", show_savings_menu))
    app.add_handler(CommandHandler("budgets", budgets_command))
    app.add_handler(CommandHandler("budget", budgets_command))
    app.add_handler(CommandHandler("installments", installments_command))
    app.add_handler(CommandHandler("installment", installments_command))
    app.add_handler(CommandHandler("ious", ious_command))
    app.add_handler(CommandHandler("lent", lent_command))
    app.add_handler(CommandHandler("borrowed", borrowed_command))
    app.add_handler(CommandHandler("aisummary", handle_ai_summary))
    app.add_handler(CommandHandler("ai", handle_ai_summary))
    app.add_handler(CommandHandler("statement", show_statement_menu))
    app.add_handler(CommandHandler("export", handle_csv_export))
    app.add_handler(CommandHandler("settings", show_settings_menu))
    app.add_handler(CommandHandler("e", quick_expense_command))
    app.add_handler(CommandHandler("c", quick_credit_command))

    # 7. Register Routers & Error Handler
    app.add_handler(CallbackQueryHandler(generic_callback_router))
    app.add_handler(MessageHandler(filters.PHOTO | filters.VOICE | filters.AUDIO, handle_media_entry))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, button_router))
    app.add_error_handler(error_handler)

    print("🚀 Bot is running and polling for updates! Press Ctrl+C to stop.")
    if ALLOWED_USER_ID:
        print(f"🔒 Secured: Authorized user ID is set to {ALLOWED_USER_ID}.")
    else:
        print("🌍 Multi-user open mode: Any Telegram user or Web user has their own isolated data.")

    app.run_polling()

if __name__ == "__main__":
    main()
