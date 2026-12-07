import re

CATEGORIES = [
    ("🍔 Food & Groceries", "Food & Groceries"),
    ("🚗 Transportation", "Transportation"),
    ("🛍️ Shopping", "Shopping"),
    ("💡 Utilities & Bills", "Utilities & Bills"),
    ("🏥 Health & Medical", "Health & Medical"),
    ("🎮 Entertainment", "Entertainment"),
    ("📦 Other", "Other"),
]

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
            if re.search(r'\b' + re.escape(kw) + r'\b', note_lower):
                return cat
    return "Other"
