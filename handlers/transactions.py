import logging
import re
from typing import Tuple, Optional
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, MessageHandler, CallbackQueryHandler, filters
from config import DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from cycle_manager import get_active_cycle, get_cycle_progress, format_date_human
from database import (
    get_or_create_user_settings,
    get_or_create_cycle,
    add_transaction,
    add_wallet_transfer,
    delete_transaction,
    get_cycle_summary,
    get_cycle_by_id
)
from keyboards import (
    get_main_menu_keyboard,
    get_undo_inline_keyboard,
    get_categories_inline_keyboard,
    CATEGORIES
)
from categories import KEYWORD_CATEGORIES, detect_category

logger = logging.getLogger(__name__)

def parse_quick_text(text: str) -> Optional[Tuple[str, float, str, str]]:
    """
    Parses quick text like:
    - '50 coffee' -> ('expense', 50.0, 'Food & Groceries', 'coffee')
    - '-120 uber to office' -> ('expense', 120.0, 'Transportation', 'uber to office')
    - '+500 freelance' -> ('credit', 500.0, 'Income / Credit', 'freelance')
    - 'credit 300 refund' -> ('credit', 300.0, 'Income / Credit', 'refund')
    - 'expense 75 dinner' -> ('expense', 75.0, 'Food & Groceries', 'dinner')
    """
    text = text.strip()
    if not text:
        return None

    # Check for Credit/Income patterns
    # 1. +500 note
    m_credit_plus = re.match(r'^\+\s*([\d,.]+)\s*(.*)$', text)
    if m_credit_plus:
        amount = float(m_credit_plus.group(1).replace(',', ''))
        note = m_credit_plus.group(2).strip() or "Credit"
        return 'credit', amount, "Income / Credit", note

    # 2. credit 500 note / income 500 note
    m_credit_word = re.match(r'^(?:credit|income)\s+([\d,.]+)\s*(.*)$', text, re.IGNORECASE)
    if m_credit_word:
        amount = float(m_credit_word.group(1).replace(',', ''))
        note = m_credit_word.group(2).strip() or "Credit"
        return 'credit', amount, "Income / Credit", note

    # Check for Expense patterns
    # 3. -50 note
    m_exp_minus = re.match(r'^-\s*([\d,.]+)\s*(.*)$', text)
    if m_exp_minus:
        amount = float(m_exp_minus.group(1).replace(',', ''))
        note = m_exp_minus.group(2).strip() or "Expense"
        cat = detect_category(note)
        return 'expense', amount, cat, note

    # 4. expense 50 note
    m_exp_word = re.match(r'^(?:expense)\s+([\d,.]+)\s*(.*)$', text, re.IGNORECASE)
    if m_exp_word:
        amount = float(m_exp_word.group(1).replace(',', ''))
        note = m_exp_word.group(2).strip() or "Expense"
        cat = detect_category(note)
        return 'expense', amount, cat, note

    # 5. Generic: <amount> <note> e.g. "50 coffee"
    m_generic = re.match(r'^([\d,.]+)\s+(.+)$', text)
    if m_generic:
        try:
            amount = float(m_generic.group(1).replace(',', ''))
            note = m_generic.group(2).strip()
            cat = detect_category(note)
            return 'expense', amount, cat, note
        except ValueError:
            pass

    return None


