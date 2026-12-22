package app.ideacapture

import android.content.Context
import android.content.SharedPreferences

/** The app's small settings, in one place. */
class Prefs(context: Context) {
    val sp: SharedPreferences = context.applicationContext.getSharedPreferences("idea_capture", Context.MODE_PRIVATE)

    var clientId: String
        get() = sp.getString("client_id", "").orEmpty()
        set(v) = sp.edit().putString("client_id", v.trim()).apply()

    /** Key code that opens capture (learned in Settings), or -1 for none. */
    var boundKey: Int
        get() = sp.getInt("bound_key", -1)
        set(v) = sp.edit().putInt("bound_key", v).apply()

    var volumeLongPress: Boolean
        get() = sp.getBoolean("volume_long_press", true)
        set(v) = sp.edit().putBoolean("volume_long_press", v).apply()

    /** While true, the key service reports every key it sees instead of acting on it. */
    var learning: Boolean
        get() = sp.getBoolean("learning", false)
        set(v) = sp.edit().putBoolean("learning", v).apply()

    var lastKeyCode: Int
        get() = sp.getInt("last_key_code", -1)
        set(v) = sp.edit().putInt("last_key_code", v).apply()

    var lastKeyName: String
        get() = sp.getString("last_key_name", "").orEmpty()
        set(v) = sp.edit().putString("last_key_name", v).apply()

    /** Speech language tag; the mic button cycles through LANGUAGES. */
    var language: String
        get() = sp.getString("language", LANGUAGES[0]).orEmpty()
        set(v) = sp.edit().putString("language", v).apply()

    var draft: String
        get() = sp.getString("draft", "").orEmpty()
        set(v) = sp.edit().putString("draft", v).apply()

    /** When the vault copy last synced with OneDrive (ms since epoch), 0 if never. */
    var lastSync: Long
        get() = sp.getLong("last_sync", 0L)
        set(v) = sp.edit().putLong("last_sync", v).apply()

    var lastSyncError: String
        get() = sp.getString("last_sync_error", "").orEmpty()
        set(v) = sp.edit().putString("last_sync_error", v).apply()

    /** A one-off message for the owner (e.g. the laptop's check-in was kept), shown once. */
    var lastNotice: String
        get() = sp.getString("last_notice", "").orEmpty()
        set(v) = sp.edit().putString("last_notice", v).apply()

    /** A sign-in waiting for the owner in the browser (PendingSignIn.encode), or "". */
    var pendingSignIn: String
        get() = sp.getString("pending_sign_in", "").orEmpty()
        set(v) = sp.edit().putString("pending_sign_in", v).commit().let { }

    /** Why the last sign-in failed, shown until the next attempt or success. */
    var signInMessage: String
        get() = sp.getString("sign_in_message", "").orEmpty()
        set(v) = sp.edit().putString("sign_in_message", v).apply()

    var lastUploadError: String
        get() = sp.getString("last_upload_error", "").orEmpty()
        set(v) = sp.edit().putString("last_upload_error", v).apply()

    companion object {
        val LANGUAGES = listOf("en-US", "hi-IN", "nl-NL")
        val LANGUAGE_LABELS = mapOf("en-US" to "EN", "hi-IN" to "HI", "nl-NL" to "NL")
    }
}
