import asyncio
import logging
from datetime import date, datetime, timedelta
from telegram import InlineKeyboardMarkup, InlineKeyboardButton, Bot
from config import ALLOWED_USER_ID, WEEKEND_SHIFT, NOTIFICATION_HOUR, NOTIFICATION_MINUTE
from cycle_manager import get_active_cycle, get_month_name
from database import (
    get_or_create_user_settings,
    get_cycle_by_month,
    get_cycle_summary
)
from charts import generate_monthly_chart
from handlers.dashboard import format_dashboard_text

logger = logging.getLogger(__name__)

async def run_cycle_checks(bot: Bot):
    """Checks for cycle start prompts and end-of-cycle wrap-ups."""
    user_id = ALLOWED_USER_ID
    if not user_id:
        return

    today = date.today()
    settings = get_or_create_user_settings(user_id)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    currency = settings.get("currency", "EGP")

    # 1. Check if today is the cycle start date for current month
    start_date, end_date, month_key = get_active_cycle(target_date=today, shift_direction=shift_dir)

    if today == start_date:
        cycle = get_cycle_by_month(user_id, month_key)
        # If salary is not yet set or cycle not initialized
        if not cycle or cycle['salary'] == 0:
            month_name = get_month_name(month_key)
            msg = (
                f"🔔 *NEW SALARY CYCLE STARTED — {month_name.upper()}!* 🔔\n\n"
                f"Good morning! Today is your salary cycle day (Day 5 adjusted for business days).\n\n"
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
                logger.info("Cycle start prompt sent to user.")
            except Exception as e:
                logger.error(f"Error sending cycle start notification: {e}")

    # 2. Check if today is the last day of the current cycle (End of Month Summary)
    elif today == end_date:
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
                logger.info("Cycle wrap-up dashboard sent to user.")
            except Exception as e:
                logger.error(f"Error sending cycle wrapup notification: {e}")

async def start_scheduler_task(app):
    """Background task running continuously with zero extra dependencies."""
    async def loop():
        logger.info(f"⏰ Daily background scheduler started (target: {NOTIFICATION_HOUR:02d}:{NOTIFICATION_MINUTE:02d}).")
        while True:
            try:
                now = datetime.now()
                target = now.replace(hour=NOTIFICATION_HOUR, minute=NOTIFICATION_MINUTE, second=0, microsecond=0)
                if now >= target:
                    target += timedelta(days=1)
                
                wait_sec = (target - now).total_seconds()
                logger.info(f"Next cycle check scheduled at {target.strftime('%Y-%m-%d %H:%M:%S')} (in {wait_sec/3600:.1f} hours).")
                await asyncio.sleep(wait_sec)
                
                await run_cycle_checks(app.bot)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in scheduler task: {e}")
                await asyncio.sleep(60)

    asyncio.create_task(loop())
