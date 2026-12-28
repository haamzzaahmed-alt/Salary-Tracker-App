package com.salarytracker.app

object CategoryDetector {
    private val RULES: List<Pair<String, List<String>>> = listOf(
        "Food & Groceries" to listOf(
            "coffee", "tea", "cafe", "starbucks", "costa", "breakfast", "lunch", "dinner",
            "food", "supermarket", "grocery", "groceries", "carrefour", "kfc", "mcdonalds",
            "burger", "pizza", "shawarma", "falafel", "bread", "milk", "cheese", "snack",
            "meat", "chicken", "fruit", "vegetable", "water", "juice", "restaurant", "dining"
        ),
        "Transportation" to listOf(
            "uber", "careem", "taxi", "gas", "petrol", "fuel", "bus", "metro", "subway",
            "train", "flight", "parking", "car", "mechanic", "oil", "toll", "ride"
        ),
        "Shopping" to listOf(
            "amazon", "noon", "zara", "h&m", "clothes", "shoes", "shirt", "pants", "dress",
            "perfume", "watch", "electronics", "gadget", "shopping", "mall", "market"
        ),
        "Utilities & Bills" to listOf(
            "electricity", "water bill", "gas bill", "internet", "wifi", "bill", "recharge",
            "phone", "mobile", "orange", "vodafone", "we", "etisalat", "du", "stc", "maintenance"
        ),
        "Health & Medical" to listOf(
            "pharmacy", "medicine", "doctor", "clinic", "hospital", "dentist", "vitamins",
            "medical", "checkup", "therapy", "lab", "test"
        ),
        "Entertainment" to listOf(
            "cinema", "movie", "netflix", "spotify", "youtube", "game", "steam", "playstation",
            "outing", "party", "trip", "vacation", "hotel", "beach", "subscription"
        )
    )

    private val EMOJIS = mapOf(
        "Food & Groceries" to "🍔",
        "Transportation" to "🚗",
        "Shopping" to "🛍️",
        "Utilities & Bills" to "💡",
        "Health & Medical" to "🏥",
        "Entertainment" to "🎮",
        "Other" to "📦"
    )

    fun detect(note: String): String {
        val lower = note.lowercase()
        for ((cat, words) in RULES) {
            for (w in words) {
                val pattern = Regex("\\b" + Regex.escape(w) + "\\b")
                if (pattern.containsMatchIn(lower)) return cat
            }
        }
        return "Other"
    }

    fun emoji(cat: String): String = EMOJIS[cat] ?: "📦"
}
