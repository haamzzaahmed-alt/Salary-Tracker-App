import logging
from datetime import date
from telegram import Update
from telegram.ext import ContextTypes
from config import WEEKEND_SHIFT
from cycle_manager import get_active_cycle, get_cycle_progress, format_date_human, get_month_name
from database import (
    get_or_create_user_settings,
    get_or_create_cycle,
    get_cycle_by_id,
    get_all_cycles,
    get_cycle_summary
)
from charts import generate_monthly_chart
from keyboards import (
    get_main_menu_keyboard,
    get_dashboard_actions_keyboard,
    get_cycles_inline_keyboard
)

logger = logging.getLogger(__name__)

def generate_ascii_bar(percentage: float, length: int = 10) -> str:
    """Creates a visual progress bar e.g. [██████░░░░]"""
    filled = int(round((percentage / 100.0) * length))
    filled = max(0, min(length, filled))
    return "█" * filled + "░" * (length - filled)

def generate_savings_advice(highest_cat: dict, currency: str) -> str:
    """Generates personalized smart advice based on the top expense category."""
    cat = highest_cat['category']
    total = highest_cat['total']
    pct = highest_cat['percentage']
    potential_savings = total * 0.20  # 20% cut target

    advice_map = {
        "Food & Groceries": (
            f"💡 *Savings Strategy (Food & Dining):*\n"
            f"You spent *{pct:.1f}%* of your variable budget on food & groceries. "
            f"Cooking at home 2 more days a week or cutting delivery fees could save you ~*{potential_savings:,.0f} {currency}* next month!"
        ),
        "Transportation": (
            f"💡 *Savings Strategy (Transportation):*\n"
            f"Transit accounts for *{pct:.1f}%* of spending. "
            f"Carpooling, metro subscriptions, or bundling errands could save you ~*{potential_savings:,.0f} {currency}*."
        ),
        "Shopping": (
            f"💡 *Savings Strategy (Shopping):*\n"
            f"Shopping took *{pct:.1f}%* of your budget. "
            f"Try adopting the *48-Hour Rule*: Wait 48 hours before non-essential purchases to save ~*{potential_savings:,.0f} {currency}*."
        ),
        "Entertainment": (
            f"💡 *Savings Strategy (Entertainment):*\n"
            f"Entertainment is *{pct:.1f}%* of your expenses. "
            f"Audit recurring subscriptions (streaming, gaming) to shave off ~*{potential_savings:,.0f} {currency}* effortlessly."
        ),
        "Utilities & Bills": (
            f"💡 *Savings Strategy (Bills & Utilities):*\n"
            f"Bills took *{pct:.1f}%* of spending. "
            f"Check mobile/internet data packages to ensure you aren't paying for unused bandwidth."
        )
    }

    return advice_map.get(
        cat,
        f"💡 *Savings Strategy ({cat}):*\n"
        f"This is your biggest spending category (*{pct:.1f}%*). "
        f"Aiming for a 15-20% cut could keep ~*{potential_savings:,.0f} {currency}* in your pocket!"
    )

