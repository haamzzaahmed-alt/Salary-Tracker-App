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
            views.setViewVisibility(R.id.widgetPendingDot, if (pendingCount > 0) View.VISIBLE else View.GONE)

            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_IMMUTABLE else 0)

            val popupIntent = Intent(context, QuickLogPopupActivity::class.java)
            val popupPi = PendingIntent.getActivity(context, widgetId, popupIntent, flags)
            views.setOnClickPendingIntent(R.id.widgetRoot, popupPi)

            manager.updateAppWidget(widgetId, views)
        }
    }
}