def parse_quick_text_with_method(text: str) -> Optional[Tuple[str, float, str, str, str]]:
    """
    Like parse_quick_text, plus payment_method ('card' or 'cash') and ATM transfer support:
    - 'atm 2000' or 'withdraw cash 2000' -> ('transfer_c2cash', 2000.0, 'Transfer', 'ATM Cash Withdrawal', 'card')
    - '50 cash coffee' / '50 coffee cash' -> ('expense', 50.0, 'Food & Groceries', 'coffee', 'cash')
    """
    clean = text.strip()
    m_atm = re.match(r'^(?:atm|withdraw\s+cash)\s+([\d,.]+)\s*(.*)$', clean, re.IGNORECASE)
    if m_atm:
        try:
            amt = float(m_atm.group(1).replace(',', ''))
            note = m_atm.group(2).strip() or "ATM Cash Withdrawal"
            return 'transfer_c2cash', amt, "Transfer", note, 'card'
        except ValueError:
            pass

    parsed = parse_quick_text(clean)
    if not parsed:
        return None
    trans_type, amount, category, note = parsed
    method = "card"
    if re.search(r'(?i)(?:\bcash\b|كاش)', note):
        method = "cash"
        cleaned_note = re.sub(r'(?i)\b(?:cash|كاش)\b', '', note).strip(" -·:")
        note = cleaned_note or ("Cash Expense" if trans_type == "expense" else "Cash Credit")
        if trans_type == "expense":
            category = detect_category(note)
    elif re.search(r'(?i)\b(?:card|visa|bank)\b', note):
        method = "card"
        cleaned_note = re.sub(r'(?i)\b(?:card|visa|bank)\b', '', note).strip(" -·:")
        note = cleaned_note or note
        if trans_type == "expense":
            category = detect_category(note)

    return trans_type, amount, category, note, method


