package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.DayOfWeek
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

class RemindersTest {
    private val zone = ZoneId.of("Europe/Amsterdam")
    private val defaults = ReminderSchedule.fromJson(null)

    private fun at(y: Int, m: Int, d: Int, hh: Int, mm: Int = 0) = ZonedDateTime.of(y, m, d, hh, mm, 0, 0, zone)

    @Test
    fun defaultsAreWeekdaysAt18AndSundayReview() {
        assertEquals(LocalTime.of(18, 0), defaults.at)
        assertEquals(setOf(DayOfWeek.MONDAY, DayOfWeek.TUESDAY, DayOfWeek.WEDNESDAY, DayOfWeek.THURSDAY, DayOfWeek.FRIDAY), defaults.days)
        assertEquals(DayOfWeek.SUNDAY, defaults.weeklyDay)
    }

    @Test
    fun weekdayBefore18IsToday() {
        assertEquals(at(2026, 12, 22, 18) to "daily", ReminderTimes.next(at(2026, 12, 22, 9), defaults))  // Tuesday
    }

    @Test
    fun fridayEveningSkipsSaturdayToSundayReview() {
        assertEquals(at(2026, 12, 27, 18) to "weekly", ReminderTimes.next(at(2026, 12, 25, 19), defaults))
    }

    @Test
    fun saturdayGoesToSunday() {
        assertEquals(at(2026, 12, 27, 18) to "weekly", ReminderTimes.next(at(2026, 12, 26, 8), defaults))
    }

    @Test
    fun customSettingsFromTheLaptop() {
        val s = ReminderSchedule.fromJson("""{"checkin_time": "20:30", "checkin_days": ["mon", "wed"], "weekly_day": "sat"}""")
        assertEquals(at(2026, 12, 23, 20, 30) to "daily", ReminderTimes.next(at(2026, 12, 22, 21), s))  // Tue → Wed
        assertEquals(at(2026, 12, 26, 20, 30) to "weekly", ReminderTimes.next(at(2026, 12, 24, 9), s))  // Thu → Sat
    }

    @Test
    fun badSettingsFallBackToDefaults() {
        val s = ReminderSchedule.fromJson("""{"checkin_time": "late", "checkin_days": [], "weekly_day": "never"}""")
        assertEquals(defaults, s)
        assertEquals(defaults, ReminderSchedule.fromJson("{not json"))
    }

    @Test
    fun keepsLocalTimeOnTheDstChange() {
        assertEquals(at(2027, 3, 29, 18) to "daily", ReminderTimes.next(at(2027, 3, 28, 19), defaults))  // after spring forward
    }

    @Test
    fun dueNowMatchesTheLaptopRule() {
        assertEquals("daily", ReminderTimes.dueKind(at(2026, 12, 22, 18, 30), defaults))
        assertNull(ReminderTimes.dueKind(at(2026, 12, 22, 17, 59), defaults))
        assertEquals("weekly", ReminderTimes.dueKind(at(2026, 12, 27, 19), defaults))
        assertNull(ReminderTimes.dueKind(at(2026, 12, 26, 19), defaults))  // Saturday
    }

    @Test
    fun summarySentence() {
        assertEquals("Your check-in reminder is at 18:00 on weekdays, and the weekly review on Sundays.",
            ReminderTimes.summary(defaults))
        val s = ReminderSchedule.fromJson("""{"checkin_time": "20:30", "checkin_days": ["mon", "wed"], "weekly_day": "sat"}""")
        assertEquals("Your check-in reminder is at 20:30 on Mondays and Wednesdays, and the weekly review on Saturdays.",
            ReminderTimes.summary(s))
    }
}

class ReminderDecisionTest {
    @Test
    fun remindsOnlyWhenDueNotDoneAndSyncedOnce() {
        assertEquals(true, ReminderTimes.shouldRemind("daily", done = false, everSynced = true))
        assertEquals(false, ReminderTimes.shouldRemind("daily", done = true, everSynced = true))
        assertEquals(false, ReminderTimes.shouldRemind(null, done = false, everSynced = true))
        // Before the first sync the phone can't know whether the laptop already checked in.
        assertEquals(false, ReminderTimes.shouldRemind("daily", done = false, everSynced = false))
    }
}
