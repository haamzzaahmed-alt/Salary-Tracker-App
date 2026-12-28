package com.salarytracker.app

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

class SyncWorker(appContext: Context, params: WorkerParameters) : Worker(appContext, params) {

    override fun doWork(): Result {
        val allSynced = flushQueueNow(applicationContext)
        return if (allSynced) Result.success() else Result.retry()
    }

    companion object {
        private const val UNIQUE_WORK_NAME = "salary_tracker_widget_sync"

        fun enqueueOneTimeSync(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context.applicationContext)
                .enqueueUniqueWork(UNIQUE_WORK_NAME, ExistingWorkPolicy.KEEP, req)
        }

        /**
         * Synchronously flushes offline widget entries FIFO to /api/transactions.
         * Returns true if queue is now empty (or token missing), false on transient network/5xx failure.
         */
        fun flushQueueNow(context: Context): Boolean {
            val token = PrefsStore.getToken(context)
            if (token.isBlank()) return true
            val serverUrl = PrefsStore.getServerUrl(context)

            synchronized(PrefsStore.QUEUE_LOCK) {
                while (true) {
                    val item = PrefsStore.peekFirst(context) ?: break
                    val code = postTransaction(serverUrl, token, item)
                    if (code in 200..299) {
                        PrefsStore.popFirst(context)
                    } else if (code == 400 || code == 404 || code == 422) {
                        // Drop malformed/permanent client errors so remaining items still sync
                        PrefsStore.popFirst(context)
                    } else if (code == 401 || code == 403) {
                        // Auth expired: keep in phone queue until user signs in inside MainActivity
                        QuickLogWidgetProvider.updateAllWidgets(context)
                        return true
                    } else {
                        // Network failure (-1) or server 5xx: keep safely on phone and retry later
                        QuickLogWidgetProvider.updateAllWidgets(context)
                        return false
                    }
                }
            }
            QuickLogWidgetProvider.updateAllWidgets(context)
            return true
        }

        private fun postTransaction(serverUrl: String, token: String, item: JSONObject): Int {
            var conn: HttpURLConnection? = null
            return try {
                val url = URL("$serverUrl/api/transactions")
                conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 8000
                    readTimeout = 10000
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json; charset=UTF-8")
                    setRequestProperty("Authorization", "Bearer $token")
                }

                val payload = JSONObject().apply {
                    val cid = item.optLong("cycle_id", 0L)
                    if (cid > 0L) put("cycle_id", cid)
                    put("type", item.optString("type", "expense"))
                    put("amount", item.optDouble("amount", 0.0))
                    put("note", item.optString("note", ""))
                    put("category", item.optString("category", "auto"))
                    put("payment_method", item.optString("payment_method", "card"))
                }

                OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                    writer.write(payload.toString())
                    writer.flush()
                }
                conn.responseCode
            } catch (_: Exception) {
                -1
            } finally {
                conn?.disconnect()
            }
        }
    }
}
