import logging
import re
from typing import Optional
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
)
from config import DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from cycle_manager import get_active_cycle, get_month_name
from database import (
    get_or_create_user_settings,
    get_or_create_cycle,
    get_cycle_by_id,
    get_cycle_summary,
    update_user_setting,
    add_savings_entry,
    delete_savings_entry,
    get_last_savings_entry,
    get_savings_overview,
    collect_cycle_savings,
    collect_all_months_savings,
)
from keyboards import get_main_menu_keyboard

logger = logging.getLogger(__name__)

SAV_AMOUNT_NOTE, SAV_DEDUCT_CHOICE, SAV_GOAL_INPUT = range(3)


def _progress_bar(pct: float, length: int = 10) -> str:
    filled = int(round((pct / 100.0) * length))
    filled = max(0, min(length, filled))
    return "█" * filled + "░" * (length - filled)


def _format_savings_text_and_kb(user_id: int, banner: str = ""):
    settings = get_or_create_user_settings(user_id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    active_cycle = get_or_create_cycle(user_id, month_key, start_date.isoformat(), end_date.isoformat())
    active_summary = get_cycle_summary(active_cycle["id"])
    active_rem = float(active_summary.get("remaining_balance", 0.0))

    ov = get_savings_overview(user_id, active_cycle_id=active_cycle["id"])

    lines = []
    if banner:
        lines.append(f"{banner}\n")

    lines.extend([
        "🏦 *CUMULATIVE SAVINGS VAULT*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"💰 *Total Cumulative Saved:* *{ov['cumulative_balance']:,.2f} {currency}*",
        f"📌 Fixed Monthly Savings: `{ov['total_fixed_savings']:,.2f} {currency}`",
        f"➕ Extra / Remaining Added: `{ov['manual_deposited']:,.2f} {currency}` | ➖ Withdrawn: `{ov['total_withdrawn']:,.2f} {currency}`",
        f"🗓️ Contributing Months: *{ov['contributing_months']}*",
    ])

    if ov["savings_goal"] > 0:
        bar = _progress_bar(ov["goal_progress_pct"])
        lines.append(
            f"🎯 *Goal:* `{ov['savings_goal']:,.2f} {currency}`\n"
            f"   `[{bar}]` *{ov['goal_progress_pct']:.1f}%*"
        )

    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

    collectible = ov["collectible_cycles"]
    if collectible:
        lines.append("✨ *Optional: Unsaved Remaining Balance:*")
        for c in collectible[:4]:
            tag = " _(Current)_" if c["is_active"] else ""
            lines.append(f"• {get_month_name(c['month_key'])}{tag}: *+{c['remaining_balance']:,.2f} {currency}*")
        if len(collectible) > 4:
            lines.append(f"• _...and {len(collectible) - 4} more month(s)_")
    else:
        lines.append("✅ _All fixed savings counted. No unsaved remaining balance._")

    by_month = [m for m in ov["monthly_breakdown"] if m["saved_amount"] != 0]
    if by_month:
        lines.append("\n🗓️ *Saved by Month:*")
        for m in by_month[:5]:
            parts = []
            if m.get("fixed_saving", 0) > 0:
                parts.append(f"Fixed {m['fixed_saving']:,.0f}")
            if m.get("extra_saved", 0) != 0:
                parts.append(f"Extra {m['extra_saved']:+,.0f}")
            detail = f" _({' + '.join(parts)})_" if parts else ""
            lines.append(f"• {get_month_name(m['month_key'])}: *{m['saved_amount']:,.2f} {currency}*{detail}")

    entries = ov["entries"]
    if entries:
        lines.append("\n🕒 *Recent Vault Activity:*")
        for e in entries[:3]:
            sign = "+" if e["type"] == "deposit" else "-"
            m_label = get_month_name(e["month_key"]) if e.get("month_key") else "Vault"
            lines.append(f"• {sign}{e['amount']:,.2f} {currency} — _{e['note']}_ ({m_label})")

    buttons = []
    if active_rem > 0.005:
        buttons.append([
            InlineKeyboardButton(
                f"💰 + Add Current Remaining (Optional: +{active_rem:,.0f})",
                callback_data=f"sav_collect_cur_{active_cycle['id']}",
            )
        ])

    sweep_row = []
    if ov["total_collectible_past"] > 0.005:
        sweep_row.append(
            InlineKeyboardButton(
                f"📦 + Add Past Remaining ({ov['total_collectible_past']:,.0f})",
                callback_data="sav_collect_past",
            )
        )
    if ov["total_collectible_all"] > 0.005:
        sweep_row.append(
            InlineKeyboardButton(
                f"✨ + Add All Remaining ({ov['total_collectible_all']:,.0f})",
                callback_data="sav_collect_all",
            )
        )
    if sweep_row:
        buttons.append(sweep_row)

    buttons.append([
        InlineKeyboardButton("➕ Deposit", callback_data="sav_deposit"),
        InlineKeyboardButton("➖ Withdraw", callback_data="sav_withdraw"),
    ])

    bottom_row = [InlineKeyboardButton("🎯 Set Goal", callback_data="sav_set_goal")]
    if entries:
        bottom_row.append(InlineKeyboardButton("🗑️ Undo Last", callback_data="sav_undo_last"))
    buttons.append(bottom_row)

    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def show_savings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, banner: str = ""):
    """Displays the Cumulative Savings Vault menu."""
    user = update.effective_user
    text, keyboard = _format_savings_text_and_kb(user.id, banner=banner)

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")


