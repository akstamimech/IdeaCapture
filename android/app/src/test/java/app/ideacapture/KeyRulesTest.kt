package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Test

class KeyRulesTest {
    private val volDown = KeyRules.VOLUME_DOWN
    private val plus = 287 // whatever code the Plus Key turns out to send

    @Test
    fun boundKeyOpensCaptureAndIsConsumed() {
        val r = KeyRules(boundKey = plus, volumeLongPress = false)
        assertEquals(KeyDecision.OPEN, r.onDown(plus, 0))
        assertEquals(KeyDecision.CONSUME, r.onDown(plus, 50))  // key repeat
        assertEquals(KeyDecision.CONSUME, r.onUp(plus, 100))
    }

    @Test
    fun otherKeysPassThrough() {
        val r = KeyRules(boundKey = plus, volumeLongPress = false)
        assertEquals(KeyDecision.PASS, r.onDown(volDown, 0))
        assertEquals(KeyDecision.PASS, r.onUp(volDown, 10))
        assertEquals(KeyDecision.PASS, KeyRules(null, false).onDown(plus, 0))
    }

    @Test
    fun shortVolumePressStillLowersVolume() {
        val r = KeyRules(boundKey = null, volumeLongPress = true)
        assertEquals(KeyDecision.START_TIMER, r.onDown(volDown, 0))
        assertEquals(KeyDecision.LOWER_VOLUME, r.onUp(volDown, 200))
        assertEquals(KeyDecision.PASS, r.onTimer(volDown))  // timer fired late: ignored
    }

    @Test
    fun longVolumePressOpensCaptureOnce() {
        val r = KeyRules(boundKey = null, volumeLongPress = true)
        assertEquals(KeyDecision.START_TIMER, r.onDown(volDown, 0))
        assertEquals(KeyDecision.CONSUME, r.onDown(volDown, 300))  // key repeat while held
        assertEquals(KeyDecision.OPEN, r.onTimer(volDown))
        assertEquals(KeyDecision.CONSUME, r.onUp(volDown, 900))
        assertEquals(KeyDecision.START_TIMER, r.onDown(volDown, 2000))  // next press starts fresh
    }
}
