package app.ideacapture

import android.app.Activity
import android.content.Context
import android.os.Bundle
import android.util.Log
import org.json.JSONObject
import java.io.File
import java.time.LocalDate
import java.time.ZonedDateTime

/**
 * Development check, started over USB:
 *   adb shell am start -n app.ideacapture/.SelfTestActivity
 * Copies the bundled made-up sample vault to the cache, prepares and saves a daily check-in on
 * it, and logs "SelfTest OK ..." or "SelfTest FAIL ..." under the IdeaCapture tag. Touches none
 * of the owner's data.
 */
class SelfTestActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = applicationContext
        val fireReminder = intent.getBooleanExtra("fire_reminder", false)
        Thread {
            try {
                if (fireReminder) {
                    Reminders.refresh(app)
                    Log.i(TAG, "SelfTest reminder checked")
                    return@Thread
                }
                Log.i(TAG, run(app))
            } catch (e: Throwable) {
                Log.e(TAG, "SelfTest FAIL ${e.javaClass.simpleName}: ${e.message}")
            }
        }.start()
        finish()
    }

    companion object {
        fun run(ctx: Context): String {
            val vault = File(ctx.cacheDir, "selftest-vault")
            vault.deleteRecursively()
            copyAssets(ctx, "samplevault", vault)
            val day = LocalDate.of(2026, 12, 21)
            val plan = Bridge.prepare(ctx, "daily", day, null, vault)
            if (!plan.optBoolean("ok")) return "SelfTest FAIL prepare: ${plan.optString("error")}"
            val answers = JSONObject().put("result", "yes").put("next_text", "Self-test next step")
            val now = ZonedDateTime.of(2026, 12, 21, 18, 10, 0, 0, java.time.ZoneId.of("Europe/Amsterdam"))
            val saved = Bridge.apply(ctx, plan.getString("plan_id"), answers, now)
            if (!saved.optBoolean("ok")) return "SelfTest FAIL apply: ${saved.optString("error")}"
            val record = File(vault, saved.getString("record_path")).readText()
            if (!record.contains("device: phone")) return "SelfTest FAIL record has no device: phone"
            return "SelfTest OK screens=${plan.getJSONArray("screens")} changed=${saved.getJSONArray("changed").length()}"
        }

        private fun copyAssets(ctx: Context, path: String, dest: File) {
            val children = ctx.assets.list(path) ?: emptyArray()
            if (children.isEmpty()) {
                dest.parentFile?.mkdirs()
                ctx.assets.open(path).use { input -> dest.outputStream().use { input.copyTo(it) } }
                return
            }
            dest.mkdirs()
            for (child in children) copyAssets(ctx, "$path/$child", File(dest, child))
        }
    }
}
