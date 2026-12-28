package com.salarytracker.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.view.View
import android.widget.RemoteViews

class QuickLogWidgetProvider : AppWidgetProvider() {

    override fun onUpdate(context: Context, appWidgetManager: AppWidgetManager, appWidgetIds: IntArray) {
        for (appWidgetId in appWidgetIds) {
            updateWidget(context, appWidgetManager, appWidgetId)
        }
    }

    companion object {
        fun updateAllWidgets(context: Context) {
            val appCtx = context.applicationContext
            val manager = AppWidgetManager.getInstance(appCtx)
            val ids = manager.getAppWidgetIds(ComponentName(appCtx, QuickLogWidgetProvider::class.java))
            for (id in ids) {
                updateWidget(appCtx, manager, id)
            }
        }

        private fun updateWidget(context: Context, manager: AppWidgetManager, widgetId: Int) {
            val views = RemoteViews(context.packageName, R.layout.widget_quick_log)
            val pendingCount = PrefsStore.getPendingCount(context)
            val tokenSet = PrefsStore.getToken(context).isNotBlank()
            val cardCashOn = PrefsStore.isCardCashEnabled(context)

            val badgeText = when {
                !tokenSet -> "Tap to link account"
                pendingCount > 0 -> "● $pendingCount waiting sync"
                else -> "Tap to log"
            }
            views.setTextViewText(R.id.widgetSyncBadge, badgeText)
            views.setViewVisibility(R.id.widgetWalletRow, if (cardCashOn) View.VISIBLE else View.GONE)

            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_IMMUTABLE else 0)

            // Tapping anywhere on the card opens floating QuickLogPopupActivity
            val defaultPopupIntent = Intent(context, QuickLogPopupActivity::class.java)
            val defaultPi = PendingIntent.getActivity(context, widgetId * 10 + 1, defaultPopupIntent, flags)
            views.setOnClickPendingIntent(R.id.widgetRoot, defaultPi)
            views.setOnClickPendingIntent(R.id.widgetInputPrompt, defaultPi)
            views.setOnClickPendingIntent(R.id.widgetSaveBar, defaultPi)

            // Tapping Card chip pre-selects Card
            val cardIntent = Intent(context, QuickLogPopupActivity::class.java).putExtra("payment_method", "card")
            views.setOnClickPendingIntent(
                R.id.widgetChipCard,
                PendingIntent.getActivity(context, widgetId * 10 + 2, cardIntent, flags)
            )

            // Tapping Cash chip pre-selects Cash
            val cashIntent = Intent(context, QuickLogPopupActivity::class.java).putExtra("payment_method", "cash")
            views.setOnClickPendingIntent(
                R.id.widgetChipCash,
                PendingIntent.getActivity(context, widgetId * 10 + 3, cashIntent, flags)
            )

            // Tapping Scan opens MainActivity straight into receipt camera
            val scanIntent = Intent(context, MainActivity::class.java)
                .putExtra("open_scan", true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            views.setOnClickPendingIntent(
                R.id.widgetScanBtn,
                PendingIntent.getActivity(context, widgetId * 10 + 4, scanIntent, flags)
            )

            manager.updateAppWidget(widgetId, views)
        }
    }
}