async def record_transaction_and_respond(
    update: Update,
    user_id: int,
    trans_type: str,
    amount: float,
    category: str,
    note: str,
    payment_method: str = "card",
):
    """Saves transaction, recalculates balance immediately, and sends confirmation."""
    settings = get_or_create_user_settings(user_id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    cycle = get_or_create_cycle(user_id, month_key, start_date.isoformat(), end_date.isoformat())

    # Add transaction to DB
    tx_id = add_transaction(cycle['id'], user_id, trans_type, amount, category, note, payment_method=payment_method)

    # Recalculate summary immediately
    summary = get_cycle_summary(cycle['id'])
    remaining_balance = summary['remaining_balance']
    card_bal = summary.get('card_balance', remaining_balance)
    cash_bal = summary.get('cash_balance', 0.0)
    total_variable = summary['total_variable']
    discretionary_budget = summary['remaining_after_fixed'] + summary['total_credits']

    # Cycle progress
    days_passed, days_remaining, total_days, _ = get_cycle_progress(start_date, end_date)

    pct_spent = (total_variable / discretionary_budget * 100.0) if discretionary_budget > 0 else 0.0

    # Format emoji & title
    if trans_type == 'expense':
        type_title = "💸 Expense Logged"
        amount_str = f"-{amount:,.2f} {currency}"
    else:
        type_title = "💵 Credit / Income Logged"
        amount_str = f"+{amount:,.2f} {currency}"

    method_label = "💵 Cash" if payment_method == "cash" else "💳 Card"
    balance_emoji = "🟢" if remaining_balance > (summary['salary'] * 0.25) else ("🟡" if remaining_balance > 0 else "🔴")

    budget_alert_line = ""
    if trans_type == "expense":
        for alert in summary.get("budget_alerts", []):
            if alert["category"] == category:
                if alert["status"] == "over":
                    budget_alert_line = (
                        f"\n🚨 *Budget Alert:* `{category}` exceeded its {alert['limit']:,.0f} {currency} cap "
                        f"({alert['spent']:,.0f} / {alert['limit']:,.0f} — {alert['percentage']:.0f}%!)"
                    )
                elif alert["status"] == "warning":
                    budget_alert_line = (
                        f"\n⚠️ *Budget Warning:* `{category}` reached {alert['percentage']:.0f}% of its "
                        f"{alert['limit']:,.0f} {currency} cap"
                    )
                break

    msg = (
        f"✅ *{type_title}*\n"
        f"💰 Amount: *{amount_str}* ({method_label})\n"
        f"📝 Note: _{note}_\n"
        f"📁 Category: *{category}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{balance_emoji} *Remaining Balance: {remaining_balance:,.2f} {currency}*\n"
        f"💳 Card: `{card_bal:,.2f} {currency}` | 💵 Cash: `{cash_bal:,.2f} {currency}`\n"
        f"📊 Spent this cycle: {total_variable:,.2f} {currency} ({pct_spent:.1f}%)\n"
        f"⏳ Cycle: {days_remaining} day(s) left until next salary"
        f"{budget_alert_line}"
    )

    if update.callback_query:
        await update.callback_query.message.reply_text(
            msg,
            reply_markup=get_undo_inline_keyboard(tx_id),
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            msg,
            reply_markup=get_undo_inline_keyboard(tx_id),
            parse_mode="Markdown"
        )

async def handle_quick_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles direct text messages for super-fast transaction entry."""
    text = update.message.text.strip()
    user = update.effective_user

    # Quick IOU format: "lent Ahmed 500 cash dinner" or "borrowed Omar 300 card"
    m_iou = re.match(r'^(lent|borrowed)\s+([A-Za-z0-9_\u0600-\u06FF]+)\s+([\d,.]+)\s*(.*)$', text, re.IGNORECASE)
    if m_iou:
        from handlers.extras import record_iou_and_reply
        direction = m_iou.group(1).lower()
        person = m_iou.group(2)
        try:
            amt = float(m_iou.group(3).replace(',', ''))
            if amt > 0:
                rest = m_iou.group(4).strip()
                method = "cash"
                if re.search(r'(?i)\b(card|visa|bank)\b', rest):
                    method = "card"
                    rest = re.sub(r'(?i)\b(card|visa|bank)\b', '', rest).strip()
                elif re.search(r'(?i)\b(cash|كاش)\b', rest):
                    method = "cash"
                    rest = re.sub(r'(?i)\b(cash|كاش)\b', '', rest).strip()
                await record_iou_and_reply(update, user.id, direction, person, amt, method=method, note=rest)
                return
        except ValueError:
            pass

    parsed = parse_quick_text_with_method(text)
    if parsed:
        trans_type, amount, category, note, method = parsed
        if trans_type == 'transfer_c2cash':
            settings = get_or_create_user_settings(user.id)
            currency = settings.get("currency", DEFAULT_CURRENCY)
            shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
            cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
            weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
            s_d, e_d, m_k = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
            cycle = get_or_create_cycle(user.id, m_k, s_d.isoformat(), e_d.isoformat())
            add_wallet_transfer(cycle['id'], user.id, 'card', 'cash', amount, note)
            summary = get_cycle_summary(cycle['id'])
            await update.message.reply_text(
                f"🔄 *ATM Cash Withdrawal Recorded!*\n"
                f"💳 Card → 💵 Cash: *{amount:,.2f} {currency}*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"💳 Card Balance: `{summary['card_balance']:,.2f} {currency}`\n"
                f"💵 Cash Balance: `{summary['cash_balance']:,.2f} {currency}`\n"
                f"💰 Total Remaining: *{summary['remaining_balance']:,.2f} {currency}*",
                reply_markup=get_main_menu_keyboard(),
                parse_mode="Markdown"
            )
            return
        await record_transaction_and_respond(update, user.id, trans_type, amount, category, note, payment_method=method)
    else:
        # Not a recognized transaction format, prompt with a friendly reminder
        await update.message.reply_text(
            "💡 *Quick Entry Tip:*\n"
            "To log an expense, simply send:\n"
            "• `50 coffee` (defaults to 💳 Card)\n"
            "• `50 cash coffee` (from 💵 Cash)\n"
            "• `atm 2000` (move 2000 from Card to Cash)\n"
            "• `+500 bonus` (adds credit)\n\n"
            "Or use the buttons in the menu below!",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown"
        )

async def quick_expense_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /e <amount> <note>"""
    user = update.effective_user
    args = context.args
    if not args:
        await update.message.reply_text("Usage: `/e <amount> <note>` (e.g. `/e 50 coffee`)", parse_mode="Markdown")
        return

    try:
        amount = float(args[0].replace(',', ''))
        note = " ".join(args[1:]) if len(args) > 1 else "Expense"
        cat = detect_category(note)
        await record_transaction_and_respond(update, user.id, "expense", amount, cat, note)
    except ValueError:
        await update.message.reply_text("⚠️ Invalid amount. Example: `/e 50 lunch`", parse_mode="Markdown")

async def quick_credit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for /c <amount> <note>"""
    user = update.effective_user
    args = context.args
    if not args:
        await update.message.reply_text("Usage: `/c <amount> <note>` (e.g. `/c 500 freelance`)", parse_mode="Markdown")
        return

    try:
        amount = float(args[0].replace(',', ''))
        note = " ".join(args[1:]) if len(args) > 1 else "Credit"
        await record_transaction_and_respond(update, user.id, "credit", amount, "Income / Credit", note)
    except ValueError:
        await update.message.reply_text("⚠️ Invalid amount. Example: `/c 500 bonus`", parse_mode="Markdown")

async def check_balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays current remaining balance and budget status."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
    summary = get_cycle_summary(cycle['id'])

    days_passed, days_remaining, total_days, _ = get_cycle_progress(start_date, end_date)

    bal = summary['remaining_balance']
    status_icon = "🟢 Healthy" if bal > (summary['salary'] * 0.3) else ("🟡 Moderate" if bal > (summary['salary'] * 0.1) else "🔴 Low Budget")

    # Safe daily spend limit
    safe_daily = (bal / days_remaining) if days_remaining > 0 and bal > 0 else 0.0

    msg = (
        f"💰 *Current Balance & Status*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 Monthly Salary: *{summary['salary']:,.2f} {currency}*\n"
        f"🔒 Fixed Expenses: *{summary['total_fixed']:,.2f} {currency}*\n"
        f"➕ Total Extra Credits: *{summary['total_credits']:,.2f} {currency}*\n"
        f"🛒 Variable Spent: *{summary['total_variable']:,.2f} {currency}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✨ *Remaining Balance:* *{bal:,.2f} {currency}*\n"
        f"💳 Card: `{summary.get('card_balance', bal):,.2f} {currency}` | 💵 Cash: `{summary.get('cash_balance', 0.0):,.2f} {currency}`\n"
        f"📌 Status: *{status_icon}*\n\n"
        f"⏳ *Cycle Progress:*\n"
        f"• Day {days_passed} of {total_days} ({days_remaining} days left)\n"
        f"• Safe daily allowance: *{safe_daily:,.2f} {currency} / day*"
    )

    await update.message.reply_text(
        msg,
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown"
    )

async def handle_undo_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Undoes (deletes) a specific transaction upon one tap."""
    query = update.callback_query
    await query.answer()
    data = query.data
    user = update.effective_user

    match = re.match(r'^undo_(\d+)$', data)
    if match:
        tx_id = int(match.group(1))
        deleted = delete_transaction(tx_id, user.id)
        if deleted:
            settings = get_or_create_user_settings(user.id)
            currency = settings.get("currency", DEFAULT_CURRENCY)
            shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
            cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
            weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
            start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
            cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
            summary = get_cycle_summary(cycle['id'])

            await query.edit_message_text(
                f"🗑️ *Transaction Deleted! (Undo successful)*\n\n"
                f"💰 *New Remaining Balance:* *{summary['remaining_balance']:,.2f} {currency}*",
                parse_mode="Markdown"
            )
        else:
            await query.edit_message_text("⚠️ Transaction could not be found or was already deleted.")

# --- Interactive Guided Add Expense/Credit Flow ---
AMOUNT_STATE, NOTE_STATE, CATEGORY_STATE, METHOD_STATE = range(4)

async def start_add_expense_flow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Triggered by clicking '💸 Add Expense' button."""
    context.user_data['flow_type'] = 'expense'
    await update.message.reply_text(
        "💸 *Add New Expense*\n\nPlease enter the expense amount (e.g. `45` or `120.50`):\n_(or send /cancel)_",
        parse_mode="Markdown"
    )
    return AMOUNT_STATE

async def start_add_credit_flow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Triggered by clicking '💵 Add Credit' button."""
    context.user_data['flow_type'] = 'credit'
    await update.message.reply_text(
        "💵 *Add New Credit / Income*\n\nPlease enter the amount received (e.g. `200` or `1500`):\n_(or send /cancel)_",
        parse_mode="Markdown"
    )
    return AMOUNT_STATE

async def flow_amount_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Receives amount for the guided flow."""
    text = update.message.text.strip().replace(',', '')
    try:
        amount = float(text)
        if amount <= 0:
            raise ValueError
        context.user_data['flow_amount'] = amount
    except ValueError:
        await update.message.reply_text("⚠️ Please enter a valid positive number:")
        return AMOUNT_STATE

    flow_type = context.user_data.get('flow_type', 'expense')
    if flow_type == 'credit':
        await update.message.reply_text(
            "📝 Enter a note / description for this credit (e.g. `Bonus`, `Freelance`, `Sold item`):"
        )
        return NOTE_STATE
    else:
        await update.message.reply_text(
            "📝 Enter a note / description for this expense (e.g. `Lunch at cafe`, `Groceries`, `Uber`):"
        )
        return NOTE_STATE

async def flow_note_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Receives note for guided flow and asks for category or saves."""
    note = update.message.text.strip()
    context.user_data['flow_note'] = note
    flow_type = context.user_data.get('flow_type', 'expense')

    if flow_type == 'credit':
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("💳 Card / Bank", callback_data="pm_card"),
                InlineKeyboardButton("💵 Cash Money", callback_data="pm_cash"),
            ]
        ])
        await update.message.reply_text("💳 Where did you receive this credit?", reply_markup=kb)
        return METHOD_STATE
    else:
        # Prompt for category selection
        auto_cat = detect_category(note)
        context.user_data['auto_cat'] = auto_cat
        await update.message.reply_text(
            f"📁 Select a category for this expense (Suggested: *{auto_cat}*):",
            reply_markup=get_categories_inline_keyboard("expense"),
            parse_mode="Markdown"
        )
        return CATEGORY_STATE