def format_dashboard_text(summary: dict, currency: str) -> str:
    """Builds a rich markdown dashboard overview."""
    cycle = summary['cycle']
    salary = summary['salary']
    total_fixed = summary['total_fixed']
    total_variable = summary['total_variable']
    total_credits = summary['total_credits']
    remaining_balance = summary['remaining_balance']
    cats = summary['category_breakdown']
    highest_cat = summary['highest_category']

    month_name = get_month_name(cycle['month_key'])
    start_d = date.fromisoformat(cycle['cycle_start'])
    end_d = date.fromisoformat(cycle['cycle_end'])
    days_passed, days_remaining, total_days, pct_time = get_cycle_progress(start_d, end_d)

    # Health indicator
    health_icon = "🟢 Healthy" if remaining_balance > (salary * 0.25) else ("🟡 Tight" if remaining_balance > 0 else "🔴 Overspent")
    burn_rate = (total_variable / days_passed) if days_passed > 0 else 0.0

    lines = [
        f"📊 *MONTHLY FINANCIAL DASHBOARD*",
        f"🗓️ *Cycle:* {month_name} ({start_d.strftime('%d %b')} – {end_d.strftime('%d %b %Y')})",
        f"⏳ *Timeline:* Day {days_passed} of {total_days} ({days_remaining} days left | {pct_time:.0f}% elapsed)",
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"💵 *Salary Received:* `{salary:,.2f} {currency}`",
        f"➕ *Extra Income/Credits:* `{total_credits:,.2f} {currency}`",
        f"🔒 *Fixed Expenses:* `{total_fixed:,.2f} {currency}`",
        f"🛒 *Variable Expenses:* `{total_variable:,.2f} {currency}`",
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"💰 *REMAINING BALANCE:* *{remaining_balance:,.2f} {currency}*",
        f"📌 Status: *{health_icon}* | Daily Burn: *{burn_rate:,.2f} {currency}/day*",
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n",
        f"🏆 *EXPENSE CATEGORY BREAKDOWN:*"
    ]

    if not cats or total_variable == 0:
        lines.append("_(No variable expenses recorded yet for this cycle)_")
    else:
        for idx, item in enumerate(cats, start=1):
            bar = generate_ascii_bar(item['percentage'], length=8)
            star = " 🚨 *HIGHEST*" if idx == 1 else ""
            lines.append(
                f"{idx}. *{item['category']}*{star}\n"
                f"   `[{bar}]` *{item['percentage']:.1f}%* — {item['total']:,.2f} {currency} ({item['count']} entries)"
            )

        if highest_cat:
            lines.append(f"\n{generate_savings_advice(highest_cat, currency)}")

    return "\n".join(lines)

async def show_current_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays the dashboard for the active cycle."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir)
    cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
    summary = get_cycle_summary(cycle['id'])

    text = format_dashboard_text(summary, currency)
    keyboard = get_dashboard_actions_keyboard(cycle['id'])

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")

async def show_specific_cycle_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE, cycle_id: int):
    """Displays the dashboard for a specific selected cycle."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")
    summary = get_cycle_summary(cycle_id)

    if not summary:
        if update.callback_query:
            await update.callback_query.answer("Cycle not found", show_alert=True)
        return

    text = format_dashboard_text(summary, currency)
    keyboard = get_dashboard_actions_keyboard(cycle_id)

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")

async def handle_month_selector(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Shows a list of months so user can select any past or current cycle."""
    user = update.effective_user
    cycles = get_all_cycles(user.id)

    if not cycles:
        await update.message.reply_text(
            "📅 No cycles recorded yet. Start by configuring your current cycle!",
            reply_markup=get_main_menu_keyboard()
        )
        return

    text = "📅 *Select a Month / Cycle to view its dashboard:*"
    keyboard = get_cycles_inline_keyboard(cycles, target="dash")

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")

async def handle_chart_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Generates and sends the Matplotlib chart image."""
    query = update.callback_query
    await query.answer("Generating visual chart...")
    user = update.effective_user
    data = query.data  # e.g. chart_12

    cycle_id = int(data.replace("chart_", ""))
    summary = get_cycle_summary(cycle_id)
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")

    chart_img = generate_monthly_chart(summary, currency)
    month_name = get_month_name(summary['cycle']['month_key'])

    await query.message.reply_photo(
        photo=chart_img,
        caption=f"📈 *Visual Financial Breakdown — {month_name}*",
        parse_mode="Markdown"
    )

async def handle_spending_insights(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Button click for spending tips / insights."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir)
    cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
    summary = get_cycle_summary(cycle['id'])

    highest_cat = summary.get('highest_category')
    if not highest_cat:
        msg = "💡 *Spending Insights:*\nNo expenses recorded yet in this cycle. Log your spending to get tailored insights!"
    else:
        msg = (
            f"💡 *Smart Spending Analysis & Reduction Insights*\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{generate_savings_advice(highest_cat, currency)}\n\n"
            f"📌 *Golden Budgeting Rules:*\n"
            f"1. *50/30/20 Rule:* Try keeping Fixed Expenses ≤ 50%, Discretionary Spending ≤ 30%, and Savings ≥ 20%.\n"
            f"2. *Pacing:* Check your daily safe allowance in the dashboard to avoid running out before Day 5."
        )

    await update.message.reply_text(msg, parse_mode="Markdown", reply_markup=get_main_menu_keyboard())
