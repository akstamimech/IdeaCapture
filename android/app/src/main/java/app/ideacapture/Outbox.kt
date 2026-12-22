package app.ideacapture

import java.io.File
import java.util.Properties

/**
 * A file waiting to reach OneDrive: the local copy and its path inside the vault.
 * NEW files must not exist yet on OneDrive (a capture that clashes is renamed instead);
 * CHANGED files carry the eTag they were edited from; DELETED files are removed.
 * Entries of one check-in share a group; its record comes first and decides the rest.
 */
data class Pending(
    val file: File,
    val relativePath: String,
    val kind: Kind = Kind.NEW,
    val baseEtag: String? = null,
    val group: String? = null,
    val order: Int = 0,
) {
    enum class Kind { NEW, CHANGED, DELETED }
}

/** One file of a check-in for addGroup: its vault path, kind, base eTag and the copy to send. */
data class GroupItem(val relativePath: String, val kind: Pending.Kind, val baseEtag: String?, val source: File?)

/**
 * Files saved on the phone until they reach OneDrive. Each is one file whose name is its vault
 * path with "/" written as "~" (vault paths never contain "~"), so nothing is lost if the app
 * is killed between saving and uploading. Check-in entries add a ".meta" file beside it.
 */
class Outbox(val dir: File) {
    init {
        dir.mkdirs()
    }

    private fun write(target: File, bytes: ByteArray) {
        val tmp = File(dir, target.name + ".tmp")
        tmp.writeBytes(bytes)
        if (!tmp.renameTo(target)) {
            target.writeBytes(bytes)
            tmp.delete()
        }
    }

    /** A new capture. */
    fun add(t: ThoughtFile) {
        write(File(dir, t.relativePath.replace("/", "~")), t.content.toByteArray(Charsets.UTF_8))
    }

    /**
     * One check-in's files, in order: the record first. All data is written first, then each
     * .meta (what makes an entry visible), the record's last, so a crash never leaves a group
     * without its record. A queued capture of the same note is replaced by the group's version.
     */
    fun addGroup(group: String, items: List<GroupItem>) {
        for (item in items) File(dir, item.relativePath.replace("/", "~")).delete()
        val metas = mutableListOf<Pair<File, ByteArray>>()
        items.forEachIndexed { i, item ->
            val name = "$group~$i~" + item.relativePath.replace("/", "~")
            val meta = Properties().apply {
                setProperty("path", item.relativePath)
                setProperty("kind", item.kind.name)
                setProperty("group", group)
                setProperty("order", i.toString())
                item.baseEtag?.let { setProperty("etag", it) }
            }
            write(File(dir, "$name.data"), item.source?.readBytes() ?: ByteArray(0))
            val out = java.io.ByteArrayOutputStream()
            meta.store(out, null)
            metas.add(File(dir, "$name.meta") to out.toByteArray())
        }
        for ((file, bytes) in metas.drop(1) + metas.take(1)) write(file, bytes)
    }

    fun pending(): List<Pending> {
        val files = dir.listFiles() ?: emptyArray()
        val captures = files.filter { it.isFile && it.name.endsWith(".md") }
            .map { Pending(it, it.name.replace("~", "/")) }
            .sortedBy { it.relativePath.substringAfterLast('/') }
        val grouped = files.filter { it.isFile && it.name.endsWith(".meta") }.mapNotNull { metaFile ->
            val data = File(dir, metaFile.name.removeSuffix(".meta") + ".data")
            if (!data.exists()) return@mapNotNull null
            val meta = Properties().apply { metaFile.inputStream().use { load(it) } }
            Pending(
                data,
                meta.getProperty("path") ?: return@mapNotNull null,
                runCatching { Pending.Kind.valueOf(meta.getProperty("kind")) }.getOrDefault(Pending.Kind.CHANGED),
                meta.getProperty("etag"),
                meta.getProperty("group"),
                meta.getProperty("order")?.toIntOrNull() ?: 0,
            )
        }.sortedWith(compareBy({ it.group }, { it.order }))
        return captures + grouped
    }

    fun remove(p: Pending) {
        p.file.delete()
        if (p.group != null) File(dir, p.file.name.removeSuffix(".data") + ".meta").delete()
    }

    fun removeGroup(group: String) {
        pending().filter { it.group == group }.forEach { remove(it) }
    }
}
