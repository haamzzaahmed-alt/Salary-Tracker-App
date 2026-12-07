import logging
import re
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from ai_media import parse_receipt_or_voice_async
from categories import CATEGORIES
from config import DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from cycle_manager import get_active_cycle, get_month_name
from database import (
    add_installment,
    add_iou,
    delete_installment,
    delete_iou,
    get_category_budgets,
    get_cycle_summary,
    get_installments_for_cycle,
    get_ious,
    get_or_create_cycle,
    get_or_create_user_settings,
    set_category_budget,
    settle_iou,
)
from handlers.transactions import record_transaction_and_respond
from keyboards import get_main_menu_keyboard

logger = logging.getLogger(__name__)


def _match_category_name(query: str) -> str:
    q = query.strip().lower()
    for _, name in CATEGORIES:
        if q == name.lower() or q in name.lower():
            return name
    return query.strip()


# --- RECEIPT PHOTO & VOICE LOGGING ---

async def handle_media_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Automatically scans receipt photos or transcribes voice notes into transactions."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)

    msg = update.message
    file_obj = None
    mime_type = "image/jpeg"
    label = "receipt photo"

    if msg.photo:
        file_obj = await msg.photo[-1].get_file()
        mime_type = "image/jpeg"
        label = "receipt photo"
    elif msg.voice:
        file_obj = await msg.voice.get_file()
        mime_type = msg.voice.mime_type or "audio/ogg"
        label = "voice note"
    elif msg.audio:
        file_obj = await msg.audio.get_file()
        mime_type = msg.audio.mime_type or "audio/mpeg"
        label = "audio clip"

    if not file_obj:
        return

    status_msg = await msg.reply_text(f"🤖 Scanning your {label}...")
    raw_bytes = bytes(await file_obj.download_as_bytearray())
    parsed = await parse_receipt_or_voice_async(raw_bytes, mime_type, currency=currency)

    if parsed.get("error"):
        await status_msg.edit_text(f"⚠️ {parsed['error']}")
        return

    await status_msg.delete()
    await record_transaction_and_respond(
        update,
        user.id,
        parsed["type"],
        parsed["amount"],
        parsed["category"],
        parsed["note"],
        payment_method=parsed["payment_method"],
    )


# --- CATEGORY BUDGET CAPS ---

async def budgets_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View or set category monthly budget caps: /budgets or /budget Food 3000"""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    args = context.args or []
    if len(args) >= 2:
        try:
            limit_val = float(args[-1].replace(",", ""))
            cat_query = " ".join(args[:-1])
            cat_name = _match_category_name(cat_query)
            set_category_budget(user.id, cat_name, limit_val)
            if limit_val <= 0:
                await update.message.reply_text(f"✅ Cleared budget cap for *{cat_name}*.", parse_mode="Markdown")
            else:
                await update.message.reply_text(
                    f"🎯 Budget cap set: *{cat_name}* ≤ *{limit_val:,.2f} {currency} / month*",
                    parse_mode="Markdown",
                )
            return
        except ValueError:
            pass

    s_d, e_d, m_k = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    cycle = get_or_create_cycle(user.id, m_k, s_d.isoformat(), e_d.isoformat())
    summary = get_cycle_summary(cycle["id"])
    budgets = summary.get("budgets", {})
    spent_map = {c["category"]: c["total"] for c in summary.get("category_breakdown", [])}

    lines = [
        f"🎯 *CATEGORY BUDGET CAPS ({get_month_name(m_k)})*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]
    for label, cat_name in CATEGORIES:
        spent = spent_map.get(cat_name, 0.0)
        cap = budgets.get(cat_name)
        if cap:
            pct = (spent / cap) * 100.0
            icon = "🚨" if pct >= 100 else ("⚠️" if pct >= 80 else "✅")
            lines.append(f"{icon} *{label}*: `{spent:,.0f}` / `{cap:,.0f} {currency}` ({pct:.0f}%)")
        else:
            lines.append(f"• {label}: `{spent:,.0f} {currency}` _(no cap)_")

    lines.append("\n💡 *Set a cap anytime:* `/budget Food 3000` (use `0` to clear)")
    await update.message.reply_text("\n".join(lines), reply_markup=get_main_menu_keyboard(), parse_mode="Markdown")


# --- INSTALLMENTS & COUNTDOWN TRACKER ---

async def installments_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View or add installments: /installments or /installment Phone 1500 12 [current_num]"""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    s_d, e_d, m_k = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    cycle = get_or_create_cycle(user.id, m_k, s_d.isoformat(), e_d.isoformat())

    args = context.args or []
    if len(args) >= 3:
        try:
            # Parse from right: [current_num] or total_months & monthly_amount
            curr_num = 1
            if len(args) >= 4 and args[-1].isdigit() and args[-2].isdigit():
                curr_num = int(args[-1])
                total_m = int(args[-2])
                monthly_amt = float(args[-3].replace(",", ""))
                title = " ".join(args[:-3])
            else:
                total_m = int(args[-1])
                monthly_amt = float(args[-2].replace(",", ""))
                title = " ".join(args[:-2])
            if title and monthly_amt > 0 and total_m > 0:
                add_installment(user.id, title, monthly_amt, total_m, m_k, current_installment=curr_num)
                await update.message.reply_text(
                    f"✅ *Installment Added:* {title}\n"
                    f"💳 *{monthly_amt:,.2f} {currency}/month* ({curr_num} of {total_m} months)\n"
                    f"Automatically stops deducting once paid off!",
                    parse_mode="Markdown",
                )
                return
        except ValueError:
            pass

    items = get_installments_for_cycle(user.id, m_k)
    active = [i for i in items if i["is_active_in_cycle"]]
    completed = [i for i in items if i["is_completed"]]
    total_active = sum(i["monthly_amount"] for i in active)

    lines = [
        f"📆 *INSTALLMENTS & COUNTDOWN ({get_month_name(m_k)})*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"💳 Active This Month: *{total_active:,.2f} {currency}*\n",
    ]
    if active:
        for i in active:
            lines.append(
                f"• *{i['title']}*: `{i['monthly_amount']:,.2f} {currency}/mo`\n"
                f"   ⏳ Month *{i['current_month_num']} of {i['total_months']}* ({i['remaining_months']} left · ends {get_month_name(i['end_month_key'])})"
            )
    else:
        lines.append("_(No active installments right now)_")

    if completed:
        lines.append("\n✅ *Paid Off:*")
        for i in completed[:3]:
            lines.append(f"• {i['title']} (`{i['monthly_amount']:,.0f} {currency}/mo` freed!)")

    lines.append("\n💡 *Add installment:* `/installment Phone 1500 12` or `/installment Car 3000 24 5` (month 5 of 24)")
    await update.message.reply_text("\n".join(lines), reply_markup=get_main_menu_keyboard(), parse_mode="Markdown")


