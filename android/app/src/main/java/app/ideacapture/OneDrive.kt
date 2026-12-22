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

    private class Response(val code: Int, val bytes: ByteArray) {
        val body: String get() = String(bytes, Charsets.UTF_8)
    }

    /** One file or folder from a delta query. `path` is its vault path, null if not known. */
    data class Item(val id: String, val path: String?, val eTag: String, val folder: Boolean, val deleted: Boolean)

    data class DeltaPage(val items: List<Item>, val nextLink: String?, val deltaLink: String?)

    /** The file already exists on OneDrive (a check-in record: someone answered first). */
    class AlreadyExists(@Suppress("UNUSED_PARAMETER") path: String) : IOException("already on OneDrive")

    /** OneDrive has a newer version than the one the phone edited. */
    class Changed(@Suppress("UNUSED_PARAMETER") path: String) : IOException("changed on OneDrive")

    /** The saved delta position is too old; start again from scratch. */
    class DeltaExpired : IOException("delta position expired")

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
            val bytes = stream?.use { it.readBytes() } ?: ByteArray(0)
            return Response(code, bytes)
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

    /** Uploads one captured thought (a name clash is renamed); throws so it stays in the outbox. */
    fun upload(relativePath: String, content: ByteArray): Pair<String, String> {
        val r = graph(GraphPaths.uploadUrl(relativePath), "PUT", content)
        if (r.code !in 200..299) fail("upload", r)
        return etagAndId(r)
    }

    private fun auth(t: String) = mapOf("Authorization" to "Bearer $t", "Content-Type" to "text/markdown; charset=utf-8")

    /** A Graph call with the access token, refreshed once on 401. */
    private fun graph(url: String, method: String, body: ByteArray? = null, extra: Map<String, String> = emptyMap()): Response {
        var r = request(url, method, body, auth(token()) + extra)
        if (r.code == 401) r = request(url, method, body, auth(token(forceRefresh = true)) + extra)
        return r
    }

    private fun fail(what: String, r: Response): Nothing =
        throw IOException("OneDrive said ${r.code} to $what")  // no body: it can echo file names

    /** A page of changes in the vault folder since `link` (null: everything). */
    fun delta(link: String?): DeltaPage {
        val r = graph(link ?: GraphPaths.DELTA, "GET")
        if (r.code == 410) throw DeltaExpired()
        if (r.code != 200) fail("delta", r)
        val j = JSONObject(r.body)
        val arr = j.optJSONArray("value")
        val items = (0 until (arr?.length() ?: 0)).map { i ->
            val o = arr!!.getJSONObject(i)
            val parent = o.optJSONObject("parentReference")?.optString("path").orEmpty()
            val name = o.optString("name")
            Item(
                id = o.getString("id"),
                path = if (parent.isNotEmpty() && name.isNotEmpty()) GraphPaths.relativePath(parent, name) else null,
                eTag = o.optString("eTag"),
                folder = o.has("folder") || o.has("root"),
                deleted = o.has("deleted"),
            )
        }
        return DeltaPage(items, j.optString("@odata.nextLink").ifEmpty { null }, j.optString("@odata.deltaLink").ifEmpty { null })
    }

    fun downloadById(id: String): ByteArray {
        val r = graph(GraphPaths.contentById(id), "GET")
        if (r.code != 200) fail("download", r)
        return r.bytes
    }

    /** The current version of a file, or null if it isn't there: (content, eTag, id). */
    fun fetch(path: String): Triple<ByteArray, String, String>? {
        val meta = graph(GraphPaths.itemUrl(path), "GET")
        if (meta.code == 404) return null
        if (meta.code != 200) fail("item", meta)
        val j = JSONObject(meta.body)
        val id = j.getString("id")
        return Triple(downloadById(id), j.optString("eTag"), id)
    }

    private fun etagAndId(r: Response): Pair<String, String> {
        val j = JSONObject(r.body.ifEmpty { "{}" })
        return j.optString("eTag") to j.optString("id")
    }

    /** Creates a file that must not exist yet. Returns (eTag, id). */
    fun uploadNew(path: String, content: ByteArray): Pair<String, String> {
        val r = graph(GraphPaths.uploadUrl(path, "fail"), "PUT", content)
        if (r.code == 409) throw AlreadyExists(path)
        if (r.code !in 200..299) fail("upload", r)
        return etagAndId(r)
    }

    /** Replaces a file only if OneDrive still has the version `etag`. Returns (eTag, id). */
    fun uploadIfMatch(path: String, content: ByteArray, etag: String): Pair<String, String> {
        val r = graph(GraphPaths.uploadUrl(path, "replace"), "PUT", content, mapOf("If-Match" to etag))
        if (r.code == 412) throw Changed(path)
        if (r.code !in 200..299) fail("upload", r)
        return etagAndId(r)
    }

    /** Deletes a file if OneDrive still has the version `etag`; a file already gone is fine. */
    fun delete(path: String, etag: String?) {
        val r = graph(GraphPaths.itemUrl(path), "DELETE", null, etag?.let { mapOf("If-Match" to it) } ?: emptyMap())
        if (r.code == 412) throw Changed(path)
        if (r.code != 204 && r.code != 404) fail("delete", r)
    }
}
