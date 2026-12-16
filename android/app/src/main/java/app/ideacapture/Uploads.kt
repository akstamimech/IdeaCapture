package app.ideacapture

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import java.io.File

object Uploads {
    private const val JOB_ID = 1

    fun outbox(context: Context) = Outbox(File(context.filesDir, "outbox"))

    /** Ask Android to upload whenever there is a network connection, surviving reboots. */
    fun schedule(context: Context) {
        val job = JobInfo.Builder(JOB_ID, ComponentName(context, UploadJob::class.java))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setPersisted(true)
            .build()
        context.getSystemService(JobScheduler::class.java).schedule(job)
    }

    /**
     * Uploads everything waiting. Returns how many were uploaded; records the first error.
     * Runs on a background thread.
     */
    fun runNow(context: Context): Int {
        val prefs = Prefs(context)
        val box = outbox(context)
        val drive = OneDrive(context)
        var done = 0
        for (p in box.pending()) {
            try {
                drive.upload(p.relativePath, p.file.readBytes())
                box.remove(p)
                done++
            } catch (e: Exception) {
                prefs.lastUploadError = e.message ?: e.javaClass.simpleName
                return done
            }
        }
        prefs.lastUploadError = ""
        return done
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
