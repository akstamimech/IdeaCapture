package app.ideacapture

import java.net.URLEncoder

/** Microsoft Graph addresses for the vault in the signed-in person's OneDrive. */
object GraphPaths {
    const val VAULT_FOLDER = "Idea Vault"
    private const val GRAPH = "https://graph.microsoft.com/v1.0"

    private fun encodeSegment(s: String): String =
        URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    private fun encodedPath(relativePath: String): String =
        ("$VAULT_FOLDER/$relativePath").split('/').joinToString("/") { encodeSegment(it) }

    /**
     * PUT target that creates the file (and any missing folders). On a name clash: "rename"
     * keeps both (captures), "fail" refuses (a check-in record), "replace" overwrites (used with
     * If-Match, so only the version the phone started from is replaced).
     */
    fun uploadUrl(relativePath: String, conflict: String = "rename"): String =
        "$GRAPH/me/drive/root:/${encodedPath(relativePath)}:/content?@microsoft.graph.conflictBehavior=$conflict"

    /** The file's item (metadata, eTag; DELETE target). */
    fun itemUrl(relativePath: String): String = "$GRAPH/me/drive/root:/${encodedPath(relativePath)}"

    val DELTA = "$GRAPH/me/drive/root:/${encodeSegment(VAULT_FOLDER)}:/delta"

    fun contentById(id: String): String = "$GRAPH/me/drive/items/$id/content"

    /** Vault path of an item from its parentReference.path and name; null if outside the vault. */
    fun relativePath(parentPath: String, name: String): String? {
        val decoded = java.net.URLDecoder.decode(parentPath.replace("+", "%2B"), "UTF-8")
        val root = "/drive/root:/$VAULT_FOLDER"
        return when {
            decoded == root -> name
            decoded.startsWith("$root/") -> decoded.removePrefix("$root/") + "/" + name
            else -> null
        }
    }
}
