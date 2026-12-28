package com.salarytracker.app

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

object PrefsStore {
    private const val PREF_NAME = "st_native_store"
    private const val KEY_SERVER_URL = "server_url"
    private const val KEY_AUTH_TOKEN = "auth_token"
    private const val KEY_CYCLE_ID = "cycle_id"
    private const val KEY_CURRENCY = "currency"
    private const val KEY_CARD_CASH = "card_cash_enabled"
    private const val KEY_LANGUAGE = "language"
    private const val KEY_LAST_METHOD = "last_payment_method"
    private const val KEY_OFFLINE_QUEUE = "offline_tx_queue"

    val QUEUE_LOCK = Any()

    private fun prefs(ctx: Context) =
        ctx.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)

    fun getServerUrl(ctx: Context): String {
        val raw = prefs(ctx).getString(KEY_SERVER_URL, null)?.trim()
        return if (!raw.isNullOrEmpty() && raw.startsWith("http")) raw.trimEnd('/')
        else BuildConfig.APP_BASE_URL.trimEnd('/')
    }

    fun getToken(ctx: Context): String =
        prefs(ctx).getString(KEY_AUTH_TOKEN, "")?.trim() ?: ""

    fun getCycleId(ctx: Context): Long =
        prefs(ctx).getLong(KEY_CYCLE_ID, 0L)

    fun getCurrency(ctx: Context): String =
        prefs(ctx).getString(KEY_CURRENCY, "USD") ?: "USD"

    fun isCardCashEnabled(ctx: Context): Boolean =
        prefs(ctx).getBoolean(KEY_CARD_CASH, true)

    fun getLanguage(ctx: Context): String =
        prefs(ctx).getString(KEY_LANGUAGE, "en") ?: "en"

    fun getLastPaymentMethod(ctx: Context): String =
        prefs(ctx).getString(KEY_LAST_METHOD, "card") ?: "card"

    fun setLastPaymentMethod(ctx: Context, method: String) {
        val clean = if (method == "cash") "cash" else "card"
        prefs(ctx).edit().putString(KEY_LAST_METHOD, clean).apply()
    }

    fun syncAuth(
        ctx: Context,
        token: String,
        cycleId: Long,
        currency: String,
        serverUrl: String,
        cardCashEnabled: Boolean,
        language: String
    ) {
        val editor = prefs(ctx).edit()
        editor.putString(KEY_AUTH_TOKEN, token.trim())
        if (cycleId > 0) editor.putLong(KEY_CYCLE_ID, cycleId)
        if (currency.isNotBlank()) editor.putString(KEY_CURRENCY, currency.trim())
        if (serverUrl.startsWith("http")) editor.putString(KEY_SERVER_URL, serverUrl.trim().trimEnd('/'))
        editor.putBoolean(KEY_CARD_CASH, cardCashEnabled)
        if (language.isNotBlank()) editor.putString(KEY_LANGUAGE, language.trim().lowercase())
        editor.apply()
    }

    fun clearAuth(ctx: Context) {
        prefs(ctx).edit()
            .remove(KEY_AUTH_TOKEN)
            .remove(KEY_CYCLE_ID)
            .apply()
    }

    fun enqueueTx(ctx: Context, item: JSONObject) {
        synchronized(QUEUE_LOCK) {
            val arr = readQueueLocked(ctx)
            arr.put(item)
            writeQueueLocked(ctx, arr)
        }
    }

    fun getQueueJson(ctx: Context): String {
        synchronized(QUEUE_LOCK) {
            return readQueueLocked(ctx).toString()
        }
    }

    fun getPendingCount(ctx: Context): Int {
        synchronized(QUEUE_LOCK) {
            return readQueueLocked(ctx).length()
        }
    }

    fun peekFirst(ctx: Context): JSONObject? {
        synchronized(QUEUE_LOCK) {
            val arr = readQueueLocked(ctx)
            return if (arr.length() > 0) arr.optJSONObject(0) else null
        }
    }

    fun popFirst(ctx: Context) {
        synchronized(QUEUE_LOCK) {
            val arr = readQueueLocked(ctx)
            if (arr.length() == 0) return
            val next = JSONArray()
            for (i in 1 until arr.length()) {
                next.put(arr.get(i))
            }
            writeQueueLocked(ctx, next)
        }
    }

    private fun readQueueLocked(ctx: Context): JSONArray {
        val raw = prefs(ctx).getString(KEY_OFFLINE_QUEUE, "[]") ?: "[]"
        return try {
            JSONArray(raw)
        } catch (_: Exception) {
            JSONArray()
        }
    }

    private fun writeQueueLocked(ctx: Context, arr: JSONArray) {
        prefs(ctx).edit().putString(KEY_OFFLINE_QUEUE, arr.toString()).commit()
    }
}
