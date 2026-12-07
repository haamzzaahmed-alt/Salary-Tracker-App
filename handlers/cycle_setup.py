import logging
import re
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, MessageHandler, CallbackQueryHandler, filters
from config import DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from cycle_manager import get_active_cycle, format_date_human, get_month_name
from database import (
    get_or_create_user_settings,
    update_user_setting,
    get_or_create_cycle,
    update_cycle_salary,
    update_cycle_fixed_saving,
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
SALARY_INPUT, FIXED_SAVING_INPUT, FIXED_INPUT, CYCLE_DAY_CHOICE = range(4)

def _build_salary_prompt(user_id: int, context: ContextTypes.DEFAULT_TYPE):
    settings = get_or_create_user_settings(user_id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    start_date, end_date, month_key = get_active_cycle(
        shift_direction=shift_dir,
        cycle_day=cycle_day,
        weekend_rule=weekend_rule,
    )
    cycle = get_or_create_cycle(user_id, month_key, start_date.isoformat(), end_date.isoformat())
    context.user_data['active_cycle_id'] = cycle['id']

    human_month = get_month_name(month_key)
    start_str = format_date_human(start_date)
    end_str = format_date_human(end_date)

    prompt = (
        f"🚀 *Salary Cycle Setup — {human_month}*\n"
        f"📆 Start Day: *Day {cycle_day}* (`{start_str}` → `{end_str}`)\n\n"
        f"Current Recorded Salary: *{cycle['salary']:,.2f} {currency}*\n\n"
        f"💵 *Please send your salary received for this cycle* (e.g. `5000` or `4500.50`):\n"
        f"_(Or tap below to change your cycle start day, or send /cancel)_"
    )
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"📆 Change Start Day (Currently Day {cycle_day})", callback_data="setup_change_cday")]
    ])
    return prompt, markup

async def start_cycle_setup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Initiates the cycle setup process."""
    user = update.effective_user
    prompt, markup = _build_salary_prompt(user.id, context)

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(prompt, reply_markup=markup, parse_mode="Markdown")
    else:
        await update.message.reply_text(prompt, reply_markup=markup, parse_mode="Markdown")

    return SALARY_INPUT

async def start_change_cycle_day(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Lets the user pick or type a new cycle start day inside /newcycle."""
    query = update.callback_query
    await query.answer()
    days = [1, 5, 10, 15, 20, 25, 28]
    buttons = []
    row = []
    for d in days:
        row.append(InlineKeyboardButton(f"Day {d}", callback_data=f"setup_cday_{d}"))
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton("🔙 Back to Salary", callback_data="setup_cday_back")])

    await query.edit_message_text(
        "📆 *Choose your Salary Cycle Start Day (1–28):*\n\n"
        "Tap a preset day below or reply with any number from `1` to `28`:",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="Markdown",
    )
    return CYCLE_DAY_CHOICE

