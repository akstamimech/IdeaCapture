package app.ideacapture

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import org.json.JSONObject
import java.io.File
import java.time.DayOfWeek
import java.time.LocalTime
import java.time.ZonedDateTime
import java.time.format.TextStyle
import java.util.Locale

/**
 * The laptop's check-in settings as the phone reads them from `.app/schedule.json`. The phone
 * has no screen to change them; a missing or broken file means the shipped defaults.
 */
data class ReminderSchedule(val at: LocalTime, val days: Set<DayOfWeek>, val weeklyDay: DayOfWeek) {
    companion object {
        private val DEFAULT = ReminderSchedule(
            LocalTime.of(18, 0),
            setOf(DayOfWeek.MONDAY, DayOfWeek.TUESDAY, DayOfWeek.WEDNESDAY, DayOfWeek.THURSDAY, DayOfWeek.FRIDAY),
            DayOfWeek.SUNDAY,
        )

        private fun day(s: String): DayOfWeek? =
            DayOfWeek.values().firstOrNull { s.length >= 3 && it.name.take(3).equals(s.take(3), ignoreCase = true) }

        fun fromJson(text: String?): ReminderSchedule {
            if (text == null) return DEFAULT
            val j = try {
                JSONObject(text)
            } catch (e: Exception) {
                return DEFAULT
            }
            val at = try {
                val (h, m) = j.optString("checkin_time", "18:00").split(":")
                LocalTime.of(h.trim().toInt(), m.trim().toInt())
            } catch (e: Exception) {
                DEFAULT.at
            }
            val arr = j.optJSONArray("checkin_days")
            val parsed = (0 until (arr?.length() ?: 0)).map { day(arr!!.optString(it)) }
            val days = if (parsed.isEmpty() || parsed.any { it == null }) DEFAULT.days else parsed.filterNotNull().toSet()
            val weekly = day(j.optString("weekly_day", "sun")) ?: DEFAULT.weeklyDay
            return ReminderSchedule(at, days, weekly)
        }
    }
}

/** When check-ins are due: the same rule as the laptop's scheduler.due_kind. */
object ReminderTimes {
    private fun kindOn(day: DayOfWeek, s: ReminderSchedule): String? = when {
        day == s.weeklyDay -> "weekly"
        day in s.days -> "daily"
        else -> null
    }

    /** "daily" or "weekly" if that check-in's time has passed today, else null (done or not). */
    fun dueKind(now: ZonedDateTime, s: ReminderSchedule): String? =
        if (now.toLocalTime() < s.at) null else kindOn(now.dayOfWeek, s)

    /** The next check-in time after now, and its kind. */
    fun next(now: ZonedDateTime, s: ReminderSchedule): Pair<ZonedDateTime, String> {
        for (offset in 0L..7L) {
            val date = now.toLocalDate().plusDays(offset)
            val kind = kindOn(date.dayOfWeek, s) ?: continue
            val time = ZonedDateTime.of(date, s.at, now.zone)
            if (time.isAfter(now)) return time to kind
        }
        error("no check-in day")  // days is never empty
    }

    /** Remind only when a check-in is due, not done, and the phone has synced at least once
     *  (before that it can't know whether the laptop already checked in). */
    fun shouldRemind(kind: String?, done: Boolean, everSynced: Boolean): Boolean = kind != null && !done && everSynced

    fun summary(s: ReminderSchedule): String {
        fun plural(d: DayOfWeek) = d.getDisplayName(TextStyle.FULL, Locale.ENGLISH) + "s"
        val weekdays = setOf(DayOfWeek.MONDAY, DayOfWeek.TUESDAY, DayOfWeek.WEDNESDAY, DayOfWeek.THURSDAY, DayOfWeek.FRIDAY)
        val daily = s.days.filter { it != s.weeklyDay }.sorted()
        val days = if (daily.toSet() == weekdays) "weekdays" else {
            val names = daily.map(::plural)
            if (names.size <= 1) names.joinToString("") else names.dropLast(1).joinToString(", ") + " and " + names.last()
        }
        return "Your check-in reminder is at ${s.at} on $days, and the weekly review on ${plural(s.weeklyDay)}."
    }
}

