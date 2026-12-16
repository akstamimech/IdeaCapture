package app.ideacapture

import java.net.URLEncoder

/** Microsoft Graph addresses for the vault in the signed-in person's OneDrive. */
object GraphPaths {
    const val VAULT_FOLDER = "Idea Vault"
    private const val GRAPH = "https://graph.microsoft.com/v1.0"

    private fun encodeSegment(s: String): String =
        URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    /** PUT target that creates the file (and any missing folders); a name clash gets renamed. */
    fun uploadUrl(relativePath: String): String {
        val path = ("$VAULT_FOLDER/$relativePath").split('/').joinToString("/") { encodeSegment(it) }
        return "$GRAPH/me/drive/root:/$path:/content?@microsoft.graph.conflictBehavior=rename"
    }
}
