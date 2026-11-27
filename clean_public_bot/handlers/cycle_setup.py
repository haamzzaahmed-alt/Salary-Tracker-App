import logging
import re
from telegram import Update
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, MessageHandler, CallbackQueryHandler, filters
from config import WEEKEND_SHIFT
from cycle_manager import get_active_cycle, format_date_human, get_month_name
from database import (
    get_or_create_user_settings,
    get_or_create_cycle,
    update_cycle_salary,
    get_cycle_by_id,
    get_previous_cycle,
    add_fixed_expense,
    get_fixed_expenses,
    clear_fixed_expenses,
    copy_fixed_expenses,
    get_cycle_summary
)
from keyboards import get_main_menu_keyboard, get_fixed_setup_keyboard

logger = logging.getLogger(__name__)

# Conversation states
SALARY_INPUT, FIXED_INPUT = range(2)

async def start_cycle_setup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Initiates the cycle setup process."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir)
    cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
    context.user_data['active_cycle_id'] = cycle['id']

    human_month = get_month_name(month_key)
    start_str = format_date_human(start_date)
    end_str = format_date_human(end_date)

    prompt = (
        f"🚀 *Salary Cycle Setup — {human_month}*\n"
        f"📅 Cycle Period: `{start_str}` to `{end_str}`\n\n"
        f"Current Recorded Salary: *{cycle['salary']:,.2f} {currency}*\n\n"
        f"💵 *Please send your salary received for this cycle* (e.g. `15000` or `12500.50`):\n"
        f"_(Or send /cancel to keep current configuration)_"
    )

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(prompt, parse_mode="Markdown")
    else:
        await update.message.reply_text(prompt, parse_mode="Markdown")

    return SALARY_INPUT

async def process_salary_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Saves salary and proceeds to fixed expenses."""
    user = update.effective_user
    text = update.message.text.strip()

    # Extract numerical value
    clean_text = re.sub(r'[^\d.]', '', text)
    try:
        salary_amount = float(clean_text)
        if salary_amount < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "⚠️ Invalid amount. Please enter a valid positive number for your salary (e.g. `15000`):",
            parse_mode="Markdown"
        )
        return SALARY_INPUT

    cycle_id = context.user_data.get('active_cycle_id')
    update_cycle_salary(cycle_id, salary_amount)

    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")

    # Check if there is a previous cycle with fixed expenses to offer copying
    prev_cycle = get_previous_cycle(user.id, cycle_id)
    has_prev_fixed = False
    if prev_cycle:
        prev_fixed = get_fixed_expenses(prev_cycle['id'])
        if prev_fixed:
            has_prev_fixed = True
            context.user_data['prev_cycle_id'] = prev_cycle['id']

    current_fixed = get_fixed_expenses(cycle_id)
    total_fixed = sum(f['amount'] for f in current_fixed)
    remain_after = salary_amount - total_fixed

    msg = (
        f"✅ *Salary Saved:* {salary_amount:,.2f} {currency}\n\n"
        f"🔒 *Fixed Expenses for this Cycle:*\n"
        f"Current Total Fixed: *{total_fixed:,.2f} {currency}*\n"
        f"Remaining Discretionary: *{remain_after:,.2f} {currency}*\n\n"
        f"You can now add fixed expenses (Rent, Internet, Installments, Gym, etc.).\n"
        f"Send items in format: `<Item Name> <Amount>`\n"
        f"Example:\n"
        f"`Rent 4000`\n"
        f"`Internet 350`\n"
        f"`Gym 500`\n"
        f"_(You can also send multiple lines in one message!)_{'\n\n💡 *Tip:* You can copy last month\'s fixed items using the button below!' if has_prev_fixed else ''}"
    )

    await update.message.reply_text(
        msg,
        reply_markup=get_fixed_setup_keyboard(has_prev_fixed),
        parse_mode="Markdown"
    )

    return FIXED_INPUT

async def process_fixed_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Processes fixed expenses entered by user via message."""
    user = update.effective_user
    text = update.message.text.strip()
    cycle_id = context.user_data.get('active_cycle_id')
    if not cycle_id:
        await update.message.reply_text("Setup session expired. Please type /newcycle to start again.")
        return ConversationHandler.END

    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")

    lines = text.split("\n")
    added_items = []
    
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # Match pattern: <title> <amount> or <amount> <title>
        # e.g. "Rent 4000" or "4000 Rent"
        m1 = re.match(r'^(.+?)\s+([\d,.]+)$', line)
        m2 = re.match(r'^([\d,.]+)\s+(.+)$', line)
        
        title, amount_str = None, None
        if m1:
            title, amount_str = m1.group(1).strip(), m1.group(2).replace(',', '')
        elif m2:
            amount_str, title = m2.group(1).replace(',', ''), m2.group(2).strip()

        if title and amount_str:
            try:
                amt = float(amount_str)
                if amt > 0:
                    add_fixed_expense(cycle_id, title, amt)
                    added_items.append((title, amt))
            except ValueError:
                pass

    if not added_items:
        await update.message.reply_text(
            "⚠️ Could not parse any fixed expenses. Please use format: `<Name> <Amount>` (e.g. `Rent 4000` or `WiFi 350`):",
            parse_mode="Markdown"
        )
        return FIXED_INPUT

    # Show updated list
    current_fixed = get_fixed_expenses(cycle_id)
    total_fixed = sum(f['amount'] for f in current_fixed)
    cycle = get_cycle_by_id(cycle_id)
    salary = cycle['salary']
    remaining = salary - total_fixed

    items_list_str = "\n".join([f"• {f['title']}: {f['amount']:,.2f} {currency}" for f in current_fixed])

    resp = (
        f"✅ Added {len(added_items)} item(s)!\n\n"
        f"📋 *Current Fixed Expenses:*\n"
        f"{items_list_str}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💵 Salary: *{salary:,.2f} {currency}*\n"
        f"🔒 Total Fixed: *{total_fixed:,.2f} {currency}*\n"
        f"✨ *Remaining Discretionary:* *{remaining:,.2f} {currency}*\n\n"
        f"Send more items or tap *✅ Finish & Save Cycle Setup* below:"
    )

    await update.message.reply_text(
        resp,
        reply_markup=get_fixed_setup_keyboard(False),
        parse_mode="Markdown"
    )

    return FIXED_INPUT

