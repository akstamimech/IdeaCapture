package app.ideacapture

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.util.Log
import java.io.File
import java.io.IOException

object Uploads {
    private const val JOB_ID = 1
    const val LAPTOP_WON = "Your laptop check-in was already saved for today."

    fun outbox(context: Context) = Outbox(File(context.filesDir, "outbox"))

    /** Ask Android to upload whenever there is a network connection, surviving reboots. */
    fun schedule(context: Context) {
        val job = JobInfo.Builder(JOB_ID, ComponentName(context, UploadJob::class.java))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setPersisted(true)
            .build()
        context.getSystemService(JobScheduler::class.java).schedule(job)
    }

    /** What happened to a check-in's files when they were sent. */
    enum class GroupResult { SENT, LAPTOP_WON, WAITING }

    /**
     * Uploads everything waiting: captures first, then each check-in with its record first.
     * Returns how many files were sent; stops at the first network or sign-in error (the rest
     * waits for the next run). Runs on a background thread.
     */
    /** One upload at a time across the app (the job, Settings and a check-in being saved). */
    val lock = Any()

    fun runNow(context: Context): Int = synchronized(lock) { runLocked(context) }

    private fun runLocked(context: Context): Int {
        val prefs = Prefs(context)
        val box = outbox(context)
        val drive = OneDrive(context)
        val mirror = VaultMirror.forContext(context)
        var done = 0
        val all = box.pending()
        try {
            for (p in all.filter { it.group == null }) {
                val bytes = p.file.readBytes()
                val (etag, id) = drive.upload(p.relativePath, bytes)
                // Remember what reached OneDrive, so later check-in edits on it merge correctly.
                if (etag.isNotEmpty() && File(mirror.dir, p.relativePath).exists()) mirror.setBase(p.relativePath, bytes, etag, id)
                box.remove(p)
                done++
            }
            for ((group, items) in all.filter { it.group != null }.groupBy { it.group!! }) {
                val (result, sent) = sendGroup(drive, mirror, box, group, items)
                done += sent
                if (result == GroupResult.LAPTOP_WON) {
                    prefs.lastNotice = LAPTOP_WON
                    Notices.laptopWon(context)
                }
            }
        } catch (e: Exception) {
            prefs.lastUploadError = e.message ?: e.javaClass.simpleName
            Log.w(TAG, "Upload stopped: ${e.javaClass.simpleName}")
            return done
        }
        prefs.lastUploadError = ""
        return done
    }

    /** Sends one check-in's files. A record that already exists on OneDrive drops the group. */
    fun sendGroup(drive: OneDrive, mirror: VaultMirror, box: Outbox, group: String, items: List<Pending>): Pair<GroupResult, Int> {
        var sent = 0
        for (p in items.sortedBy { it.order }) {
            val bytes = p.file.readBytes()
            when (p.kind) {
                Pending.Kind.NEW -> try {
                    val (etag, id) = drive.uploadNew(p.relativePath, bytes)
                    mirror.setBase(p.relativePath, bytes, etag, id)
                } catch (e: OneDrive.AlreadyExists) {
                    if (p.order == 0) {
                        val remote = drive.fetch(p.relativePath)
                        if (remote != null && remote.first.contentEquals(bytes)) {
                            mirror.setBase(p.relativePath, bytes, remote.second, remote.third)  // ours, sent before
                        } else {
                            // The laptop answered first. Bring the copy up to OneDrive's versions; drop the group.
                            for (path in items.map { it.relativePath }) {
                                val r = drive.fetch(path)
                                if (r == null) mirror.removeRemote(path) else mirror.applyRemote(path, r.first, r.second, r.third)
                            }
                            box.removeGroup(group)
                            Log.i(TAG, "A check-in record already existed on OneDrive; the phone's answers were not applied")
                            return GroupResult.LAPTOP_WON to sent
                        }
                    } else {
                        mergeOnto(drive, mirror, p.relativePath, bytes)
                    }
                }
                Pending.Kind.CHANGED -> {
                    val etag = p.baseEtag ?: mirror.etag(p.relativePath)
                    if (etag == null) {
                        mergeOnto(drive, mirror, p.relativePath, bytes)
                    } else {
                        try {
                            val (newEtag, id) = drive.uploadIfMatch(p.relativePath, bytes, etag)
                            mirror.setBase(p.relativePath, bytes, newEtag, id)
                        } catch (e: OneDrive.Changed) {
                            mergeOnto(drive, mirror, p.relativePath, bytes)
                        }
                    }
                }
                Pending.Kind.DELETED -> try {
                    drive.delete(p.relativePath, p.baseEtag)
                    mirror.markDeleted(p.relativePath)
                } catch (e: OneDrive.Changed) {
                    Log.w(TAG, "Kept a file on OneDrive that changed there since the phone moved it")
                }
            }
            box.remove(p)
            sent++
        }
        return GroupResult.SENT to sent
    }

    /** OneDrive has a newer version: apply the phone's header edits onto it where they still fit. */
    private fun mergeOnto(drive: OneDrive, mirror: VaultMirror, path: String, mine: ByteArray) {
        repeat(3) {
            val remote = drive.fetch(path)
            if (remote == null) {
                val (etag, id) = drive.uploadNew(path, mine)
                mirror.setBase(path, mine, etag, id)
                return
            }
            val (theirs, theirEtag, id) = remote
            val base = mirror.baseText(path)
            val mineText = String(mine, Charsets.UTF_8)
            val theirsText = String(theirs, Charsets.UTF_8)
            val merged = base?.let { runCatching { FrontMatter.mergeEdits(it, mineText, theirsText) }.getOrNull() }
            if (merged == null) {
                Log.w(TAG, "Kept OneDrive's newer version of a file; the phone's edit to it was dropped")
                mirror.applyRemote(path, theirs, theirEtag, id)
                return
            }
            val dropped = FrontMatter.droppedFields(base, mineText, theirsText)
            if (dropped.isNotEmpty()) Log.w(TAG, "Newer values kept for ${dropped.size} field(s): $dropped")
            val out = merged.toByteArray(Charsets.UTF_8)
            try {
                val (etag, newId) = drive.uploadIfMatch(path, out, theirEtag)
                mirror.applyRemote(path, out, etag, newId.ifEmpty { id })
                return
            } catch (e: OneDrive.Changed) {
                // changed again meanwhile: try once more
            }
        }
        throw IOException("a file kept changing on OneDrive")
    }
}

class UploadJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            Uploads.runNow(applicationContext)
            val left = Uploads.outbox(applicationContext).pending().isNotEmpty()
            val signedIn = TokenStore(applicationContext).connected
            jobFinished(params, left && signedIn)
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true
}
