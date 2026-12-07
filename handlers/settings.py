import logging
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes, ConversationHandler, CommandHandler, CallbackQueryHandler, MessageHandler, filters
from database import get_or_create_user_settings, update_user_setting
from keyboards import get_main_menu_keyboard, get_settings_inline_keyboard

logger = logging.getLogger(__name__)

CURRENCY_INPUT, CYCLE_DAY_INPUT = 1, 2

COMMON_CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "EGP", "SAR", "AED"]

def describe_weekend_rule(weekend_rule: str, weekend_shift: str) -> str:
    rule = (weekend_rule or "sat_sun").lower()
    shift = (weekend_shift or "none").lower()
    if shift == "none" or rule == "none":
        return "Exact Date (No Weekend Shift)"
    wk = "Sat/Sun" if rule == "sat_sun" else "Fri/Sat"
    direction = "Previous Business Day" if shift == "previous" else "Following Business Day"
    return f"{direction} (if {wk})"

async def show_settings_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays settings overview."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)

    shift_desc = describe_weekend_rule(
        settings.get("weekend_rule", "sat_sun"),
        settings.get("weekend_shift", "none"),
    )
    notif_time = f"{settings['notification_hour']:02d}:{settings['notification_minute']:02d}"

    text = (
        f"⚙️ *SETTINGS & CONFIGURATION*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💱 *Currency:* `{settings['currency']}`\n"
        f"📆 *Salary Cycle Start Day:* Day {settings['cycle_day']} of every month\n"
        f"🔄 *Weekend Rule:* `{shift_desc}`\n"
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
        buttons.append([InlineKeyboardButton("✍️ Custom Day (1–28)", callback_data="cday_set_custom")])
        buttons.append([InlineKeyboardButton("🔙 Back", callback_data="back_to_settings")])

        await query.edit_message_text(
            "📆 *Select your monthly Salary Cycle Start Day (1–28):*",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )

    elif data == "cday_set_custom":
        await query.edit_message_text("✍️ Please send your salary start day as a number from `1` to `28` (e.g. `1`, `7`, `15`):", parse_mode="Markdown")
        return CYCLE_DAY_INPUT

    elif data.startswith("cday_set_"):
        d = max(1, min(28, int(data.replace("cday_set_", ""))))
        update_user_setting(user.id, "cycle_day", d)
        await query.edit_message_text(f"✅ Salary Cycle Start Day updated to *Day {d}*!", parse_mode="Markdown")
        await show_settings_menu(update, context)

    elif data == "set_shift_rule":
        settings = get_or_create_user_settings(user.id)
        cur_rule = settings.get("weekend_rule", "sat_sun")
        cur_shift = settings.get("weekend_shift", "none")
        buttons = [
            [
                InlineKeyboardButton(f"{'✅ ' if cur_rule == 'sat_sun' else ''}Sat & Sun Weekend", callback_data="wrule_sat_sun"),
                InlineKeyboardButton(f"{'✅ ' if cur_rule == 'fri_sat' else ''}Fri & Sat Weekend", callback_data="wrule_fri_sat"),
            ],
            [InlineKeyboardButton(f"{'✅ ' if cur_shift == 'none' else ''}📆 Exact Calendar Date (No Shift)", callback_data="shift_to_none")],
            [InlineKeyboardButton(f"{'✅ ' if cur_shift == 'previous' else ''}⬅️ Previous Business Day", callback_data="shift_to_previous")],
            [InlineKeyboardButton(f"{'✅ ' if cur_shift == 'next' else ''}➡️ Following Business Day", callback_data="shift_to_next")],
            [InlineKeyboardButton("🔙 Back", callback_data="back_to_settings")]
        ]
        await query.edit_message_text(
            "📅 *Weekend & Salary Date Shift Rule*\n\n"
            "Choose your region's weekend days and how your payday adjusts when it falls on a weekend:\n"
            "• *Exact Calendar Date:* Always starts on the exact day (e.g. Day 1).\n"
            "• *Previous Business Day:* Shifts earlier before the weekend.\n"
            "• *Following Business Day:* Shifts forward after the weekend.",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown"
        )

    elif data in ["wrule_sat_sun", "wrule_fri_sat", "wrule_none"]:
        val = data.replace("wrule_", "")
        update_user_setting(user.id, "weekend_rule", val)
        await query.edit_message_text("✅ Weekend calendar updated!", parse_mode="Markdown")
        await show_settings_menu(update, context)

    elif data in ["shift_to_none", "shift_to_previous", "shift_to_next"]:
        val = data.replace("shift_to_", "")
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

async def custom_cycle_day_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Processes custom cycle start day (1-28)."""
    user = update.effective_user
    raw = update.message.text.strip()
    try:
        day = int(raw)
        if not 1 <= day <= 28:
            raise ValueError
    except ValueError:
        await update.message.reply_text("⚠️ Please enter a whole number between `1` and `28`:", parse_mode="Markdown")
        return CYCLE_DAY_INPUT

    update_user_setting(user.id, "cycle_day", day)
    await update.message.reply_text(f"✅ Salary Cycle Start Day updated to *Day {day}*!", parse_mode="Markdown")
    await show_settings_menu(update, context)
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
