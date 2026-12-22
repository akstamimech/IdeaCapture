package app.ideacapture

import android.app.Activity
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.TextWatcher
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.ZonedDateTime
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** The laptop theme's colours (theme.py), so both devices look alike. */
data class Palette(
    val bg: Int, val surface: Int, val border: Int, val ink: Int, val quiet: Int,
    val accent: Int, val accentInk: Int, val chip: Int, val chipInk: Int, val warn: Int,
) {
    companion object {
        val LIGHT = Palette(c("#f3f3f3"), c("#ffffff"), c("#e0e0e0"), c("#1a1a1a"), c("#5f5f5f"),
            c("#005fb8"), c("#ffffff"), c("#ececec"), c("#1a1a1a"), c("#b3261e"))
        val DARK = Palette(c("#202020"), c("#2b2b2b"), c("#3d3d3d"), c("#f3f3f3"), c("#b4b4b4"),
            c("#60cdff"), c("#00293f"), c("#3a3a3a"), c("#f3f3f3"), c("#ff9a8a"))

        private fun c(hex: String) = Color.parseColor(hex)
    }
}

/**
 * The daily check-in or Sunday review on the phone: the laptop's screens, wording and rules,
 * driven by phone_bridge.py on the phone's vault copy. Answers stay in memory until Finish.
 */
class CheckinActivity : Activity() {
    private val io = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private lateinit var p: Palette
    private lateinit var root: LinearLayout
    private lateinit var title: TextView
    private lateinit var dots: TextView
    private lateinit var scroll: ScrollView
    private lateinit var body: LinearLayout
    private lateinit var bottom: LinearLayout
    private lateinit var message: TextView
    private lateinit var backButton: Button
    private lateinit var nextButton: Button
    private var stepField: EditText? = null

