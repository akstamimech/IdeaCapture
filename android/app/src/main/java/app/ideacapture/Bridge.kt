package app.ideacapture

import android.content.Context
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File
import java.time.LocalDate
import java.time.ZonedDateTime

const val TAG = "IdeaCapture"

/**
 * Calls the check-in's Python (`phone_bridge.py`, copied from the repo root at build time).
 * Every call blocks: run it on a background thread. Every call returns JSON with "ok"; a Python
 * failure comes back as {"ok": false, "error": ...} rather than an exception.
 */
object Bridge {
    fun vaultDir(ctx: Context): File = File(ctx.filesDir, "vault")

    @Synchronized
    private fun module(ctx: Context) =
        run {
            if (!Python.isStarted()) {
                Python.start(AndroidPlatform(ctx.applicationContext))
                Python.getInstance().getModule("phone_bridge").callAttr("setup_logging")
            }
            Python.getInstance().getModule("phone_bridge")
        }

    private fun call(ctx: Context, fn: String, vararg args: Any?): JSONObject =
        try {
            JSONObject(module(ctx).callAttr(fn, *args).toString())
        } catch (e: Throwable) {
            Log.e(TAG, "Python call $fn failed: ${e.javaClass.simpleName}")
            JSONObject().put("ok", false).put("error", e.javaClass.simpleName)
        }

    fun prepare(ctx: Context, kind: String, today: LocalDate, apiKey: String?, vault: File = vaultDir(ctx)) =
        call(ctx, "prepare", kind, vault.absolutePath, today.toString(), apiKey ?: "")

    fun apply(ctx: Context, planId: String, answers: JSONObject, now: ZonedDateTime) =
        call(ctx, "apply", planId, answers.toString(), now.toOffsetDateTime().toString())

    fun concreteStep(ctx: Context, planId: String, text: String, thoughtId: String?) =
        call(ctx, "concrete_step", planId, text, thoughtId)

    fun isDone(ctx: Context, kind: String, today: LocalDate, vault: File = vaultDir(ctx)) =
        call(ctx, "is_done", kind, vault.absolutePath, today.toString())

    fun settings(ctx: Context, vault: File = vaultDir(ctx)) = call(ctx, "settings", vault.absolutePath)
}
