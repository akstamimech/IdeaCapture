package app.ideacapture

import android.app.Activity
import android.app.StatusBarManager
import android.appwidget.AppWidgetManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Intent
import android.content.SharedPreferences
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast

/** Setup: OneDrive, the Claude key, reminders, check in now, the button and other ways to open capture. */
class SettingsActivity : Activity(), SharedPreferences.OnSharedPreferenceChangeListener {
    private lateinit var prefs: Prefs
    private lateinit var drive: OneDrive
    private lateinit var col: LinearLayout
    private lateinit var driveStatus: TextView
    private lateinit var uploadStatus: TextView
    private lateinit var codeView: TextView
    private lateinit var keyStatus: TextView
    private lateinit var learnButton: Button
    private lateinit var useKeyButton: Button
    private lateinit var syncStatus: TextView
    private lateinit var claudeStatus: TextView
    private lateinit var reminderStatus: TextView
    @Volatile private var signingIn = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        drive = OneDrive(this)
        col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(20), dp(20), dp(32))
        }
        setContentView(ScrollView(this).apply { addView(col) })
        title = getString(R.string.settings)
        para(getString(R.string.setup_intro))
        button(getString(R.string.checkin_now)) { startActivity(Intent(this, CheckinActivity::class.java)) }
        buildOneDrive()
        buildClaude()
        buildReminders()
        buildButton()
        buildShortcuts()
    }

    override fun onResume() {
        super.onResume()
        prefs.sp.registerOnSharedPreferenceChangeListener(this)
        refresh()
        // A sign-in started before Android closed the app: keep waiting for it.
        val pending = PendingSignIn.decode(prefs.pendingSignIn)
        if (!signingIn && PendingSignIn.resumable(pending)) waitForSignIn(pending!!, openBrowser = false)
        val app = applicationContext
        Thread { runCatching { Reminders.refresh(app) } }.start()
    }

    override fun onPause() {
        super.onPause()
        prefs.sp.unregisterOnSharedPreferenceChangeListener(this)
        if (prefs.learning) prefs.learning = false
    }

    // -- layout helpers ------------------------------------------------------------
    private fun heading(text: String) = col.addView(TextView(this).apply {
        this.text = text
        textSize = 18f
        setPadding(0, dp(20), 0, dp(6))
    })

    private fun para(text: String = ""): TextView = TextView(this).apply {
        this.text = text
        setPadding(0, dp(4), 0, dp(4))
    }.also { col.addView(it) }

    private fun button(text: String, onClick: () -> Unit): Button = Button(this).apply {
        this.text = text
        setOnClickListener { onClick() }
    }.also { col.addView(it) }

    // -- OneDrive ---------------------------------------------------------------------
    private fun buildOneDrive() {
        heading(getString(R.string.onedrive_heading))
        para(getString(R.string.onedrive_help))
        val clientId = EditText(this).apply {
            hint = getString(R.string.client_id_hint)
            setSingleLine()
            setText(prefs.clientId)
        }
        col.addView(clientId)
        button(getString(R.string.save_client_id)) {
            prefs.clientId = clientId.text.toString()
            Toast.makeText(this, R.string.saved, Toast.LENGTH_SHORT).show()
        }
        driveStatus = para()
        codeView = para().apply {
            textSize = 22f
            visibility = View.GONE
        }
        button(getString(R.string.connect_onedrive)) { prefs.clientId = clientId.text.toString(); signIn() }
        button(getString(R.string.disconnect_onedrive)) { drive.signOut(); refresh() }
        syncStatus = para()
        button(getString(R.string.sync_now)) { syncNow() }
        uploadStatus = para()
        button(getString(R.string.upload_now)) {
            Thread {
                val n = Uploads.runNow(this)
                runOnUiThread {
                    Toast.makeText(this, getString(R.string.uploaded_n, n), Toast.LENGTH_SHORT).show()
                    refresh()
                }
            }.start()
        }
    }

    private fun signIn() {
        if (signingIn) return
        signingIn = true
        prefs.signInMessage = ""
        driveStatus.text = getString(R.string.starting_sign_in)
        Thread {
            try {
                val code = drive.startSignIn()
                prefs.pendingSignIn = PendingSignIn.encode(code)  // survives Android closing the app
                runOnUiThread { waitForSignIn(code, openBrowser = true) }
            } catch (e: Exception) {
                finishSignIn(false, e.message ?: e.javaClass.simpleName)
            }
        }.start()
    }

    /** Waits for the owner to finish signing in in the browser; also resumes after the app was closed. */
    private fun waitForSignIn(code: OneDrive.DeviceCode, openBrowser: Boolean) {
        signingIn = true
        if (openBrowser) showCode(code) else {
            codeView.text = code.userCode
            codeView.visibility = View.VISIBLE
            driveStatus.text = getString(R.string.finish_signing_in)
        }
        Thread {
            try {
                var done = false
                while (!done && System.currentTimeMillis() < code.expiresAt) {
                    done = drive.pollSignIn(code)
                    if (!done) Thread.sleep(code.intervalSec * 1000L)
                }
                finishSignIn(done, if (done) null else getString(R.string.code_expired))
            } catch (e: Exception) {
                finishSignIn(false, e.message ?: e.javaClass.simpleName)
            }
        }.start()
    }

    private fun finishSignIn(connected: Boolean, problem: String?) {
        prefs.pendingSignIn = ""
        prefs.signInMessage = problem.orEmpty()
        if (problem != null) android.util.Log.w(TAG, "OneDrive sign-in didn't finish: $problem")
        if (connected) android.util.Log.i(TAG, "Connected to OneDrive")
        signingIn = false
        runOnUiThread {
            if (isDestroyed) return@runOnUiThread
            codeView.visibility = View.GONE
            if (connected) {
                Uploads.schedule(this)
                Toast.makeText(this, R.string.connected, Toast.LENGTH_SHORT).show()
                syncNow()
            }
            refresh()
        }
    }

    private fun showCode(code: OneDrive.DeviceCode) {
        getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("code", code.userCode))
        codeView.text = code.userCode
        codeView.visibility = View.VISIBLE
        driveStatus.text = getString(R.string.enter_code)
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(code.verificationUri)))
    }

    private fun syncNow() {
        syncStatus.text = getString(R.string.syncing)
        val app = applicationContext
        Thread {
            val message = try {
                val n = Sync.down(app)
                prefs.lastSyncError = ""
                Reminders.refresh(app)
                getString(R.string.synced_n, n)
            } catch (e: Exception) {
                prefs.lastSyncError = e.message ?: e.javaClass.simpleName
                null
            }
            runOnUiThread {
                message?.let { Toast.makeText(this, it, Toast.LENGTH_SHORT).show() }
                refresh()
            }
        }.start()
    }

    // -- Claude -------------------------------------------------------------------------------
    private fun buildClaude() {
        heading(getString(R.string.claude_heading))
        para(getString(R.string.claude_help))
        val field = EditText(this).apply {
            hint = getString(R.string.claude_key_hint)
            setSingleLine()
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        col.addView(field)
        claudeStatus = para()
        button(getString(R.string.save_claude_key)) {
            val key = field.text.toString().trim()
            if (key.isNotEmpty()) {
                ClaudeKey.set(this, key)
                field.setText("")
                refresh()
            }
        }
        button(getString(R.string.remove_claude_key)) { ClaudeKey.clear(this); refresh() }
    }

    // -- Reminders ------------------------------------------------------------------------------
    private fun buildReminders() {
        heading(getString(R.string.reminders_heading))
        reminderStatus = para()
        para(getString(R.string.reminders_help))
        if (Build.VERSION.SDK_INT >= 33) {
            button(getString(R.string.allow_notifications)) {
                requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 7)
            }
        }
        button(getString(R.string.allow_background)) {
            val pm = getSystemService(PowerManager::class.java)
            if (pm.isIgnoringBatteryOptimizations(packageName)) {
                Toast.makeText(this, R.string.background_already, Toast.LENGTH_SHORT).show()
            } else {
                @Suppress("BatteryLife")
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
            }
        }
    }

    // -- The button -----------------------------------------------------------------------
    private fun serviceEnabled(): Boolean {
        val enabled = Settings.Secure.getString(contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES).orEmpty()
        return enabled.split(':').any {
            ComponentName.unflattenFromString(it) == ComponentName(this, KeyService::class.java)
        }
    }

    private fun buildButton() {
        heading(getString(R.string.button_heading))
        para(getString(R.string.button_help))
        button(getString(R.string.open_accessibility)) {
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }
        keyStatus = para()
        learnButton = button(getString(R.string.test_button)) {
            prefs.lastKeyCode = -1
            prefs.lastKeyName = ""
            prefs.learning = !prefs.learning
            refresh()
        }
        useKeyButton = button(getString(R.string.use_this_button)) {
            prefs.boundKey = prefs.lastKeyCode
            prefs.learning = false
            refresh()
        }
        button(getString(R.string.forget_button)) {
            prefs.boundKey = -1
            refresh()
        }
        col.addView(Switch(this).apply {
            text = getString(R.string.volume_long_press)
            isChecked = prefs.volumeLongPress
            setOnCheckedChangeListener { _, on -> prefs.volumeLongPress = on }
            setPadding(0, dp(8), 0, dp(8))
        })
    }

    // -- Tile and widget ------------------------------------------------------------------
    private fun buildShortcuts() {
        heading(getString(R.string.shortcuts_heading))
        para(getString(R.string.shortcuts_help))
        if (Build.VERSION.SDK_INT >= 33) {
            button(getString(R.string.add_tile)) {
                getSystemService(StatusBarManager::class.java).requestAddTileService(
                    ComponentName(this, CaptureTile::class.java),
                    getString(R.string.tile_label),
                    Icon.createWithResource(this, R.drawable.ic_bulb),
                    mainExecutor,
                ) { }
            }
        }
        button(getString(R.string.add_widget)) {
            val manager = getSystemService(AppWidgetManager::class.java)
            if (manager.isRequestPinAppWidgetSupported) {
                manager.requestPinAppWidget(ComponentName(this, CaptureWidget::class.java), null, null)
            } else {
                Toast.makeText(this, R.string.widget_manual, Toast.LENGTH_LONG).show()
            }
        }
    }

    // -- state -------------------------------------------------------------------------------
    override fun onSharedPreferenceChanged(sp: SharedPreferences?, key: String?) {
        if (key == "last_key_code" || key == "learning" || key == "bound_key") runOnUiThread { refresh() }
    }

    private fun refresh() {
        if (!signingIn) {
            driveStatus.text = when {
                TokenStore(this).connected -> getString(R.string.status_connected)
                prefs.signInMessage.isNotEmpty() -> getString(R.string.sign_in_problem, prefs.signInMessage)
                else -> getString(R.string.status_not_connected)
            }
        }
        syncStatus.text = when {
            prefs.clientId.isEmpty() -> getString(R.string.sync_need_client_id)
            !TokenStore(this).connected -> getString(R.string.sync_not_connected)
            prefs.lastSyncError.isNotEmpty() -> getString(R.string.sync_problem, prefs.lastSyncError)
            prefs.lastSync == 0L -> getString(R.string.sync_never)
            else -> getString(R.string.sync_last, android.text.format.DateUtils.getRelativeTimeSpanString(prefs.lastSync))
        }
        claudeStatus.text = getString(if (ClaudeKey.get(this).isNullOrBlank()) R.string.claude_no_key else R.string.claude_key_saved)
        reminderStatus.text = ReminderTimes.summary(Reminders.schedule(this))
        val waiting = Uploads.outbox(this).pending().size
        uploadStatus.text = if (prefs.lastUploadError.isNotEmpty() && waiting > 0) {
            getString(R.string.status_waiting_error, waiting, prefs.lastUploadError)
        } else {
            getString(R.string.status_waiting, waiting)
        }

        val bound = prefs.boundKey
        keyStatus.text = when {
            !serviceEnabled() -> getString(R.string.key_service_off)
            prefs.learning && prefs.lastKeyCode >= 0 -> getString(R.string.key_seen, prefs.lastKeyName)
            prefs.learning -> getString(R.string.key_waiting)
            bound >= 0 -> getString(R.string.key_bound, android.view.KeyEvent.keyCodeToString(bound))
            else -> getString(R.string.key_none)
        }
        learnButton.text = getString(if (prefs.learning) R.string.stop_test else R.string.test_button)
        learnButton.isEnabled = serviceEnabled()
        useKeyButton.visibility = if (prefs.learning && prefs.lastKeyCode >= 0) View.VISIBLE else View.GONE
    }
}
