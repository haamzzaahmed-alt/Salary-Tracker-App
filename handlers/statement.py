import io
import logging
from datetime import datetime
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes
from config import DEFAULT_CURRENCY, WEEKEND_RULE, WEEKEND_SHIFT, CYCLE_DAY
from cycle_manager import get_active_cycle, get_month_name
from database import (
    get_or_create_user_settings,
    get_or_create_cycle,
    get_cycle_by_id,
    get_cycle_transactions,
    count_cycle_transactions,
    export_cycle_transactions_csv
)
from keyboards import get_main_menu_keyboard, get_cycles_inline_keyboard

logger = logging.getLogger(__name__)

PAGE_SIZE = 8

def format_statement_page(cycle: dict, transactions: list, page: int, total_pages: int, currency: str) -> str:
    month_name = get_month_name(cycle['month_key'])
    header = [
        f"📜 *DETAILED STATEMENT — {month_name.upper()}*",
        f"📅 Period: `{cycle['cycle_start']}` to `{cycle['cycle_end']}`",
        f"📄 Page {page + 1} of {max(1, total_pages)}",
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
    ]

    if not transactions:
        header.append("_(No transactions logged for this period)_")
        return "\n".join(header)

    body = []
    for t in transactions:
        ts = datetime.fromisoformat(t['timestamp']).strftime("%d %b %H:%M")
        if t['type'] == 'expense':
            sign = "➖"
            color_sym = "-"
        else:
            sign = "➕"
            color_sym = "+"

        method_icon = "💵 Cash" if (t.get('payment_method') or 'card') == 'cash' else "💳 Card"
        body.append(
            f"{sign} *{color_sym}{t['amount']:,.2f} {currency}* | *{t['category']}* ({method_icon})\n"
            f"   📝 _{t['note']}_\n"
            f"   🕒 `{ts}` (ID: #{t['id']})\n"
        )

    return "\n".join(header + body)

def get_statement_pagination_keyboard(cycle_id: int, page: int, total_pages: int) -> InlineKeyboardMarkup:
    buttons = []
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton("◀️ Previous", callback_data=f"stmtpage_{cycle_id}_{page - 1}"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton("Next ▶️", callback_data=f"stmtpage_{cycle_id}_{page + 1}"))

    if nav_row:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton("📥 Download CSV File", callback_data=f"csv_{cycle_id}"),
        InlineKeyboardButton("📊 Back to Dashboard", callback_data=f"view_dash_{cycle_id}")
    ])
    return InlineKeyboardMarkup(buttons)

async def show_statement_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Entry point for /statement or clicking Detailed Statement."""
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)
    shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
    cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
    weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)

    start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
    cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())

    await display_statement(update, cycle['id'], page=0, currency=currency)

async def display_statement(update: Update, cycle_id: int, page: int, currency: str):
    cycle = get_cycle_by_id(cycle_id)
    if not cycle:
        return

    total_count = count_cycle_transactions(cycle_id)
    total_pages = max(1, (total_count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))

    transactions = get_cycle_transactions(cycle_id, limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    text = format_statement_page(cycle, transactions, page, total_pages, currency)
    keyboard = get_statement_pagination_keyboard(cycle_id, page, total_pages)

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")

async def handle_statement_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles pagination buttons."""
    query = update.callback_query
    data = query.data
    user = update.effective_user
    settings = get_or_create_user_settings(user.id)
    currency = settings.get("currency", DEFAULT_CURRENCY)

    if data.startswith("stmtpage_"):
        parts = data.split("_")
        cycle_id = int(parts[1])
        page = int(parts[2])
        await display_statement(update, cycle_id, page, currency)
    elif data.startswith("stmt_"):
        cycle_id = int(data.replace("stmt_", ""))
        await display_statement(update, cycle_id, 0, currency)

async def handle_csv_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Exports and sends transactions as a CSV file attachment."""
    query = update.callback_query
    if query:
        await query.answer("Preparing CSV file...")
        data = query.data
        cycle_id = int(data.replace("csv_", ""))
        user = update.effective_user
        msg_target = query.message
    else:
        user = update.effective_user
        settings = get_or_create_user_settings(user.id)
        shift_dir = settings.get("weekend_shift", WEEKEND_SHIFT)
        cycle_day = int(settings.get("cycle_day", CYCLE_DAY))
        weekend_rule = settings.get("weekend_rule", WEEKEND_RULE)
        start_date, end_date, month_key = get_active_cycle(shift_direction=shift_dir, cycle_day=cycle_day, weekend_rule=weekend_rule)
        cycle = get_or_create_cycle(user.id, month_key, start_date.isoformat(), end_date.isoformat())
        cycle_id = cycle['id']
        msg_target = update.message

    cycle = get_cycle_by_id(cycle_id)
    csv_str = export_cycle_transactions_csv(cycle_id)
    month_key = cycle['month_key'] if cycle else "transactions"

    # Convert to bytes
    csv_bytes = io.BytesIO(csv_str.encode('utf-8-sig'))
    csv_bytes.name = f"salary_statement_{month_key}.csv"

    await msg_target.reply_document(
        document=csv_bytes,
        filename=f"salary_statement_{month_key}.csv",
        caption=f"📁 *Detailed Transaction Statement for {get_month_name(month_key)}*",
        parse_mode="Markdown"
    )
