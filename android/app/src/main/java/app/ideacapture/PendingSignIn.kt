package app.ideacapture

/**
 * A OneDrive sign-in in progress, written down so it survives Android closing the app while the
 * owner signs in in the browser: Settings picks the waiting up again when it reopens.
 */
object PendingSignIn {
    fun encode(c: OneDrive.DeviceCode): String =
        listOf(c.deviceCode, c.userCode, c.verificationUri, c.intervalSec.toString(), c.expiresAt.toString()).joinToString("|")

    fun decode(s: String): OneDrive.DeviceCode? {
        val p = s.split("|")
        if (p.size != 5) return null
        val interval = p[3].toIntOrNull() ?: return null
        val expires = p[4].toLongOrNull() ?: return null
        return OneDrive.DeviceCode(p[0], p[1], p[2], interval, expires)
    }

    fun resumable(c: OneDrive.DeviceCode?, now: Long = System.currentTimeMillis()): Boolean = c != null && now < c.expiresAt
}
