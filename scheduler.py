import asyncio
import logging
from datetime import date, datetime, timedelta
from telegram import InlineKeyboardMarkup, InlineKeyboardButton, Bot
from config import ALLOWED_USER_ID, DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from cycle_manager import get_active_cycle, get_month_name
from database import (
    get_or_create_user_settings,
    get_all_users,
    update_user_setting,
    get_cycle_by_month,
    get_cycle_summary
)
from charts import generate_monthly_chart
from handlers.dashboard import format_dashboard_text
from ai_summary import generate_ai_summary_async

logger = logging.getLogger(__name__)

async def check_user_cycle(bot: Bot, settings: dict, today: date, current_hour: int):
    """Run cycle start prompt & end-of-cycle summary check for one user."""
    user_id = int(settings["user_id"])
    notify_hour = int(settings.get("notification_hour", 9))

    # Wait until the user's configured notification hour (or later on the same day if server restarted)
    if current_hour < notify_hour:
        return

    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
    currency = settings.get("currency", DEFAULT_CURRENCY)

    start_date, end_date, month_key = get_active_cycle(
        target_date=today,
        shift_direction=shift_dir,
        cycle_day=cycle_day,
        weekend_rule=weekend_rule,
    )

    # 1. Cycle Start Prompt
    if today == start_date and settings.get("last_prompted_cycle") != month_key:
        cycle = get_cycle_by_month(user_id, month_key)
        if not cycle or float(cycle['salary']) == 0.0:
            month_name = get_month_name(month_key)
            msg = (
                f"🔔 *NEW SALARY CYCLE STARTED — {month_name.upper()}!* 🔔\n\n"
                f"Good morning! Today is your salary cycle start date (configured Day {cycle_day}).\n\n"
                f"Let's get your budget organized:\n"
                f"1. How much salary did you receive?\n"
                f"2. What are your fixed expenses for this month?\n\n"
                f"Tap the button below to start quick setup:"
            )
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("🚀 Setup Cycle & Fixed Expenses", callback_data="start_setup")]
            ])
            try:
                await bot.send_message(
                    chat_id=user_id,
                    text=msg,
                    reply_markup=keyboard,
                    parse_mode="Markdown"
                )
                update_user_setting(user_id, "last_prompted_cycle", month_key)
                logger.info(f"Cycle start prompt sent to user {user_id}.")
            except Exception as e:
                logger.error(f"Error sending cycle start notification to {user_id}: {e}")

    # 2. End of Cycle Summary
    elif today == end_date and settings.get("last_wrapup_cycle") != month_key:
        cycle = get_cycle_by_month(user_id, month_key)
        if cycle:
            summary = get_cycle_summary(cycle['id'])
            month_name = get_month_name(month_key)
            dash_text = format_dashboard_text(summary, currency)

            wrapup_msg = (
                f"🏁 *CYCLE WRAP-UP: End of {month_name} Cycle!* 🏁\n\n"
                f"Tomorrow starts your new cycle! Here is your final financial report for this cycle:\n\n"
                f"{dash_text}"
            )

            try:
                await bot.send_message(
                    chat_id=user_id,
                    text=wrapup_msg,
                    parse_mode="Markdown"
                )
                chart_buf = generate_monthly_chart(summary, currency)
                await bot.send_photo(
                    chat_id=user_id,
                    photo=chart_buf,
                    caption=f"📈 Final Spending Chart — {month_name}",
                    parse_mode="Markdown"
                )
                ai_res = await generate_ai_summary_async(user_id, cycle['id'], currency)
                save_kb = None
                if float(summary.get("remaining_balance", 0.0)) > 0:
                    save_kb = InlineKeyboardMarkup([
                        [InlineKeyboardButton(
                            f"🏦 Optional: Add Remaining ({summary['remaining_balance']:,.0f} {currency}) to Vault",
                            callback_data=f"savecyc_{cycle['id']}"
                        )]
                    ])
                await bot.send_message(
                    chat_id=user_id,
                    text=f"🤖 AI Monthly Wrap-Up ({month_name}):\n\n{ai_res['summary_text']}",
                    reply_markup=save_kb
                )
                update_user_setting(user_id, "last_wrapup_cycle", month_key)
                logger.info(f"Cycle wrap-up dashboard sent to user {user_id}.")
            except Exception as e:
                logger.error(f"Error sending cycle wrapup notification to {user_id}: {e}")

async def run_cycle_checks(bot: Bot):
    """Checks all authorized users for cycle start prompts and end-of-cycle wrap-ups."""
    now = datetime.now()
    today = now.date()

    if ALLOWED_USER_ID is not None:
        users = [get_or_create_user_settings(ALLOWED_USER_ID)]
    else:
        users = get_all_users()

    for user_settings in users:
        await check_user_cycle(bot, user_settings, today, now.hour)

async def start_scheduler_task(app):
    """Background task checking hourly with duplicate-send protection."""
    async def loop():
        logger.info("⏰ Multi-user cycle scheduler started (checks every hour).")
        while True:
            try:
                await run_cycle_checks(app.bot)
                now = datetime.now()
                next_hour = (now + timedelta(hours=1)).replace(minute=0, second=5, microsecond=0)
                wait_sec = max(60.0, (next_hour - now).total_seconds())
                await asyncio.sleep(wait_sec)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in scheduler task: {e}")
                await asyncio.sleep(60)

    asyncio.create_task(loop())
