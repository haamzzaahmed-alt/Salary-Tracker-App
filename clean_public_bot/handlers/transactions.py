import logging
import re
from typing import Tuple, Optional
from telegram import Update
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, MessageHandler, CallbackQueryHandler, filters
from config import WEEKEND_SHIFT
from cycle_manager import get_active_cycle, get_cycle_progress, format_date_human
from database import (
    get_or_create_user_settings,
    get_or_create_cycle,
    add_transaction,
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

logger = logging.getLogger(__name__)

# Category auto-detection keyword mapping
KEYWORD_CATEGORIES = {
    "Food & Groceries": [
        "coffee", "tea", "cafe", "starbucks", "costa", "breakfast", "lunch", "dinner",
        "food", "supermarket", "grocery", "groceries", "carrefour", "kfc", "mcdonalds",
        "burger", "pizza", "shawarma", "falafel", "bread", "milk", "cheese", "snack",
        "meat", "chicken", "fruit", "vegetable", "water", "juice", "restaurant", "dining"
    ],
    "Transportation": [
        "uber", "careem", "taxi", "gas", "petrol", "fuel", "bus", "metro", "subway",
        "train", "flight", "parking", "car", "mechanic", "oil", "toll", "ride"
    ],
    "Shopping": [
        "amazon", "noon", "zara", "h&m", "clothes", "shoes", "shirt", "pants", "dress",
        "perfume", "watch", "electronics", "gadget", "shopping", "mall", "market"
    ],
    "Utilities & Bills": [
        "electricity", "water bill", "gas bill", "internet", "wifi", "bill", "recharge",
        "phone", "mobile", "orange", "vodafone", "we", "etisalat", "du", "stc", "maintenance"
    ],
    "Health & Medical": [
        "pharmacy", "medicine", "doctor", "clinic", "hospital", "dentist", "vitamins",
        "medical", "checkup", "therapy", "lab", "test"
    ],
    "Entertainment": [
        "cinema", "movie", "netflix", "spotify", "youtube", "game", "steam", "playstation",
        "outing", "party", "trip", "vacation", "hotel", "beach", "subscription"
    ]
}

def detect_category(note: str) -> str:
    """Auto-detects category from note text using keywords."""
    note_lower = note.lower()
    for cat, keywords in KEYWORD_CATEGORIES.items():
        for kw in keywords:
            # Word boundary search or substring
            if re.search(r'\b' + re.escape(kw) + r'\b', note_lower):
                return cat
    return "Other"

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

async def record_transaction_and_respond(
    update: Update,
    user_id: int,
    trans_type: str,
    amount: float,
    category: str,
    note: str
):
    """Saves transaction, recalculates balance immediately, and sends confirmation."""
    settings = get_or_create_user_settings(user_id)
    currency = settings.get("currency", "EGP")
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir)
    cycle = get_or_create_cycle(user_id, month_key, start_date.isoformat(), end_date.isoformat())

    # Add transaction to DB
    tx_id = add_transaction(cycle['id'], user_id, trans_type, amount, category, note)

    # Recalculate summary immediately
    summary = get_cycle_summary(cycle['id'])
    remaining_balance = summary['remaining_balance']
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

    balance_emoji = "🟢" if remaining_balance > (summary['salary'] * 0.25) else ("🟡" if remaining_balance > 0 else "🔴")

    msg = (
        f"✅ *{type_title}*\n"
        f"💰 Amount: *{amount_str}*\n"
        f"📝 Note: _{note}_\n"
        f"📁 Category: *{category}*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{balance_emoji} *Remaining Balance: {remaining_balance:,.2f} {currency}*\n"
        f"📊 Spent this cycle: {total_variable:,.2f} {currency} ({pct_spent:.1f}%)\n"
        f"⏳ Cycle: {days_remaining} day(s) left until next salary"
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

    parsed = parse_quick_text(text)
    if parsed:
        trans_type, amount, category, note = parsed
        await record_transaction_and_respond(update, user.id, trans_type, amount, category, note)
    else:
        # Not a recognized transaction format, prompt with a friendly reminder
        await update.message.reply_text(
            "💡 *Quick Entry Tip:*\n"
            "To log an expense, simply send:\n"
            "• `50 coffee`\n"
            "• `-120 groceries`\n"
            "• `+500 bonus`\n\n"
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
    currency = settings.get("currency", "EGP")
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir)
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
            currency = settings.get("currency", "EGP")
            shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
            start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir)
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
AMOUNT_STATE, NOTE_STATE, CATEGORY_STATE = range(3)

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
        user = update.effective_user
        amount = context.user_data['flow_amount']
        await record_transaction_and_respond(update, user.id, 'credit', amount, "Income / Credit", note)
        return ConversationHandler.END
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
    user = update.effective_user
    amount = context.user_data['flow_amount']
    note = context.user_data['flow_note']

    await query.delete_message()
    await record_transaction_and_respond(update, user.id, 'expense', amount, cat_name, note)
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
            CATEGORY_STATE: [CallbackQueryHandler(flow_category_selected, pattern="^cat_expense_|^cancel_action$")]
        },
        fallbacks=[CommandHandler("cancel", flow_cancel)],
        allow_reentry=True,
        per_message=False
    )