async def handle_fixed_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles button clicks during fixed expenses setup."""
    query = update.callback_query
    await query.answer()
    data = query.data
    user = update.effective_user
    cycle_id = context.user_data.get('active_cycle_id')
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")

    if not cycle_id:
        await query.edit_message_text("Session expired. Please use /newcycle.")
        return ConversationHandler.END

    if data == "fixed_copy_last":
        prev_cycle_id = context.user_data.get('prev_cycle_id')
        if prev_cycle_id:
            copied = copy_fixed_expenses(prev_cycle_id, cycle_id)
            current_fixed = get_fixed_expenses(cycle_id)
            total_fixed = sum(f['amount'] for f in current_fixed)
            cycle = get_cycle_by_id(cycle_id)
            remaining = cycle['salary'] - total_fixed
            items_list_str = "\n".join([f"• {f['title']}: {f['amount']:,.2f} {currency}" for f in current_fixed])

            await query.edit_message_text(
                f"✅ *Copied {copied} fixed expense items from previous month!*\n\n"
                f"📋 *Current Fixed Expenses:*\n"
                f"{items_list_str}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🔒 Total Fixed: *{total_fixed:,.2f} {currency}*\n"
                f"✨ *Remaining Discretionary:* *{remaining:,.2f} {currency}*\n\n"
                f"You can send more items, or tap Finish below:",
                reply_markup=get_fixed_setup_keyboard(False),
                parse_mode="Markdown"
            )
            return FIXED_INPUT

    elif data == "fixed_view_items":
        current_fixed = get_fixed_expenses(cycle_id)
        if not current_fixed:
            await query.edit_message_text(
                "📋 No fixed expenses added yet.\nSend `<Title> <Amount>` (e.g. `Rent 4000`):",
                reply_markup=get_fixed_setup_keyboard(False)
            )
        else:
            items_list_str = "\n".join([f"• {f['title']}: {f['amount']:,.2f} {currency}" for f in current_fixed])
            total_fixed = sum(f['amount'] for f in current_fixed)
            await query.edit_message_text(
                f"📋 *Current Fixed Expenses:*\n"
                f"{items_list_str}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🔒 Total: *{total_fixed:,.2f} {currency}*\n\n"
                f"Send more items or tap Finish:",
                reply_markup=get_fixed_setup_keyboard(False),
                parse_mode="Markdown"
            )
        return FIXED_INPUT

    elif data == "fixed_finish":
        summary = get_cycle_summary(cycle_id)
        salary = summary['salary']
        total_fixed = summary['total_fixed']
        remaining = summary['remaining_after_fixed']
        month_name = get_month_name(summary['cycle']['month_key'])

        finish_text = (
            f"🎉 *Cycle Setup Completed for {month_name}!* 🎉\n\n"
            f"💵 Monthly Salary: *{salary:,.2f} {currency}*\n"
            f"🔒 Fixed Expenses: *{total_fixed:,.2f} {currency}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✨ *Available Spending Budget:* *{remaining:,.2f} {currency}*\n\n"
            f"💡 *You're all set!* Start adding your everyday expenses during the month simply by texting:\n"
            f"• `45 coffee`\n"
            f"• `120 groceries`\n"
            f"• `+200 bonus`\n\n"
            f"Your remaining balance will be calculated and reported back on every entry!"
        )

        await query.message.reply_text(
            finish_text,
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown"
        )
        return ConversationHandler.END

    return FIXED_INPUT

async def cancel_setup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cancels the setup conversation."""
    await update.message.reply_text(
        "❌ Cycle setup cancelled.",
        reply_markup=get_main_menu_keyboard()
    )
    return ConversationHandler.END

def get_cycle_setup_handler() -> ConversationHandler:
    """Returns the ConversationHandler for salary and fixed expenses setup."""
    return ConversationHandler(
        entry_points=[
            CommandHandler("newcycle", start_cycle_setup),
            CommandHandler("setup", start_cycle_setup),
            MessageHandler(filters.Regex("^⚙️ Cycle Setup & Fixed$"), start_cycle_setup),
            CallbackQueryHandler(start_cycle_setup, pattern="^start_setup$")
        ],
        states={
            SALARY_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, process_salary_input)
            ],
            FIXED_INPUT: [
                CallbackQueryHandler(handle_fixed_callbacks, pattern="^fixed_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, process_fixed_input)
            ]
        },
        fallbacks=[
            CommandHandler("cancel", cancel_setup)
        ],
        allow_reentry=True,
        per_message=False
    )
