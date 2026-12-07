import logging
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, CallbackQueryHandler, MessageHandler, filters
from database import get_or_create_user_settings, update_user_setting
from keyboards import get_main_menu_keyboard, get_settings_inline_keyboard

logger = logging.getLogger(__name__)

CURRENCY_INPUT = 1

COMMON_CURRENCIES = ["EGP", "USD", "SAR", "AED", "EUR", "KWD", "QAR"]

async def show_settings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays settings overview."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)

    shift_desc = "Thursday (Preceding Business Day)" if settings['weekend_shift'] == 'previous' else "Sunday (Following Business Day)"
    notif_time = f"{settings['notification_hour']:02d}:{settings['notification_minute']:02d}"

    text = (
        f"⚙️ *SETTINGS & CONFIGURATION*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💱 *Currency:* `{settings['currency']}`\n"
        f"📆 *Salary Cycle Day:* Day {settings['cycle_day']} of every month\n"
        f"🔄 *Weekend Adjustment (Fri/Sat):* `{shift_desc}`\n"
        f"⏰ *Cycle Day Notification Time:* `{notif_time}`\n\n"
        f"Choose an option below to update:"
    )

    keyboard = get_settings_inline_keyboard()

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")

async def handle_settings_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles selection within settings menu."""
    query = update.callback_query
    await query.answer()
    data = query.data
    user = update.effective_user

    if data == "set_currency":
        buttons = []
        row = []
        for curr in COMMON_CURRENCIES:
            row.append(InlineKeyboardButton(curr, callback_data=f"curr_set_{curr}"))
            if len(row) == 3:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        buttons.append([InlineKeyboardButton("✏️ Custom Currency (Type)", callback_data="curr_set_custom")])
        buttons.append([InlineKeyboardButton("🔙 Back", callback_data="back_to_settings")])

        await query.edit_message_text(
            "💱 *Select your preferred currency:*",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )

    elif data.startswith("curr_set_"):
        new_curr = data.replace("curr_set_", "")
        if new_curr == "custom":
            await query.edit_message_text(
                "💱 Please type and send your 3-letter currency code (e.g. `GBP`, `CAD`, `OMR`):",
                parse_mode="Markdown"
            )
            return CURRENCY_INPUT
        else:
            update_user_setting(user.id, "currency", new_curr)
            await query.edit_message_text(f"✅ Currency updated to *{new_curr}*!", parse_mode="Markdown")
            await show_settings_menu(update, context)

    elif data == "set_cycle_day":
        days = [1, 5, 10, 15, 20, 25, 28]
        buttons = []
        row = []
        for d in days:
            row.append(InlineKeyboardButton(f"Day {d}", callback_data=f"cday_set_{d}"))
            if len(row) == 4:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        buttons.append([InlineKeyboardButton("🔙 Back", callback_data="back_to_settings")])

        await query.edit_message_text(
            "📆 *Select your monthly Salary Cycle Day:*",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )

    elif data.startswith("cday_set_"):
        d = int(data.replace("cday_set_", ""))
        update_user_setting(user.id, "cycle_day", d)
        await query.edit_message_text(f"✅ Salary Cycle Day updated to *Day {d}*!", parse_mode="Markdown")
        await show_settings_menu(update, context)

    elif data == "set_shift_rule":
        buttons = [
            [InlineKeyboardButton("⬅️ Preceding Thursday (Recommended)", callback_data="shift_to_previous")],
            [InlineKeyboardButton("➡️ Following Sunday", callback_data="shift_to_next")],
            [InlineKeyboardButton("🔙 Back", callback_data="back_to_settings")]
        ]
        await query.edit_message_text(
            "📅 *Weekend Shift Preference*\n\n"
            "If Day 5 falls on a Friday or Saturday (Weekend):\n"
            "• *Preceding Thursday:* Salaries are usually disbursed early before the weekend begins.\n"
            "• *Following Sunday:* Disbursed the next business day after the weekend.",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )

    elif data in ["shift_to_previous", "shift_to_next"]:
        val = "previous" if data == "shift_to_previous" else "next"
        update_user_setting(user.id, "weekend_shift", val)
        await query.edit_message_text("✅ Weekend shift rule updated!", parse_mode="Markdown")
        await show_settings_menu(update, context)

    elif data == "set_notify_hour":
        hours = [8, 9, 10, 11, 12, 14, 18, 20]
        buttons = []
        row = []
        for h in hours:
            row.append(InlineKeyboardButton(f"{h:02d}:00", callback_data=f"hour_set_{h}"))
            if len(row) == 4:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        buttons.append([InlineKeyboardButton("🔙 Back", callback_data="back_to_settings")])

        await query.edit_message_text(
            "⏰ *Select the hour (24h) for your cycle day notification:*",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )

    elif data.startswith("hour_set_"):
        h = int(data.replace("hour_set_", ""))
        update_user_setting(user.id, "notification_hour", h)
        await query.edit_message_text(f"✅ Notification time updated to *{h:02d}:00*!", parse_mode="Markdown")
        await show_settings_menu(update, context)

    elif data == "back_to_settings":
        await show_settings_menu(update, context)

    elif data == "back_to_menu":
        await query.message.reply_text("Main Menu:", reply_markup=get_main_menu_keyboard())

    return ConversationHandler.END

async def custom_currency_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Processes user custom currency text."""
    user = update.effective_user
    val = update.message.text.strip().upper()[:5]
    update_user_setting(user.id, "currency", val)
    await update.message.reply_text(
        f"✅ Currency updated to *{val}*!",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown"
    )
    return ConversationHandler.END
