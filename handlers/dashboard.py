import html
import logging
from datetime import date
from typing import Optional
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from ai_summary import generate_ai_summary_async
from config import DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from cycle_manager import get_active_cycle, get_cycle_progress, format_date_human, get_month_name
from database import (
    get_or_create_user_settings,
    get_or_create_cycle,
    get_cycle_by_id,
    get_all_cycles,
    get_cycle_summary,
    get_multi_month_trends
)
from charts import generate_monthly_chart, generate_trend_chart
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
    fixed_saving = summary.get('fixed_saving', 0.0)
    extra_saved = summary.get('extra_saved', 0.0)
    total_saved = summary.get('total_saved', 0.0)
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
        *( [f"📆 *Active Installments:* `{summary['total_installments']:,.2f} {currency}`"] if summary.get('total_installments', 0) > 0 else [] ),
        *( [f"🏦 *Fixed Monthly Saving:* `{fixed_saving:,.2f} {currency}`"] if fixed_saving > 0 else [] ),
        f"🛒 *Variable Expenses:* `{total_variable:,.2f} {currency}`",
        *( [f"🏦 *Extra Saved from Remaining:* `{extra_saved:,.2f} {currency}`"] if extra_saved > 0 else [] ),
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"💰 *REMAINING BALANCE:* *{remaining_balance:,.2f} {currency}*",
        f"💳 Card: `{summary.get('card_balance', remaining_balance):,.2f} {currency}` | 💵 Cash: `{summary.get('cash_balance', 0.0):,.2f} {currency}`",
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
            cap_str = ""
            if item.get('budget_limit'):
                b_icon = "🚨" if item['budget_status'] == 'over' else ("⚠️" if item['budget_status'] == 'warning' else "✅")
                cap_str = f" | {b_icon} Cap: {item['budget_pct']:.0f}% of {item['budget_limit']:,.0f}"
            lines.append(
                f"{idx}. *{item['category']}*{star}\n"
                f"   `[{bar}]` *{item['percentage']:.1f}%* — {item['total']:,.2f} {currency} ({item['count']} entries){cap_str}"
            )

        if highest_cat:
            lines.append(f"\n{generate_savings_advice(highest_cat, currency)}")

    return "\n".join(lines)

async def show_current_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays the dashboard for the active cycle."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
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
    currency = settings.get("currency", DEFAULT_CURRENCY)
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
    currency = settings.get("currency", DEFAULT_CURRENCY)

    chart_img = generate_monthly_chart(summary, currency)
    month_name = get_month_name(summary['cycle']['month_key'])

    await query.message.reply_photo(
        photo=chart_img,
        caption=f"📈 *Visual Financial Breakdown — {month_name}*",
        parse_mode="Markdown"
    )


async def handle_trend_chart_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Generates and sends a multi-month trend chart comparing Salary, Spent, and Saved."""
    query = update.callback_query
    if query:
        await query.answer("Generating 6-Month Trend chart...")
        msg_target = query.message
    else:
        msg_target = update.message
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    trends = get_multi_month_trends(user.id, limit=6)
    chart_buf = generate_trend_chart(trends, currency=currency)
    await msg_target.reply_photo(
        photo=chart_buf,
        caption="📈 *Multi-Month Trend: Salary vs. Spent vs. Saved*",
        parse_mode="Markdown"
    )

async def handle_spending_insights(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Button click for spending tips / insights."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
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
            f"2. *Pacing:* Check your daily safe allowance in the dashboard to stay on track until your next payday (Day {cycle_day})."
        )

    await update.message.reply_text(msg, parse_mode="Markdown", reply_markup=get_main_menu_keyboard())


async def handle_ai_summary(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    cycle_id: Optional[int] = None,
):
    """Generates and sends an AI-powered financial summary for a cycle."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    if cycle_id is None:
        start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
        cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
        cycle_id = cycle["id"]
    else:
        cycle = get_cycle_by_id(cycle_id)
        if not cycle or int(cycle["user_id"]) != int(user.id):
            if update.callback_query:
                await update.callback_query.answer("Cycle not found", show_alert=True)
            else:
                await update.message.reply_text("Cycle not found.", reply_markup=get_main_menu_keyboard())
            return

    loading_msg = None
    if update.callback_query:
        await update.callback_query.answer("🤖 Generating AI Summary...")
        target_msg = update.callback_query.message
        loading_msg = await target_msg.reply_text("🤖 Analyzing your cycle finances...")
    else:
        target_msg = update.message
        loading_msg = await target_msg.reply_text("🤖 Analyzing your cycle finances...")

    result = await generate_ai_summary_async(user.id, cycle_id, currency)
    provider = result.get("provider", "smart_local")
    model_name = result.get("model", "Smart Analyzer")
    month_name = result.get("month_name", "")
    summary_body = result.get("summary_text", "")

    badge = (
        f"✨ Gemini AI ({model_name})" if provider == "gemini"
        else (f"✨ OpenAI ({model_name})" if provider == "openai" else "🧠 Smart Analyzer (Tip: set GEMINI_API_KEY in .env for LLM coaching)")
    )

    msg_html = (
        f"🤖 <b>AI FINANCIAL SUMMARY — {html.escape(month_name)}</b>\n"
        f"<i>{html.escape(badge)}</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{html.escape(summary_body)}"
    )

    nav_keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📊 Back to Dashboard", callback_data=f"view_dash_{cycle_id}"),
            InlineKeyboardButton("📈 Visual Chart", callback_data=f"chart_{cycle_id}")
        ],
        [
            InlineKeyboardButton("📜 View Statement", callback_data=f"stmt_{cycle_id}"),
            InlineKeyboardButton("📅 Change Month", callback_data="choose_month_dash")
        ]
    ])

    try:
        if loading_msg:
            await loading_msg.edit_text(msg_html, reply_markup=nav_keyboard, parse_mode="HTML")
        else:
            await target_msg.reply_text(msg_html, reply_markup=nav_keyboard, parse_mode="HTML")
    except Exception:
        await target_msg.reply_text(msg_html, reply_markup=nav_keyboard, parse_mode="HTML")
