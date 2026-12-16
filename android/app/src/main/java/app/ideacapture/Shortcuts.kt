package app.ideacapture

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.content.Intent
import android.os.Build
import android.service.quicksettings.TileService
import android.widget.RemoteViews

fun capturePendingIntent(context: Context): PendingIntent = PendingIntent.getActivity(
    context, 0,
    Intent(context, CaptureActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
)

/** Quick-settings tile: pull down the shade, tap "Idea". */
class CaptureTile : TileService() {
    @SuppressLint("StartActivityAndCollapseDeprecated")
    override fun onClick() {
        val open = {
            if (Build.VERSION.SDK_INT >= 34) {
                startActivityAndCollapse(capturePendingIntent(this))
            } else {
                @Suppress("DEPRECATION")
                startActivityAndCollapse(Intent(this, CaptureActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
        if (isLocked) unlockAndRun { open() } else open()
    }
}

/** Home-screen widget: one tap opens capture. */
class CaptureWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val views = RemoteViews(context.packageName, R.layout.widget).apply {
            setOnClickPendingIntent(R.id.widget_button, capturePendingIntent(context))
        }
        manager.updateAppWidget(ids, views)
    }
}