    private var plan: JSONObject = JSONObject()
    private var labels: JSONObject = JSONObject()
    private var planId = ""
    private var weekly = false
    private var screens: List<String> = emptyList()
    private var index = 0
    private var cardIndex = 0
    private var hasKey = false
    private lateinit var answers: CheckinAnswers
    private val guard = TapGuard(400)
    private var saving = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val night = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        p = if (night) Palette.DARK else Palette.LIGHT
        setContentView(buildFrame())
        prepare()
    }

    override fun onDestroy() {
        io.shutdownNow()
        super.onDestroy()
    }

    // -- frame ----------------------------------------------------------------------------------

    private fun buildFrame(): View {
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.bg)
            setPadding(dp(18), dp(18), dp(18), dp(12))
        }
        val top = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        title = text("", 20f, p.ink, bold = true)
        top.addView(title, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        dots = text("", 14f, p.quiet)
        top.addView(dots)
        root.addView(top)
        scroll = ScrollView(this).apply { isFillViewport = false }
        body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(0, dp(12), 0, dp(8)) }
        scroll.addView(body)
        root.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        bottom = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(bottom)
        message = text("", 14f, p.warn)
        root.addView(message)
        val row = LinearLayout(this).apply { gravity = Gravity.END; setPadding(0, dp(8), 0, 0) }
        backButton = button("Back", quiet = true) { go(-1) }
        nextButton = button("Next") { go(1) }
        row.addView(backButton)
        row.addView(nextButton, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { leftMargin = dp(8) })
        root.addView(row)
        return root
    }

    private fun text(s: String, size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        text = s
        textSize = size
        setTextColor(color)
        if (bold) setTypeface(typeface, Typeface.BOLD)
        setLineSpacing(0f, 1.15f)
    }

    private fun rounded(fill: Int, stroke: Int? = null, radius: Int = 14) = GradientDrawable().apply {
        cornerRadius = dp(radius).toFloat()
        setColor(fill)
        if (stroke != null) setStroke(dp(1), stroke)
    }

    private fun button(label: String, quiet: Boolean = false, onClick: () -> Unit) = Button(this).apply {
        text = label
        isAllCaps = false
        textSize = 15f
        setTextColor(if (quiet) p.chipInk else p.accentInk)
        background = rounded(if (quiet) p.chip else p.accent, radius = 20)
        setPadding(dp(20), 0, dp(20), 0)
        minHeight = dp(44)
        setOnClickListener { onClick() }
    }

    private fun card(parent: LinearLayout): LinearLayout {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(p.surface, p.border)
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
        parent.addView(box, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(10) })
        return box
    }

    private fun add(parent: LinearLayout, v: View, top: Int = 0) =
        parent.addView(v, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(top) })

    private fun heading(parent: LinearLayout, s: String) = add(parent, text(s, 17f, p.ink, bold = true))
    private fun para(parent: LinearLayout, s: String) = add(parent, text(s, 16f, p.ink))
    private fun quiet(parent: LinearLayout, s: String, top: Int = 2) = add(parent, text(s, 14f, p.quiet), top)

    private fun t(key: String) = labels.optJSONObject("texts")?.optString(key).orEmpty()

    private fun options(key: String): List<Pair<String, String>> {
        val arr = labels.optJSONArray(key) ?: JSONArray()
        return (0 until arr.length()).map { arr.getJSONArray(it).getString(0) to arr.getJSONArray(it).getString(1) }
    }

    /** Large tappable choices, two per row; the chosen one is filled with the accent colour. */
    private fun chips(parent: LinearLayout, opts: List<Pair<String, String>>, current: () -> String?, pick: (String) -> Unit) {
        val grid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        fun draw() {
            grid.removeAllViews()
            opts.chunked(2).forEach { pair ->
                val row = LinearLayout(this)
                pair.forEach { (value, label) ->
                    val on = current() == value
                    val chip = text(label, 15f, if (on) p.accentInk else p.chipInk).apply {
                        gravity = Gravity.CENTER
                        minHeight = dp(44)
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                        background = rounded(if (on) p.accent else p.chip, if (on) null else p.border, radius = 20)
                        contentDescription = label + if (on) ", chosen" else ""
                        setOnClickListener {
                            pick(value)
                            draw()
                        }
                    }
                    row.addView(chip, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) })
                }
                if (pair.size == 1) row.addView(View(this), LinearLayout.LayoutParams(0, 0, 1f))
                grid.addView(row)
            }
        }
        draw()
        add(parent, grid, top = 6)
    }

    private fun field(parent: LinearLayout, value: String, lines: Int = 1, onChange: (String) -> Unit): EditText {
        val e = EditText(this).apply {
            setText(value)
            textSize = 16f
            setTextColor(p.ink)
            background = rounded(p.chip, p.border, radius = 10)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            if (lines > 1) { minLines = lines; gravity = Gravity.TOP } else isSingleLine = true
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun afterTextChanged(s: Editable?) = onChange(s?.toString().orEmpty())
            })
        }
        add(parent, e, top = 4)
        return e
    }

    // -- preparing ------------------------------------------------------------------------------

    private fun showBusy(label: String) {
        title.text = ""
        dots.text = ""
        body.removeAllViews()
        bottom.removeAllViews()
        message.text = ""
        val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(40), 0, 0) }
        row.addView(ProgressBar(this))
        row.addView(text(label, 17f, p.ink).apply { setPadding(dp(14), 0, 0, 0) })
        body.addView(row)
        backButton.visibility = View.GONE
        nextButton.visibility = View.GONE
    }

    private fun showProblem(text: String) {
        body.removeAllViews()
        bottom.removeAllViews()
        para(body, text)
        backButton.visibility = View.GONE
        nextButton.visibility = View.VISIBLE
        nextButton.text = getString(R.string.try_again)
        nextButton.setOnClickListener { nextButton.setOnClickListener { go(1) }; prepare() }
    }

    private fun prepare() {
        val key = ClaudeKey.get(this)
        hasKey = !key.isNullOrBlank()
        showBusy(getString(if (hasKey) R.string.reading_notes else R.string.preparing))
        val ctx = applicationContext
        io.execute {
            try {
                Sync.down(ctx)
            } catch (e: Exception) {
                Prefs(ctx).lastSyncError = e.message ?: e.javaClass.simpleName
                Log.w(TAG, "Sync before the check-in failed (${e.javaClass.simpleName}); using the last copy")
            }
            val today = LocalDate.now()
            val weeklyDay = Bridge.settings(ctx).optJSONObject("settings")?.optString("weekly_day") ?: "sun"
            val kind = if (dayOf(weeklyDay) == today.dayOfWeek) "weekly" else "daily"
            val future = Executors.newSingleThreadExecutor().submit<JSONObject> { Bridge.prepare(ctx, kind, today, key) }
            val out = try {
                future.get(150, TimeUnit.SECONDS)
            } catch (e: Exception) {
                future.cancel(true)
                JSONObject().put("ok", false).put("error", "Timeout")
            }
            main.post { if (!isDestroyed) onPrepared(out) }
        }
    }

    private fun dayOf(s: String): DayOfWeek? =
        DayOfWeek.values().firstOrNull { it.name.take(3).equals(s.take(3), ignoreCase = true) }

    private fun onPrepared(out: JSONObject) {
        if (!out.optBoolean("ok")) {
            Log.w(TAG, "Couldn't prepare the check-in: ${out.optString("error")}")
            val noVault = out.optString("error") == "FileNotFoundError"
            showProblem(getString(if (noVault) R.string.connect_onedrive_first else R.string.couldnt_prepare))
            return
        }
        plan = out.getJSONObject("plan")
        labels = out.getJSONObject("labels")
        planId = out.getString("plan_id")
        weekly = out.optString("kind") == "weekly"
        val arr = out.getJSONArray("screens")
        screens = (0 until arr.length()).map { arr.getString(it) }
        answers = CheckinAnswers.initial(plan, weekly)
        index = 0
        cardIndex = 0
        nextButton.setOnClickListener { go(1) }
        show()
    }

    // -- navigation -----------------------------------------------------------------------------

    private fun cards(): JSONArray = if (weekly) JSONArray() else plan.optJSONArray("cards") ?: JSONArray()

    private fun go(delta: Int) {
        if (saving) return
        val current = screens.getOrNull(index) ?: return
        if (current == "cards" && cardIndex + delta in 0 until cards().length()) {
            cardIndex += delta
            show()
            return
        }
        if (delta > 0 && index == screens.lastIndex) {
            finishCheckin()
            return
        }
        index = (index + delta).coerceIn(0, screens.lastIndex)
        if (screens[index] == "cards") cardIndex = if (delta > 0) 0 else cards().length() - 1
        show()
    }

    private fun goTo(name: String, why: String) {
        val i = screens.indexOf(name)
        if (i >= 0) {
            index = i
            show()
        }
        message.text = why
    }

    private fun show() {
        val name = screens[index]
        title.text = labels.optJSONObject("titles")?.optString(name).orEmpty()
        dots.text = screens.indices.joinToString(" ") { if (it == index) "●" else "○" }
        body.removeAllViews()
        bottom.removeAllViews()
        message.text = ""
        stepField = null
        when (name) {
            "brief" -> screenBrief()
            "direction" -> para(card(body), plan.optString("direction"))
            "yesterday" -> screenYesterday()
            "stalled" -> screenList(plan.optJSONArray("stalled"), "stalled_options", answers.stalled, started = true)
            "decisions" -> screenDecisions()
            "cards" -> screenCard()
            "unshown" -> { quiet(body, t("unshown_intro"), 0); screenList(plan.optJSONArray("unshown"), "unshown_options", answers.unshown, dated = true) }
            "next" -> screenNext()
            "personal" -> { quiet(body, t("personal_intro"), 0); screenList(plan.optJSONArray("personal"), "personal_options", answers.personal) }
        }
        backButton.visibility = if (index > 0 || (name == "cards" && cardIndex > 0)) View.VISIBLE else View.INVISIBLE
        nextButton.visibility = View.VISIBLE
        nextButton.text = if (index == screens.lastIndex) "Finish" else "Next"
        scroll.scrollTo(0, 0)
    }

    // -- screens --------------------------------------------------------------------------------

    private fun screenBrief() {
        para(card(body), plan.optString("brief"))
        if (cards().length() > 0) quiet(body, t("brief_next"))
    }

    private fun screenYesterday() {
        val c = plan.getJSONObject("commitment")
        val box = card(body)
        heading(box, "${t("you_said")} ${c.optString("step").ifEmpty { c.optString("text") }}")
        quiet(box, "${t("set_on")} ${prettyDate(c.optString("set_on"))}")
        plan.optJSONObject("commitment_thought")?.let { quiet(box, "${t("from")} '${it.optString("text").take(60)}'") }
        add(box, text(t("did_you"), 16f, p.ink), top = 10)
        chips(box, options("result_options"), { answers.result }) { answers.result = it }
        if (!c.isNull("thought_id")) {
            add(box, CheckBox(this).apply {
                text = t("idea_done")
                setTextColor(p.ink)
                isChecked = answers.ideaDone
                setOnCheckedChangeListener { _, on -> answers.ideaDone = on }
            }, top = 6)
        }
        quiet(box, t("note_optional"), top = 10)
        field(box, answers.note) { answers.note = it }
    }

    private fun screenList(arr: JSONArray?, optionsKey: String, target: MutableMap<String, String>,
                           started: Boolean = false, dated: Boolean = false) {
        val items = arr ?: JSONArray()
        for (i in 0 until items.length()) {
            val th = items.getJSONObject(i)
            val id = th.getString("id")
            val box = card(body)
            para(box, th.optString("text"))
            if (dated) quiet(box, prettyDate(th.optString("day")))
            if (started) quiet(box, t("started_on"))
            chips(box, options(optionsKey), { target[id] }) { target[id] = it }
        }
    }

    private fun screenDecisions() {
        val circling = plan.optJSONArray("circling") ?: JSONArray()
        for (i in 0 until circling.length()) {
            val item = circling.getJSONObject(i)
            val th = item.getJSONObject("thought")
            val id = th.getString("id")
            val box = card(body)
            heading(box, th.optString("text"))
            val matches = item.optJSONArray("matches") ?: JSONArray()
            for (j in 0 until minOf(3, matches.length())) {
                val m = matches.getJSONObject(j)
                val letGo = if (m.isNull("let_go_on")) "" else " (${t("you_let_go_on")} ${m.optString("let_go_on")})"
                quiet(box, "${t("came_up_again")}: ${m.getJSONObject("thought").optString("text")}$letGo")
            }
            chips(box, options("echo_options"), { answers.echo[id] }) { answers.echo[id] = it }
        }
        for (c in CheckinRules.conflicts(plan, weekly = true)) {
            val box = card(body)
            add(box, text(t("point_different"), 14f, p.warn))
            heading(box, "${t("new")} ${c.optString("new_text")}")
            para(box, "${t("earlier")} ${c.optString("other_text")}")
            conflictChoice(box, c, t("follow_new"), t("decide_later"), showOther = false)
        }
    }

    private fun conflictChoice(box: LinearLayout, c: JSONObject, first: String, later: String, showOther: Boolean = true) {
        val key = c.getString("new_id") to c.getString("other_ref")
        if (showOther) {
            add(box, text(t("points_from"), 14f, p.warn), top = 6)
            para(box, c.optString("other_text"))
        }
        c.optString("advice").takeIf { it.isNotEmpty() }?.let { quiet(box, "${t("claude")} $it", top = 4) }
        val opts = listOf("new" to first, "old" to t("keep_earlier"), "both" to t("keep_both"), "defer" to later)
        chips(box, opts, { answers.conflict[key]?.first }) { v -> answers.conflict[key] = v to (answers.conflict[key]?.second ?: "") }
        quiet(box, t("both_note"), top = 6)
        field(box, answers.conflict[key]?.second.orEmpty()) { s -> answers.conflict[key] = (answers.conflict[key]?.first ?: "defer") to s }
    }

    private fun screenCard() {
        val all = cards()
        cardIndex = cardIndex.coerceIn(0, all.length() - 1)
        val c = all.getJSONObject(cardIndex)
        val th = c.getJSONObject("thought")
        val id = th.getString("id")
        quiet(body, t("note_n_of").replace("{n}", "${cardIndex + 1}").replace("{total}", "${all.length()}"), 0)
        val box = card(body)
        heading(box, th.optString("text"))
        quiet(box, prettyDate(th.optString("day")))
        val conflicts = c.optJSONArray("conflicts") ?: JSONArray()
        for (i in 0 until conflicts.length()) conflictChoice(box, conflicts.getJSONObject(i), t("follow_this"), t("decide_sunday"))
        val urgency = c.optString("urgency")
        labels.optJSONObject("urgency_words")?.optString(urgency)?.takeIf { it.isNotEmpty() }?.let { word ->
            val reason = c.optString("reason")
            add(box, text(word + if (reason.isNotEmpty()) ": $reason" else "", 14f,
                if (urgency == "critical" || urgency == "soon") p.warn else p.quiet), top = 6)
        }
        c.optString("take").takeIf { it.isNotEmpty() }?.let { quiet(box, "${t("claude")} $it", top = 4) }
        val related = c.optJSONArray("related") ?: JSONArray()
        for (i in 0 until minOf(3, related.length())) {
            val r = related.getJSONObject(i)
            val why = r.optString("why")
            val prefix = if (why == "similar") t("like_earlier") else "${t("like_idea_you")} $why"
            quiet(box, "$prefix: ${r.getJSONObject("thought").optString("text")}")
        }
        val together = c.optJSONArray("together") ?: JSONArray()
        if (together.length() > 0) {
            val names = (0 until together.length()).joinToString("; ") { together.getJSONObject(it).optString("text").take(60) }
            val why = c.optString("together_why").takeIf { it.isNotEmpty() }?.let { " ($it)" }.orEmpty()
            quiet(box, "${t("together")} $names$why", top = 4)
        }
        // The decision stays in view below the note.
        chips(bottom, options("card_options"), { answers.cards[id] }) { v ->
            if (!guard.allows()) return@chips
            answers.cards[id] = v
            if (v == "next") {
                answers.cards.keys.filter { it != id && answers.cards[it] == "next" }.forEach { answers.cards[it] = "later" }
                answers.nextThoughtId = id
                answers.nextText = th.optString("text")
            } else if (answers.nextThoughtId == id) {
                answers.nextThoughtId = null
                if (answers.nextText == th.optString("text")) answers.nextText = ""
            }
            if (CheckinRules.movesOnAfterChoice(c)) {
                main.post {
                    guard.arm()
                    go(1)
                }
            } else {
                message.text = t("conflict_blocked")
                scroll.smoothScrollTo(0, 0)
            }
        }
    }

    private fun screenNext() {
        val picks = mutableListOf<JSONObject>()
        val all = cards()
        for (i in 0 until all.length()) {
            val th = all.getJSONObject(i).getJSONObject("thought")
            if (answers.cards[th.getString("id")] == "next") picks.add(th)
        }
        val candidates = plan.optJSONArray("candidates") ?: JSONArray()
        for (i in 0 until candidates.length()) {
            val th = candidates.getJSONObject(i)
            if (picks.none { it.getString("id") == th.getString("id") }) picks.add(th)
        }
        lateinit var nextField: EditText
        if (picks.isNotEmpty()) {
            quiet(body, t("pick_one"), 0)
            for (th in picks.take(5)) {
                val label = th.optString("text").let { if (it.length <= 70) it else it.take(67) + "…" }
                add(body, text(label, 15f, p.ink).apply {
                    background = rounded(p.surface, p.border, radius = 10)
                    setPadding(dp(12), dp(10), dp(12), dp(10))
                    setOnClickListener {
                        val id = th.getString("id")
                        answers.cards.keys.filter { answers.cards[it] == "next" }.forEach { answers.cards[it] = "later" }
                        if (id in answers.cards) answers.cards[id] = "next"
                        answers.nextThoughtId = id
                        answers.nextText = th.optString("text")
                        nextField.setText(answers.nextText)
                    }
                }, top = 4)
            }
        }
        add(body, text(t("one_small_step"), 17f, p.ink, bold = true), top = 12)
        nextField = field(body, answers.nextText) { s ->
            answers.nextText = s
            val picked = answers.nextThoughtId
            if (picked != null && picks.none { it.getString("id") == picked && it.optString("text") == s }) {
                answers.nextThoughtId = null  // typed something else: no longer linked to that note
            }
        }
        if (hasKey) {
            add(body, button(t("make_concrete"), quiet = true) { makeConcrete() }.apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            }, top = 8)
        }
        quiet(body, t("step_label"), top = 12)
        stepField = field(body, answers.nextStep, lines = 3) { answers.nextStep = it }
    }

    private fun makeConcrete() {
        val textNow = answers.nextText.trim()
        if (textNow.isEmpty()) {
            message.text = t("type_next_first")
            return
        }
        message.text = t("making_concrete")
        val ctx = applicationContext
        io.execute {
            val out = Bridge.concreteStep(ctx, planId, textNow, answers.nextThoughtId)
            main.post {
                if (isDestroyed) return@post
                message.text = ""
                if (out.optBoolean("ok")) {
                    answers.nextStep = out.optString("step")
                    stepField?.setText(answers.nextStep)
                }
            }
        }
    }

    // -- saving ---------------------------------------------------------------------------------

    private fun finishCheckin() {
        CheckinRules.missing(plan, answers)?.let { key ->
            goTo(if (key == "missing_result") "yesterday" else "next", t(key))
            return
        }
        saving = true
        showBusy(getString(R.string.saving))
        val ctx = applicationContext
        val json = answers.toJson()
        io.execute {
            val outcome = save(ctx, json)
            main.post {
                saving = false
                if (isDestroyed) return@post
                when (outcome) {
                    SaveOutcome.FAILED -> {
                        show()
                        message.text = t("save_failed")
                    }
                    else -> {
                        Thread { runCatching { Reminders.checkinSaved(ctx) } }.start()
                        val note = when (outcome) {
                            SaveOutcome.LAPTOP_WON -> Uploads.LAPTOP_WON
                            SaveOutcome.QUEUED -> getString(R.string.saved_offline)
                            else -> getString(R.string.saved)
                        }
                        android.widget.Toast.makeText(ctx, note, android.widget.Toast.LENGTH_LONG).show()
                        finish()
                    }
                }
            }
        }
    }

    enum class SaveOutcome { SENT, QUEUED, LAPTOP_WON, FAILED }

    /** Writes the answers into the vault copy, then sends the record first; queues it all if offline. */
    private fun save(ctx: android.content.Context, json: JSONObject): SaveOutcome {
        val mirror = VaultMirror.forContext(ctx)
        val before = mirror.snapshot()
        val res = Bridge.apply(ctx, planId, json, ZonedDateTime.now())
        if (!res.optBoolean("ok")) {
            Log.w(TAG, "Couldn't save the check-in: ${res.optString("error")}")
            mirror.restore(mirror.diff(before).let { it.first + it.second })
            return SaveOutcome.FAILED
        }
        val (changed, deleted) = mirror.diff(before)
        val record = res.getString("record_path")
        val items = mutableListOf<GroupItem>()
        fun item(path: String) {
            val etag = mirror.etag(path)
            items.add(GroupItem(path, if (etag == null) Pending.Kind.NEW else Pending.Kind.CHANGED, etag, java.io.File(mirror.dir, path)))
        }
        item(record)
        changed.filter { it != record }.forEach { item(it) }
        deleted.forEach { items.add(GroupItem(it, Pending.Kind.DELETED, mirror.etag(it), null)) }
        val group = UUID.randomUUID().toString()
        val box = Uploads.outbox(ctx)
        box.addGroup(group, items)
        Log.i(TAG, "Saved check-in (${items.size} files)")
        return try {
            val (result, _) = synchronized(Uploads.lock) {
                val mine = box.pending().filter { it.group == group }
                if (mine.isEmpty()) Uploads.GroupResult.SENT to 0  // the upload job sent it meanwhile
                else Uploads.sendGroup(OneDrive(ctx), mirror, box, group, mine)
            }
            if (result == Uploads.GroupResult.LAPTOP_WON) SaveOutcome.LAPTOP_WON else SaveOutcome.SENT
        } catch (e: Exception) {
            Log.i(TAG, "Check-in queued until OneDrive can be reached (${e.javaClass.simpleName})")
            Uploads.schedule(ctx)
            SaveOutcome.QUEUED
        }
    }

    private fun prettyDate(iso: String): String = try {
        val d = LocalDate.parse(iso.take(10))
        "${d.dayOfWeek.name.lowercase().replaceFirstChar { it.uppercase() }} ${d.dayOfMonth} " +
            d.month.name.lowercase().replaceFirstChar { it.uppercase() }
    } catch (e: Exception) {
        iso
    }
}
