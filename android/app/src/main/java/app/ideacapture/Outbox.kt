package app.ideacapture

import java.io.File

/** A thought waiting to be uploaded: the local file and its path inside the vault. */
data class Pending(val file: File, val relativePath: String)

/**
 * Thoughts saved on the phone until they reach OneDrive. Each is one file whose name is its
 * vault path with "/" written as "~" (vault paths never contain "~"), so nothing is lost if the
 * app is killed between saving and uploading.
 */
class Outbox(val dir: File) {
    init {
        dir.mkdirs()
    }

    fun add(t: ThoughtFile) {
        val target = File(dir, t.relativePath.replace("/", "~"))
        val tmp = File(dir, target.name + ".tmp")
        tmp.writeText(t.content, Charsets.UTF_8)
        if (!tmp.renameTo(target)) {
            target.writeText(t.content, Charsets.UTF_8)
            tmp.delete()
        }
    }

    fun pending(): List<Pending> =
        (dir.listFiles() ?: emptyArray())
            .filter { it.isFile && it.name.endsWith(".md") }
            .map { Pending(it, it.name.replace("~", "/")) }
            .sortedBy { it.relativePath.substringAfterLast('/') }

    fun remove(p: Pending) {
        p.file.delete()
    }
}