/**
 * The phone can't open a check-in by itself, so it reminds: at check-in time a notification
 * that stays until the check-in is done on either device, posted again every hour.
 */
object Reminders {
    private const val CHANNEL = "checkin"
    private const val ID = 10
    const val ACTION_FIRE = "app.ideacapture.REMINDER"

    fun schedule(ctx: Context): ReminderSchedule =
        ReminderSchedule.fromJson(File(VaultMirror.forContext(ctx).dir, ".app/schedule.json").takeIf { it.isFile }?.readText())

    private fun alarm(ctx: Context, at: ZonedDateTime) {
        val intent = PendingIntent.getBroadcast(
            ctx, 0, Intent(ctx, ReminderReceiver::class.java).setAction(ACTION_FIRE),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        // Inexact (within 10 minutes): needs no special alarm permission.
        ctx.getSystemService(AlarmManager::class.java)
            .setWindow(AlarmManager.RTC_WAKEUP, at.toInstant().toEpochMilli(), 10 * 60 * 1000L, intent)
    }

    private fun doneToday(ctx: Context, kind: String, now: ZonedDateTime): Boolean =
        Bridge.isDone(ctx, kind, now.toLocalDate()).optBoolean("done", false)

    /** Decide now: remind (and look again in an hour) or wait for the next check-in time. */
    fun refresh(ctx: Context, sync: Boolean = false) {
        val now = ZonedDateTime.now()
        val s = schedule(ctx)
        alarm(ctx, now.plusHours(1))  // fallback first: if this check is cut short, reminders still come back
        val kind = ReminderTimes.dueKind(now, s)
        var done = kind == null || doneToday(ctx, kind, now)
        if (!done && sync) {
            runCatching { Sync.down(ctx) }.onFailure { Log.w(TAG, "Sync before the reminder failed: ${it.javaClass.simpleName}") }
            done = doneToday(ctx, kind!!, now)
        }
        if (ReminderTimes.shouldRemind(kind, done, everSynced = Prefs(ctx).lastSync > 0L)) {
            post(ctx)
            alarm(ctx, now.plusHours(1))
        } else {
            cancel(ctx)
            alarm(ctx, ReminderTimes.next(now, s).first)
        }
    }

    fun checkinSaved(ctx: Context) {
        cancel(ctx)
        alarm(ctx, ReminderTimes.next(ZonedDateTime.now(), schedule(ctx)).first)
    }

    private fun post(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, ctx.getString(R.string.reminder_channel), NotificationManager.IMPORTANCE_HIGH),
        )
        val open = PendingIntent.getActivity(
            ctx, 1, Intent(ctx, CheckinActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE,
        )
        val n = Notification.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_bulb)
            .setContentTitle(ctx.getString(R.string.reminder_title))
            .setContentText(ctx.getString(R.string.reminder_text))
            .setContentIntent(open)
            .setOngoing(true)
            .setCategory(Notification.CATEGORY_REMINDER)
            .build()
        runCatching { nm.notify(ID, n) }
        Log.i(TAG, "Check-in reminder shown")
    }

    private fun cancel(ctx: Context) {
        ctx.getSystemService(NotificationManager::class.java).cancel(ID)
    }
}

/** Fires at check-in time, every hour while one is due, and after a restart. */
class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        val ctx = context.applicationContext
        Thread {
            try {
                Reminders.refresh(ctx, sync = intent.action == Reminders.ACTION_FIRE)
            } catch (e: Exception) {
                Log.w(TAG, "Reminder check failed: ${e.javaClass.simpleName}")
            } finally {
                pending.finish()
            }
        }.start()
    }
}
