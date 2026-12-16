package app.ideacapture

enum class KeyDecision { PASS, CONSUME, OPEN, START_TIMER, LOWER_VOLUME }

/**
 * Which hardware key presses open Idea Capture. Pure logic, so it can be tested off-device;
 * KeyService feeds it key events and carries out its decisions.
 *
 * - The bound key (learned in Settings, e.g. the Plus Key) opens capture on press.
 * - With volumeLongPress on, holding volume-down opens capture; a short press still lowers the
 *   volume (the service performs that, since it had to hold the event back to tell them apart).
 */
class KeyRules(var boundKey: Int?, var volumeLongPress: Boolean) {
    companion object {
        const val VOLUME_DOWN = 25 // KeyEvent.KEYCODE_VOLUME_DOWN
        const val LONG_PRESS_MS = 600L
    }

    private var volumeHeld = false
    private var volumeOpened = false
    private var boundHeld = false

    fun onDown(code: Int, timeMs: Long): KeyDecision {
        if (code == boundKey) {
            if (boundHeld) return KeyDecision.CONSUME
            boundHeld = true
            return KeyDecision.OPEN
        }
        if (volumeLongPress && code == VOLUME_DOWN) {
            if (volumeHeld) return KeyDecision.CONSUME
            volumeHeld = true
            volumeOpened = false
            return KeyDecision.START_TIMER
        }
        return KeyDecision.PASS
    }

    fun onUp(code: Int, timeMs: Long): KeyDecision {
        if (code == boundKey) {
            boundHeld = false
            return KeyDecision.CONSUME
        }
        if (volumeLongPress && code == VOLUME_DOWN && volumeHeld) {
            volumeHeld = false
            return if (volumeOpened) KeyDecision.CONSUME else KeyDecision.LOWER_VOLUME
        }
        return KeyDecision.PASS
    }

    fun onTimer(code: Int): KeyDecision {
        if (code == VOLUME_DOWN && volumeHeld && !volumeOpened) {
            volumeOpened = true
            return KeyDecision.OPEN
        }
        return KeyDecision.PASS
    }
}
