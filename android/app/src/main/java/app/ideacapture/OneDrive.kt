package app.ideacapture

import android.content.Context
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

class AuthException(message: String) : Exception(message)

/** Device-code sign-in to a personal Microsoft account, and uploads to its OneDrive. */
class OneDrive(context: Context) {
    private val prefs = Prefs(context)
    private val tokens = TokenStore(context)
    private var accessToken: String? = null
    private var accessExpires = 0L

    companion object {
        private const val AUTH = "https://login.microsoftonline.com/consumers/oauth2/v2.0"
        const val SCOPE = "Files.ReadWrite offline_access"
    }

    data class DeviceCode(
        val deviceCode: String,
        val userCode: String,
        val verificationUri: String,
        val intervalSec: Int,
        val expiresAt: Long,
    )

    private class Response(val code: Int, val body: String)

    private fun request(url: String, method: String, body: ByteArray?, headers: Map<String, String>): Response {
        val conn = URL(url).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            headers.forEach { (k, v) -> conn.setRequestProperty(k, v) }
            if (body != null) {
                conn.doOutput = true
                conn.setFixedLengthStreamingMode(body.size)
                conn.outputStream.use { it.write(body) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            return Response(code, text)
        } finally {
            conn.disconnect()
        }
    }

    private fun form(url: String, fields: Map<String, String>): Response {
        val body = fields.entries.joinToString("&") { (k, v) ->
            URLEncoder.encode(k, "UTF-8") + "=" + URLEncoder.encode(v, "UTF-8")
        }.toByteArray(Charsets.UTF_8)
        return request(url, "POST", body, mapOf("Content-Type" to "application/x-www-form-urlencoded"))
    }

    private fun requireClientId(): String =
        prefs.clientId.ifEmpty { throw AuthException("Add your app's client ID in Settings first.") }

    /** Step 1: get a code to type in at Microsoft's sign-in page. */
    fun startSignIn(): DeviceCode {
        val r = form("$AUTH/devicecode", mapOf("client_id" to requireClientId(), "scope" to SCOPE))
        val j = JSONObject(r.body.ifEmpty { "{}" })
        if (r.code != 200) throw AuthException(j.optString("error_description", "Sign-in could not start (${r.code})."))
        return DeviceCode(
            j.getString("device_code"),
            j.getString("user_code"),
            j.optString("verification_uri", "https://www.microsoft.com/link"),
            j.optInt("interval", 5),
            System.currentTimeMillis() + j.optLong("expires_in", 900) * 1000,
        )
    }

    /** Step 2: ask once whether sign-in finished. True when connected, false while still waiting. */
    fun pollSignIn(code: DeviceCode): Boolean {
        val r = form(
            "$AUTH/token",
            mapOf(
                "grant_type" to "urn:ietf:params:oauth:grant-type:device_code",
                "client_id" to requireClientId(),
                "device_code" to code.deviceCode,
            ),
        )
        val j = JSONObject(r.body.ifEmpty { "{}" })
        if (r.code == 200) {
            storeTokens(j)
            return true
        }
        return when (j.optString("error")) {
            "authorization_pending", "slow_down" -> false
            "expired_token" -> throw AuthException("The code expired. Start again.")
            "authorization_declined" -> throw AuthException("Sign-in was declined.")
            else -> throw AuthException(j.optString("error_description", "Sign-in failed (${r.code})."))
        }
    }

    private fun storeTokens(j: JSONObject) {
        accessToken = j.getString("access_token")
        accessExpires = System.currentTimeMillis() + (j.optLong("expires_in", 3600) - 120) * 1000
        j.optString("refresh_token").takeIf { it.isNotEmpty() }?.let { tokens.refreshToken = it }
    }

    fun signOut() {
        tokens.refreshToken = null
        accessToken = null
    }

    private fun token(forceRefresh: Boolean = false): String {
        val current = accessToken
        if (!forceRefresh && current != null && System.currentTimeMillis() < accessExpires) return current
        val refresh = tokens.refreshToken ?: throw AuthException("Not connected to OneDrive.")
        val r = form(
            "$AUTH/token",
            mapOf(
                "grant_type" to "refresh_token",
                "client_id" to requireClientId(),
                "refresh_token" to refresh,
                "scope" to SCOPE,
            ),
        )
        val j = JSONObject(r.body.ifEmpty { "{}" })
        if (r.code != 200) {
            if (j.optString("error") == "invalid_grant") tokens.refreshToken = null
            throw AuthException(j.optString("error_description", "Could not refresh sign-in (${r.code})."))
        }
        storeTokens(j)
        return accessToken!!
    }

    /** Uploads one thought; throws on failure so the caller keeps it in the outbox. */
    fun upload(relativePath: String, content: ByteArray) {
        var r = request(GraphPaths.uploadUrl(relativePath), "PUT", content, auth(token()))
        if (r.code == 401) r = request(GraphPaths.uploadUrl(relativePath), "PUT", content, auth(token(forceRefresh = true)))
        if (r.code !in 200..299) throw IOException("OneDrive said ${r.code}: ${r.body.take(200)}")
    }

    private fun auth(t: String) = mapOf("Authorization" to "Bearer $t", "Content-Type" to "text/markdown; charset=utf-8")
}
