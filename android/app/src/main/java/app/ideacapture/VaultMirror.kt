package app.ideacapture

import android.content.Context
import android.util.Log
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.Properties

/**
 * The phone's copy of the Idea Vault. `dir` is the working copy the check-in reads and writes;
 * `base` keeps the last version synced with OneDrive of each file, plus its eTag and item id, so
 * a check-in can be put back (restore) and its edits merged onto newer versions (FrontMatter).
 * Audio is never copied.
 */
class VaultMirror(val dir: File, val base: File) {
    private val etagFile = File(base, ".etags.properties")
    private val idFile = File(base, ".ids.properties")
    private val deltaFile = File(base, ".delta")
    private val etags = load(etagFile)
    private val ids = load(idFile)  // item id -> vault path

    init {
        dir.mkdirs()
        base.mkdirs()
    }

    companion object {
        fun excluded(path: String): Boolean = path.startsWith("audio/") || path.startsWith("personal/audio/")

        fun forContext(ctx: Context) = VaultMirror(File(ctx.filesDir, "vault"), File(ctx.filesDir, "vault-base"))

        private fun load(f: File) = Properties().apply { if (f.exists()) f.inputStream().use { load(it) } }

        private fun sha256(f: File): String =
            MessageDigest.getInstance("SHA-256").digest(f.readBytes()).joinToString("") { "%02x".format(it) }
    }

    private fun save(props: Properties, f: File) {
        val tmp = File(f.parentFile, f.name + ".tmp")
        tmp.outputStream().use { props.store(it, null) }
        if (!tmp.renameTo(f)) {
            f.delete()
            if (!tmp.renameTo(f)) throw IOException("could not save ${f.name}")
        }
    }

    private fun check(path: String) {
        require(!excluded(path)) { "audio is not mirrored" }
        require(!path.startsWith("/") && !path.split('/').contains("..")) { "bad vault path" }
    }

    private fun writeAtomic(target: File, bytes: ByteArray) {
        target.parentFile?.mkdirs()
        val tmp = File(target.parentFile, target.name + ".tmp")
        tmp.writeBytes(bytes)
        if (!tmp.renameTo(target)) {
            target.delete()
            if (!tmp.renameTo(target)) throw IOException("could not write ${target.name}")
        }
    }

    fun etag(path: String): String? = etags.getProperty(path)

    fun pathForId(id: String): String? = ids.getProperty(id)

    fun baseText(path: String): String? = File(base, path).takeIf { it.isFile }?.readText()

    /** A file as OneDrive has it: into the copy and the base. */
    fun applyRemote(path: String, bytes: ByteArray, etag: String, id: String?) {
        check(path)
        writeAtomic(File(dir, path), bytes)
        writeAtomic(File(base, path), bytes)
        etags.setProperty(path, etag)
        save(etags, etagFile)
        if (id != null) {
            ids.setProperty(id, path)
            save(ids, idFile)
        }
    }

    /** A file removed (or moved away) on OneDrive. */
    fun removeRemote(path: String) {
        File(dir, path).delete()
        File(base, path).delete()
        etags.remove(path)
        save(etags, etagFile)
        ids.entries.removeIf { it.value == path }
        save(ids, idFile)
    }

    /** The copy's version of a file reached OneDrive: it is the new base. */
    fun markUploaded(path: String, etag: String, id: String?) {
        check(path)
        writeAtomic(File(base, path), File(dir, path).readBytes())
        etags.setProperty(path, etag)
        save(etags, etagFile)
        if (id != null) {
            ids.setProperty(id, path)
            save(ids, idFile)
        }
    }

    /** These bytes reached OneDrive as this version: the new base (the copy is left alone). */
    fun setBase(path: String, bytes: ByteArray, etag: String, id: String?) {
        check(path)
        writeAtomic(File(base, path), bytes)
        etags.setProperty(path, etag)
        save(etags, etagFile)
        if (id != null && id.isNotEmpty()) {
            ids.setProperty(id, path)
            save(ids, idFile)
        }
    }

    /** A file the phone deleted is gone from OneDrive too. */
    fun markDeleted(path: String) = removeRemote(path)

    /** Every file in the copy (vault path -> SHA-256), audio and half-written files left out. */
    fun snapshot(): Map<String, String> =
        dir.walkTopDown()
            .filter { it.isFile && !it.name.endsWith(".tmp") }
            .associate { it.relativeTo(dir).invariantSeparatorsPath to sha256(it) }
            .filterKeys { !excluded(it) }

    /** What changed since a snapshot: (changed or new, deleted), each sorted. */
    fun diff(before: Map<String, String>): Pair<List<String>, List<String>> {
        val after = snapshot()
        val changed = after.filter { (p, h) -> before[p] != h }.keys.sorted()
        val deleted = before.keys.filter { it !in after }.sorted()
        return changed to deleted
    }

    /** Put files back as last synced; files OneDrive never had are removed. */
    fun restore(paths: List<String>) {
        for (p in paths) {
            val b = File(base, p)
            if (b.isFile) writeAtomic(File(dir, p), b.readBytes()) else File(dir, p).delete()
        }
    }

    var deltaLink: String?
        get() = deltaFile.takeIf { it.isFile }?.readText()?.trim()?.ifEmpty { null }
        set(value) {
            if (value == null) deltaFile.delete() else writeAtomic(deltaFile, value.toByteArray())
        }
}

/** Brings the phone's copy up to date with OneDrive. Run on a background thread. */
object Sync {
    /** Returns how many files changed in the copy. Throws on network or sign-in problems. */
    fun down(ctx: Context): Int {
        val mirror = VaultMirror.forContext(ctx)
        val drive = OneDrive(ctx)
        val waiting = Uploads.outbox(ctx).pending().map { it.relativePath }.toSet()
        var link = mirror.deltaLink
        var count = 0
        var scheduleChanged = false
        var skipped = false  // a change on OneDrive waits behind the phone's own edit
        while (true) {
            val page = try {
                drive.delta(link)
            } catch (e: OneDrive.DeltaExpired) {
                if (link == null) throw e
                link = null  // the saved position is too old: read everything again
                continue
            }
            for (item in page.items) {
                if (item.folder) continue
                val old = mirror.pathForId(item.id)
                val path = item.path ?: old
                if (path == null || VaultMirror.excluded(path)) continue
                if (item.deleted) {
                    if (path !in waiting) {
                        mirror.removeRemote(path)
                        count++
                    } else skipped = true
                    continue
                }
                if (old != null && old != path && old !in waiting) mirror.removeRemote(old)
                if (path in waiting) {  // the phone's own edit is on its way up
                    skipped = true
                    continue
                }
                if (mirror.etag(path) != item.eTag || !File(mirror.dir, path).exists()) {
                    mirror.applyRemote(path, drive.downloadById(item.id), item.eTag, item.id)
                    count++
                    if (path == ".app/schedule.json") scheduleChanged = true
                }
            }
            if (page.nextLink != null) {
                link = page.nextLink
                continue
            }
            // Keep the old position if anything was skipped, so those changes are read again later.
            if (!skipped) mirror.deltaLink = page.deltaLink
            break
        }
        Prefs(ctx).lastSync = System.currentTimeMillis()
        if (scheduleChanged) runCatching { Reminders.refresh(ctx) }  // the laptop's check-in times changed
        Log.i(TAG, "Synced $count files")
        return count
    }
}