async def handle_savings_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles 1-tap savings collection, undo, and dashboard/wrap-up save buttons."""
    query = update.callback_query
    data = query.data
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    if data.startswith("sav_collect_cur_"):
        cid = int(data.replace("sav_collect_cur_", ""))
        res = collect_cycle_savings(user.id, cid)
        if not res:
            await query.answer("No positive remaining balance to save.", show_alert=True)
            return
        await show_savings_menu(
            update,
            context,
            banner=f"✅ *Saved +{res['amount']:,.2f} {currency} from {get_month_name(res['month_key'])}!*",
        )
        return

    if data == "sav_collect_past":
        start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
        active_cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
        res = collect_all_months_savings(user.id, exclude_cycle_id=active_cycle["id"])
        if res["collected_count"] == 0:
            await query.answer("No past monthly surplus available.", show_alert=True)
            return
        await show_savings_menu(
            update,
            context,
            banner=f"✅ *Collected +{res['total_collected']:,.2f} {currency} from {res['collected_count']} past month(s)!*",
        )
        return

    if data == "sav_collect_all":
        res = collect_all_months_savings(user.id, exclude_cycle_id=None)
        if res["collected_count"] == 0:
            await query.answer("No unsaved monthly surplus available.", show_alert=True)
            return
        await show_savings_menu(
            update,
            context,
            banner=f"✅ *Collected +{res['total_collected']:,.2f} {currency} across {res['collected_count']} month(s)!*",
        )
        return

    if data == "sav_undo_last":
        last = get_last_savings_entry(user.id)
        if not last or not delete_savings_entry(last["id"], user.id):
            await query.answer("Nothing to undo.", show_alert=True)
            return
        await show_savings_menu(
            update,
            context,
            banner=f"🗑️ *Undid last vault entry ({last['amount']:,.2f} {currency}).*",
        )
        return

    if data.startswith("savecyc_"):
        cid = int(data.replace("savecyc_", ""))
        res = collect_cycle_savings(user.id, cid)
        if not res:
            await query.answer("No positive remaining balance in this cycle.", show_alert=True)
            return
        await query.answer("Saved to Cumulative Vault!")
        ov = get_savings_overview(user.id)
        await query.message.reply_text(
            f"🏦 *Moved to Cumulative Savings Vault!*\n\n"
            f"➕ Added: *+{res['amount']:,.2f} {currency}* from *{get_month_name(res['month_key'])}*\n"
            f"💰 *New Cumulative Total:* *{ov['cumulative_balance']:,.2f} {currency}*",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown",
        )


# --- Guided Deposit / Withdraw / Goal Conversation ---

async def start_savings_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "sav_set_goal":
        await query.message.reply_text(
            "🎯 *Set Cumulative Savings Goal*\n\nEnter your target savings amount (e.g. `50000`, or `0` to clear):\n_(or send /cancel)_",
            parse_mode="Markdown",
        )
        return SAV_GOAL_INPUT

    context.user_data["sav_flow_type"] = "deposit" if data == "sav_deposit" else "withdraw"
    action_label = "Deposit into Savings Vault" if data == "sav_deposit" else "Withdraw from Savings Vault"
    await query.message.reply_text(
        f"🏦 *{action_label}*\n\nSend `<amount> <note>` (e.g. `1000 Emergency fund` or `500`):\n_(or send /cancel)_",
        parse_mode="Markdown",
    )
    return SAV_AMOUNT_NOTE


async def process_sav_amount_note(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = update.message.text.strip()
    m = re.match(r'^([\d,.]+)\s*(.*)$', text)
    if not m:
        await update.message.reply_text("⚠️ Please enter `<amount> <note>` (e.g. `1000 Gold savings`):", parse_mode="Markdown")
        return SAV_AMOUNT_NOTE

    try:
        amount = float(m.group(1).replace(",", ""))
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("⚠️ Amount must be a positive number:")
        return SAV_AMOUNT_NOTE

    flow_type = context.user_data.get("sav_flow_type", "deposit")
    note = m.group(2).strip() or ("Savings deposit" if flow_type == "deposit" else "Savings withdrawal")

    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    active_cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())

    if flow_type == "withdraw":
        ov = get_savings_overview(user.id)
        if amount > ov["cumulative_balance"] + 0.005:
            await update.message.reply_text(
                f"⚠️ Amount exceeds your cumulative vault balance ({ov['cumulative_balance']:,.2f} {currency}). Try a smaller amount:"
            )
            return SAV_AMOUNT_NOTE
        add_savings_entry(user.id, "withdraw", amount, note, cycle_id=None, deduct_from_cycle=False)
        ov_after = get_savings_overview(user.id, active_cycle_id=active_cycle["id"])
        await update.message.reply_text(
            f"💸 *Withdrawn -{amount:,.2f} {currency} from Vault*\n"
            f"📝 Note: _{note}_\n"
            f"💰 *Cumulative Savings:* *{ov_after['cumulative_balance']:,.2f} {currency}*",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown",
        )
        return ConversationHandler.END

    # Deposit: check if current month has enough remaining balance to offer deducting
    active_rem = float(get_cycle_summary(active_cycle["id"]).get("remaining_balance", 0.0))
    if active_rem >= amount - 0.005:
        context.user_data["sav_amount"] = amount
        context.user_data["sav_note"] = note
        context.user_data["sav_cycle_id"] = active_cycle["id"]
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"✅ Deduct from {get_month_name(month_key)}", callback_data="sav_deduct_yes")],
            [InlineKeyboardButton("🌐 External Deposit (Keep month balance)", callback_data="sav_deduct_no")],
        ])
        await update.message.reply_text(
            f"🏦 Deposit *{amount:,.2f} {currency}* (`{note}`)\n\n"
            f"Should this come out of *{get_month_name(month_key)}*'s remaining balance ({active_rem:,.2f} {currency})?",
            reply_markup=kb,
            parse_mode="Markdown",
        )
        return SAV_DEDUCT_CHOICE

    add_savings_entry(user.id, "deposit", amount, note, cycle_id=None, deduct_from_cycle=False)
    ov_after = get_savings_overview(user.id, active_cycle_id=active_cycle["id"])
    await update.message.reply_text(
        f"🏦 *Saved +{amount:,.2f} {currency} to Cumulative Vault!*\n"
        f"📝 Note: _{note}_\n"
        f"💰 *Cumulative Savings:* *{ov_after['cumulative_balance']:,.2f} {currency}*",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown",
    )
    return ConversationHandler.END


async def process_sav_deduct_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")

    deduct = query.data == "sav_deduct_yes"
    amount = context.user_data["sav_amount"]
    note = context.user_data["sav_note"]
    cid = context.user_data["sav_cycle_id"] if deduct else None

    add_savings_entry(user.id, "deposit", amount, note, cycle_id=cid, deduct_from_cycle=deduct)
    ov_after = get_savings_overview(user.id)
    await query.edit_message_text(
        f"🏦 *Saved +{amount:,.2f} {currency} to Cumulative Vault!*\n"
        f"📝 Note: _{note}_\n"
        f"💰 *Cumulative Savings:* *{ov_after['cumulative_balance']:,.2f} {currency}*",
        parse_mode="Markdown",
    )
    return ConversationHandler.END


async def process_sav_goal_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    raw = re.sub(r"[^\d.]", "", update.message.text.strip())
    try:
        goal = float(raw)
        if goal < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("⚠️ Please enter a valid non-negative number (e.g. `50000`):")
        return SAV_GOAL_INPUT

    update_user_setting(user.id, "savings_goal", goal)
    currency = get_or_create_user_settings(user.id).get("currency", "EGP")
    msg = f"🎯 *Savings goal set to {goal:,.2f} {currency}!*" if goal > 0 else "✅ *Savings goal cleared.*"
    await update.message.reply_text(msg, reply_markup=get_main_menu_keyboard(), parse_mode="Markdown")
    return ConversationHandler.END


async def cancel_savings_flow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ Cancelled.", reply_markup=get_main_menu_keyboard())
    return ConversationHandler.END


def get_savings_flow_handler() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[
            CallbackQueryHandler(start_savings_action, pattern="^sav_(deposit|withdraw|set_goal)$"),
        ],
        states={
            SAV_AMOUNT_NOTE: [MessageHandler(filters.TEXT & ~filters.COMMAND, process_sav_amount_note)],
            SAV_DEDUCT_CHOICE: [CallbackQueryHandler(process_sav_deduct_choice, pattern="^sav_deduct_(yes|no)$")],
            SAV_GOAL_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, process_sav_goal_input)],
        },
        fallbacks=[CommandHandler("cancel", cancel_savings_flow)],
        allow_reentry=True,
        per_message=False,
    )
