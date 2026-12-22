package app.ideacapture

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent

/** One-off notices to the owner, separate from the check-in reminder. */
object Notices {
    private const val CHANNEL = "notices"
    private const val ID_LAPTOP_WON = 20

    private fun channel(ctx: Context): NotificationManager {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, ctx.getString(R.string.notices_channel), NotificationManager.IMPORTANCE_DEFAULT),
        )
        return nm
    }

    /** The laptop's check-in reached OneDrive first; the phone's answers for that day weren't applied. */
    fun laptopWon(ctx: Context) {
        val open = PendingIntent.getActivity(
            ctx, 0, Intent(ctx, SettingsActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        val n = Notification.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_bulb)
            .setContentTitle(ctx.getString(R.string.app_name))
            .setContentText(Uploads.LAPTOP_WON)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        runCatching { channel(ctx).notify(ID_LAPTOP_WON, n) }
    }
}
