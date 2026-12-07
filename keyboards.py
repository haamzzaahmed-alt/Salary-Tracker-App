from typing import List, Dict, Any, Optional
from telegram import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from config import WEB_APP_URL
from cycle_manager import get_month_name

# Standard Categories with Emojis
CATEGORIES = [
    ("🍔 Food & Groceries", "Food & Groceries"),
    ("🚗 Transportation", "Transportation"),
    ("🛍️ Shopping", "Shopping"),
    ("💡 Utilities & Bills", "Utilities & Bills"),
    ("🏥 Health & Medical", "Health & Medical"),
    ("🎮 Entertainment", "Entertainment"),
    ("📦 Other", "Other")
]

def get_main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Persistent reply keyboard for fast one-tap navigation."""
    app_btn = (
        KeyboardButton("📱 Open App", web_app=WebAppInfo(url=WEB_APP_URL))
        if WEB_APP_URL.startswith("https://")
        else KeyboardButton("📱 Open App")
    )
    keyboard = [
        [app_btn, KeyboardButton("📊 Dashboard")],
        [KeyboardButton("💰 Balance"), KeyboardButton("🏦 Savings")],
        [KeyboardButton("💸 Add Expense"), KeyboardButton("💵 Add Credit")],
        [KeyboardButton("📜 Detailed Statement"), KeyboardButton("📅 Select Month")],
        [KeyboardButton("⚙️ Cycle Setup & Fixed"), KeyboardButton("🤖 AI Summary")],
        [KeyboardButton("💡 Spending Insights"), KeyboardButton("⚙️ Settings")],
        [KeyboardButton("❓ Help & Shortcuts")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_categories_inline_keyboard(action_type: str = "expense") -> InlineKeyboardMarkup:
    """Inline keyboard for selecting expense category."""
    buttons = []
    row = []
    for label, code in CATEGORIES:
        row.append(InlineKeyboardButton(label, callback_data=f"cat_{action_type}_{code}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")])
    return InlineKeyboardMarkup(buttons)

def get_undo_inline_keyboard(transaction_id: int) -> InlineKeyboardMarkup:
    """Button sent after every transaction to allow immediate one-tap undo."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Undo This Entry", callback_data=f"undo_{transaction_id}")]
    ])

def get_dashboard_actions_keyboard(cycle_id: int) -> InlineKeyboardMarkup:
    """Inline buttons under the dashboard message."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🤖 AI Summary", callback_data=f"aisum_{cycle_id}"),
            InlineKeyboardButton("📈 Visual Chart", callback_data=f"chart_{cycle_id}")
        ],
        [
            InlineKeyboardButton("📊 6-Month Trend", callback_data="trend_chart"),
            InlineKeyboardButton("📜 View Statement", callback_data=f"stmt_{cycle_id}")
        ],
        [
            InlineKeyboardButton("💡 Savings & Tips", callback_data=f"tips_{cycle_id}"),
            InlineKeyboardButton("📅 Change Month", callback_data="choose_month_dash")
        ],
        [
            InlineKeyboardButton("📥 Download CSV", callback_data=f"csv_{cycle_id}")
        ],
        [
            InlineKeyboardButton("🏦 + Add Remaining to Savings (Optional)", callback_data=f"savecyc_{cycle_id}")
        ]
    ])

def get_cycles_inline_keyboard(cycles: List[Dict[str, Any]], target: str = "dash") -> InlineKeyboardMarkup:
    """Generates a list of month buttons to let the user select any past or current month."""
    keyboard = []
    for c in cycles:
        label = f"🗓️ {get_month_name(c['month_key'])} ({c['cycle_start']} to {c['cycle_end']})"
        cb_data = f"view_{target}_{c['id']}"
        keyboard.append([InlineKeyboardButton(label, callback_data=cb_data)])
    
    keyboard.append([InlineKeyboardButton("🔙 Back to Main Menu", callback_data="back_to_menu")])
    return InlineKeyboardMarkup(keyboard)

def get_fixed_setup_keyboard(has_previous_fixed: bool = False) -> InlineKeyboardMarkup:
    """Buttons presented during monthly cycle fixed expenses setup."""
    keyboard = []
    if has_previous_fixed:
        keyboard.append([InlineKeyboardButton("📋 Copy Last Month's Fixed Expenses", callback_data="fixed_copy_last")])
    keyboard.append([InlineKeyboardButton("➕ Add Fixed Expense Item", callback_data="fixed_add_item")])
    keyboard.append([InlineKeyboardButton("📋 View Added Fixed Expenses", callback_data="fixed_view_items")])
    keyboard.append([InlineKeyboardButton("✅ Finish & Save Cycle Setup", callback_data="fixed_finish")])
    return InlineKeyboardMarkup(keyboard)

def get_settings_inline_keyboard() -> InlineKeyboardMarkup:
    """Settings menu inline buttons."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💱 Currency (USD / EUR / GBP / EGP...)", callback_data="set_currency")
        ],
        [
            InlineKeyboardButton("📆 Salary Cycle Start Day (1–28)", callback_data="set_cycle_day")
        ],
        [
            InlineKeyboardButton("📅 Weekend Days & Shift Rule", callback_data="set_shift_rule")
        ],
        [
            InlineKeyboardButton("⏰ Notification Reminder Hour", callback_data="set_notify_hour")
        ],
        [
            InlineKeyboardButton("🔙 Back", callback_data="back_to_menu")
        ]
    ])