async def flow_category_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles category button tap."""
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "cancel_action":
        await query.edit_message_text("❌ Action cancelled.")
        return ConversationHandler.END

    cat_name = data.replace("cat_expense_", "")
    context.user_data['flow_category'] = cat_name
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💳 Card / Bank", callback_data="pm_card"),
            InlineKeyboardButton("💵 Cash Money", callback_data="pm_cash"),
        ]
    ])
    await query.edit_message_text(f"📁 Category: *{cat_name}*\n\n💳 Did you pay by Card or Cash?", reply_markup=kb, parse_mode="Markdown")
    return METHOD_STATE

async def flow_method_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles Card vs Cash selection and records transaction."""
    query = update.callback_query
    await query.answer()
    method = "cash" if query.data == "pm_cash" else "card"
    user = update.effective_user
    flow_type = context.user_data.get('flow_type', 'expense')
    amount = context.user_data['flow_amount']
    note = context.user_data['flow_note']
    cat_name = "Income / Credit" if flow_type == "credit" else context.user_data.get('flow_category', 'Other')

    await query.delete_message()
    await record_transaction_and_respond(update, user.id, flow_type, amount, cat_name, note, payment_method=method)
    return ConversationHandler.END

async def flow_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ Entry cancelled.", reply_markup=get_main_menu_keyboard())
    return ConversationHandler.END

def get_transaction_flow_handler() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^💸 Add Expense$"), start_add_expense_flow),
            MessageHandler(filters.Regex("^💵 Add Credit$"), start_add_credit_flow),
        ],
        states={
            AMOUNT_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, flow_amount_received)],
            NOTE_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, flow_note_received)],
            CATEGORY_STATE: [CallbackQueryHandler(flow_category_selected, pattern="^cat_expense_|^cancel_action$")],
            METHOD_STATE: [CallbackQueryHandler(flow_method_selected, pattern="^pm_(card|cash)$")],
        },
        fallbacks=[CommandHandler("cancel", flow_cancel)],
        allow_reentry=True,
        per_message=False
    )