async def apply_setup_cycle_day(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Applies selected or typed cycle start day and returns to salary entry."""
    user = update.effective_user
    if update.callback_query:
        query = update.callback_query
        await query.answer()
        data = query.data
        if data != "setup_cday_back":
            day = max(1, min(28, int(data.replace("setup_cday_", ""))))
            update_user_setting(user.id, "cycle_day", day)
        prompt, markup = _build_salary_prompt(user.id, context)
        await query.edit_message_text(prompt, reply_markup=markup, parse_mode="Markdown")
        return SALARY_INPUT

    raw = update.message.text.strip()
    try:
        day = int(raw)
        if not 1 <= day <= 28:
            raise ValueError
    except ValueError:
        await update.message.reply_text("⚠️ Please enter a whole number from `1` to `28`:", parse_mode="Markdown")
        return CYCLE_DAY_CHOICE

    update_user_setting(user.id, "cycle_day", day)
    prompt, markup = _build_salary_prompt(user.id, context)
    await update.message.reply_text(prompt, reply_markup=markup, parse_mode="Markdown")
    return SALARY_INPUT

async def process_salary_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Saves salary and asks for Fixed Monthly Saving."""
    user = update.effective_user
    text = update.message.text.strip()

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
    cycle = get_cycle_by_id(cycle_id)
    cur_saving = float(cycle.get('fixed_saving') or 0.0) if cycle else 0.0

    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")

    await update.message.reply_text(
        f"✅ *Salary Saved:* {salary_amount:,.2f} {currency}\n\n"
        f"🏦 *Fixed Monthly Saving* (automatically added to your Cumulative Savings Vault):\n"
        f"Current Fixed Saving: *{cur_saving:,.2f} {currency}*\n\n"
        f"Enter how much you want to save every month from this salary (e.g. `2000`, or `0` to skip):",
        parse_mode="Markdown"
    )
    return FIXED_SAVING_INPUT


async def process_fixed_saving_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Saves fixed monthly saving and proceeds to fixed expenses."""
    user = update.effective_user
    text = update.message.text.strip()
    clean_text = re.sub(r'[^\d.]', '', text)
    try:
        fixed_saving = float(clean_text) if clean_text else 0.0
        if fixed_saving < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "⚠️ Please enter a valid non-negative number for Fixed Monthly Saving (e.g. `2000` or `0`):",
            parse_mode="Markdown"
        )
        return FIXED_SAVING_INPUT

    cycle_id = context.user_data.get('active_cycle_id')
    update_cycle_fixed_saving(cycle_id, fixed_saving)
    cycle = get_cycle_by_id(cycle_id)
    salary_amount = float(cycle['salary'])

    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", "EGP")

    prev_cycle = get_previous_cycle(user.id, cycle_id)
    has_prev_fixed = False
    if prev_cycle:
        prev_fixed = get_fixed_expenses(prev_cycle['id'])
        if prev_fixed or float(prev_cycle.get('fixed_saving') or 0.0) > 0:
            has_prev_fixed = True
            context.user_data['prev_cycle_id'] = prev_cycle['id']

    current_fixed = get_fixed_expenses(cycle_id)
    total_fixed = sum(f['amount'] for f in current_fixed)
    remain_after = salary_amount - total_fixed - fixed_saving

    msg = (
        f"✅ *Fixed Monthly Saving Saved:* {fixed_saving:,.2f} {currency}\n\n"
        f"🔒 *Fixed Expenses for this Cycle:*\n"
        f"Current Total Fixed Bills: *{total_fixed:,.2f} {currency}*\n"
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
    salary = float(cycle['salary'])
    fixed_saving = float(cycle.get('fixed_saving') or 0.0)
    remaining = salary - total_fixed - fixed_saving

    items_list_str = "\n".join([f"• {f['title']}: {f['amount']:,.2f} {currency}" for f in current_fixed])

    resp = (
        f"✅ Added {len(added_items)} item(s)!\n\n"
        f"📋 *Current Fixed Expenses:*\n"
        f"{items_list_str}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💵 Salary: *{salary:,.2f} {currency}*\n"
        f"🏦 Fixed Saving: *{fixed_saving:,.2f} {currency}*\n"
        f"🔒 Total Fixed Bills: *{total_fixed:,.2f} {currency}*\n"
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
            prev_cycle = get_cycle_by_id(prev_cycle_id)
            copied = copy_fixed_expenses(prev_cycle_id, cycle_id)
            prev_saving = float(prev_cycle.get('fixed_saving') or 0.0) if prev_cycle else 0.0
            if prev_saving > 0:
                update_cycle_fixed_saving(cycle_id, prev_saving)
            current_fixed = get_fixed_expenses(cycle_id)
            total_fixed = sum(f['amount'] for f in current_fixed)
            cycle = get_cycle_by_id(cycle_id)
            fixed_saving = float(cycle.get('fixed_saving') or 0.0)
            remaining = float(cycle['salary']) - total_fixed - fixed_saving
            items_list_str = "\n".join([f"• {f['title']}: {f['amount']:,.2f} {currency}" for f in current_fixed]) or "• _(None)_"

            await query.edit_message_text(
                f"✅ *Copied {copied} fixed expense item(s) from previous month!*\n\n"
                f"📋 *Current Fixed Expenses:*\n"
                f"{items_list_str}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🏦 Fixed Saving: *{fixed_saving:,.2f} {currency}*\n"
                f"🔒 Total Fixed Bills: *{total_fixed:,.2f} {currency}*\n"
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
        fixed_saving = summary.get('fixed_saving', 0.0)
        total_fixed = summary['total_fixed']
        remaining = summary['remaining_after_fixed']
        month_name = get_month_name(summary['cycle']['month_key'])

        finish_text = (
            f"🎉 *Cycle Setup Completed for {month_name}!* 🎉\n\n"
            f"💵 Monthly Salary: *{salary:,.2f} {currency}*\n"
            f"🏦 Fixed Monthly Saving: *{fixed_saving:,.2f} {currency}*\n"
            f"🔒 Fixed Expenses: *{total_fixed:,.2f} {currency}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✨ *Available Spending Budget:* *{remaining:,.2f} {currency}*\n\n"
            f"💡 *You're all set!* Your Fixed Saving is added to your Cumulative Savings Vault automatically. Start logging expenses anytime:\n"
            f"• `45 coffee`\n"
            f"• `120 groceries`\n"
            f"• `+200 bonus`"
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
                CallbackQueryHandler(start_change_cycle_day, pattern="^setup_change_cday$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, process_salary_input)
            ],
            CYCLE_DAY_CHOICE: [
                CallbackQueryHandler(apply_setup_cycle_day, pattern="^setup_cday_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, apply_setup_cycle_day)
            ],
            FIXED_SAVING_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, process_fixed_saving_input)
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
