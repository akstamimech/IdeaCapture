package app.ideacapture

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.speech.RecognizerIntent
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import java.time.ZonedDateTime

fun Context.dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

/** The capture sheet: type or speak an idea, Save. Opened by the button, tile, widget or app icon. */
class CaptureActivity : Activity() {
    private lateinit var prefs: Prefs
    private lateinit var input: EditText
    private lateinit var personal: Switch
    private lateinit var langButton: Button
    private lateinit var status: TextView
    private var transcript: String? = null
    private var voiceLanguage: String? = null
    private var saved = false

    companion object {
        private const val SPEECH = 1
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE)
        setContentView(buildUi())
        input.setText(prefs.draft)
        input.setSelection(input.text.length)
        input.requestFocus()
    }

    private fun buildUi(): View {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(16), dp(20), dp(12))
            minimumWidth = dp(320)
        }
        val top = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        top.addView(TextView(this).apply {
            text = getString(R.string.capture_title)
            textSize = 18f
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        top.addView(Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            text = getString(R.string.settings)
            setOnClickListener { startActivity(Intent(this@CaptureActivity, SettingsActivity::class.java)) }
        })
        root.addView(top)

        input = EditText(this).apply {
            hint = getString(R.string.capture_hint)
            minLines = 3
            maxLines = 10
            gravity = Gravity.TOP or Gravity.START
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or
                InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
        }
        root.addView(input, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))

        val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        row.addView(Button(this).apply {
            text = getString(R.string.speak)
            setOnClickListener { speak() }
        })
        langButton = Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            setOnClickListener { cycleLanguage() }
        }
        updateLanguageLabel()
        row.addView(langButton)
        personal = Switch(this).apply { text = getString(R.string.personal) }
        row.addView(personal, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginStart = dp(8)
        })
        row.addView(Button(this).apply {
            text = getString(R.string.save)
            setOnClickListener { save() }
        })
        root.addView(row)

        status = TextView(this).apply {
            textSize = 12f
            alpha = 0.7f
        }
        root.addView(status)
        return root
    }

    override fun onResume() {
        super.onResume()
        val waiting = Uploads.outbox(this).pending().size
        status.text = when {
            !TokenStore(this).connected -> getString(R.string.status_not_connected)
            waiting > 0 && prefs.lastUploadError.isNotEmpty() ->
                getString(R.string.status_waiting_error, waiting, prefs.lastUploadError)
            waiting > 0 -> getString(R.string.status_waiting, waiting)
            else -> ""
        }
    }

    override fun onPause() {
        super.onPause()
        if (!saved) prefs.draft = input.text.toString()
    }

    private fun updateLanguageLabel() {
        langButton.text = Prefs.LANGUAGE_LABELS[prefs.language] ?: prefs.language
    }

    private fun cycleLanguage() {
        val i = Prefs.LANGUAGES.indexOf(prefs.language)
        prefs.language = Prefs.LANGUAGES[(i + 1) % Prefs.LANGUAGES.size]
        updateLanguageLabel()
    }

    private fun speak() {
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, prefs.language)
            .putExtra(RecognizerIntent.EXTRA_PROMPT, getString(R.string.capture_title))
        try {
            startActivityForResult(intent, SPEECH)
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, R.string.no_speech, Toast.LENGTH_LONG).show()
        }
    }

    @Deprecated("Platform Activity callback")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != SPEECH || resultCode != RESULT_OK) return
        val heard = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty().trim()
        if (heard.isEmpty()) return
        val current = input.text.toString().trim()
        val combined = if (current.isEmpty()) heard else "$current $heard"
        input.setText(combined)
        input.setSelection(combined.length)
        transcript = if (transcript == null) combined else "$transcript $heard"
        voiceLanguage = prefs.language
    }

    private fun save() {
        val text = input.text.toString().trim()
        if (text.isEmpty()) {
            Toast.makeText(this, R.string.nothing_to_save, Toast.LENGTH_SHORT).show()
            return
        }
        val device = Settings.Global.getString(contentResolver, Settings.Global.DEVICE_NAME) ?: Build.MODEL
        val capture = Capture(
            text = text,
            source = if (transcript != null) "voice" else "text",
            private = personal.isChecked,
            transcript = transcript,
            language = voiceLanguage,
        )
        val file = VaultFormat.build(capture, ZonedDateTime.now(), device, "Android ${Build.VERSION.RELEASE}", BuildConfig.VERSION_NAME)
        Uploads.outbox(this).add(file)
        // Also into the phone's vault copy, so a check-in sees it before it has synced.
        runCatching {
            val target = java.io.File(VaultMirror.forContext(this).dir, file.relativePath)
            target.parentFile?.mkdirs()
            target.writeText(file.content, Charsets.UTF_8)
        }
        Uploads.schedule(this)
        saved = true
        prefs.draft = ""
        Toast.makeText(this, if (capture.private) R.string.saved_personal else R.string.saved, Toast.LENGTH_SHORT).show()
        finish()
    }
}
