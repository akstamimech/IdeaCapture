package app.ideacapture

import android.accessibilityservice.AccessibilityService
import android.content.Intent
import android.content.SharedPreferences
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.view.KeyEvent
import android.view.accessibility.AccessibilityEvent

/**
 * Listens to hardware keys (accessibility permission) to open capture from a button:
 * a key learned in Settings (the Plus Key, if OnePlus passes it to apps) or holding volume-down.
 * It reads no screen content; it only sees key presses.
 */
class KeyService : AccessibilityService(), SharedPreferences.OnSharedPreferenceChangeListener {
    private lateinit var prefs: Prefs
    private val rules = KeyRules(null, false)
    private val handler = Handler(Looper.getMainLooper())

    override fun onServiceConnected() {
        prefs = Prefs(this)
        prefs.sp.registerOnSharedPreferenceChangeListener(this)
        loadRules()
    }

    override fun onDestroy() {
        if (::prefs.isInitialized) prefs.sp.unregisterOnSharedPreferenceChangeListener(this)
        super.onDestroy()
    }

    override fun onSharedPreferenceChanged(sp: SharedPreferences?, key: String?) = loadRules()

    private fun loadRules() {
        rules.boundKey = prefs.boundKey.takeIf { it >= 0 }
        rules.volumeLongPress = prefs.volumeLongPress
    }

    override fun onKeyEvent(event: KeyEvent): Boolean {
        if (prefs.learning) {
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                prefs.lastKeyName = KeyEvent.keyCodeToString(event.keyCode) + " (scan ${event.scanCode})"
                prefs.lastKeyCode = event.keyCode
            }
            return false
        }
        val code = event.keyCode
        val decision = when (event.action) {
            KeyEvent.ACTION_DOWN -> rules.onDown(code, event.eventTime)
            KeyEvent.ACTION_UP -> rules.onUp(code, event.eventTime)
            else -> KeyDecision.PASS
        }
        return when (decision) {
            KeyDecision.PASS -> false
            KeyDecision.CONSUME -> true
            KeyDecision.OPEN -> {
                openCapture()
                true
            }
            KeyDecision.START_TIMER -> {
                handler.postDelayed({
                    if (rules.onTimer(code) == KeyDecision.OPEN) openCapture()
                }, KeyRules.LONG_PRESS_MS)
                true
            }
            KeyDecision.LOWER_VOLUME -> {
                getSystemService(AudioManager::class.java).adjustSuggestedStreamVolume(
                    AudioManager.ADJUST_LOWER, AudioManager.USE_DEFAULT_STREAM_TYPE, AudioManager.FLAG_SHOW_UI,
                )
                true
            }
        }
    }

    private fun openCapture() {
        startActivity(Intent(this, CaptureActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}

    override fun onInterrupt() {}
}