# --- MONEY LENT / BORROWED (IOU TRACKER) ---

async def record_iou_and_reply(
    update: Update,
    user_id: int,
    direction: str,
    person: str,
    amount: float,
    method: str = "cash",
    note: str = "",
):
    settings = get_or_create_user_settings(user_id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
    s_d, e_d, m_k = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    cycle = get_or_create_cycle(user_id, m_k, s_d.isoformat(), e_d.isoformat())

    iou_id = add_iou(user_id, cycle["id"], direction, person, amount, payment_method=method, note=note)
    summary = get_cycle_summary(cycle["id"])
    m_label = "💵 Cash" if method == "cash" else "💳 Card"
    title = f"🤝 Lent to {person}" if direction == "lent" else f"🤝 Borrowed from {person}"

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Mark Settled", callback_data=f"iousettle_{iou_id}")]
    ])
    await update.message.reply_text(
        f"✅ *{title}*\n"
        f"💰 Amount: *{amount:,.2f} {currency}* ({m_label})\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💳 Card: `{summary['card_balance']:,.2f} {currency}` | 💵 Cash: `{summary['cash_balance']:,.2f} {currency}`",
        reply_markup=kb,
        parse_mode="Markdown",
    )


async def lent_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/lent <person> <amount> [cash|card] [note]"""
    await _handle_iou_cmd(update, context, "lent")


async def borrowed_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/borrowed <person> <amount> [cash|card] [note]"""
    await _handle_iou_cmd(update, context, "borrowed")


async def _handle_iou_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE, direction: str):
    args = context.args or []
    if len(args) < 2:
        await update.message.reply_text(
            f"Usage: `/{direction} <person> <amount> [cash|card] [note]`\nExample: `/{direction} Ahmed 500 cash dinner`",
            parse_mode="Markdown",
        )
        return
    person = args[0]
    try:
        amount = float(args[1].replace(",", ""))
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("⚠️ Invalid amount.")
        return

    rest = args[2:]
    method = "cash"
    if rest and rest[0].lower() in ("cash", "card"):
        method = rest[0].lower()
        rest = rest[1:]
    note = " ".join(rest)
    await record_iou_and_reply(update, update.effective_user.id, direction, person, amount, method, note)


async def ious_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show open & settled IOUs with 1-tap Settle buttons."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    data = get_ious(user.id)
    open_items = [e for e in data["entries"] if not e["settled"]]

    lines = [
        "🤝 *MONEY LENT & BORROWED (IOUs)*",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📤 Owed to You (Lent): *{data['total_lent_open']:,.2f} {currency}*",
        f"📥 You Owe (Borrowed): *{data['total_borrowed_open']:,.2f} {currency}*\n",
    ]
    buttons = []
    if open_items:
        for e in open_items[:8]:
            icon = "📤" if e["direction"] == "lent" else "📥"
            verb = "Lent to" if e["direction"] == "lent" else "Borrowed from"
            m_tag = "💵" if e["payment_method"] == "cash" else "💳"
            note_txt = f" — _{e['note']}_" if e["note"] else ""
            lines.append(f"{icon} {verb} *{e['person']}*: *{e['amount']:,.2f} {currency}* ({m_tag}){note_txt}")
            buttons.append([
                InlineKeyboardButton(
                    f"✅ Settle {e['person']} ({e['amount']:,.0f} {currency})",
                    callback_data=f"iousettle_{e['id']}",
                )
            ])
    else:
        lines.append("✅ _All settled! No open IOUs._")

    lines.append("\n💡 *Quick Add:* `lent Ahmed 500 cash` or `/borrowed Omar 300 card`")
    kb = InlineKeyboardMarkup(buttons) if buttons else get_main_menu_keyboard()
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text("\n".join(lines), reply_markup=kb if buttons else None, parse_mode="Markdown")
    else:
        await update.message.reply_text("\n".join(lines), reply_markup=kb, parse_mode="Markdown")


async def handle_iou_settle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = update.effective_user
    iou_id = int(query.data.replace("iousettle_", ""))
    settings = get_or_create_user_settings(user.id)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
    s_d, e_d, m_k = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    cycle = get_or_create_cycle(user.id, m_k, s_d.isoformat(), e_d.isoformat())

    if settle_iou(iou_id, user.id, cycle["id"]):
        await query.answer("✅ Marked as settled!")
        await query.edit_message_text("✅ *IOU settled and balances updated!*", parse_mode="Markdown")
    else:
        await query.answer("Already settled or not found.", show_alert=True)
