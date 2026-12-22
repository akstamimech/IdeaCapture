package app.ideacapture

import org.json.JSONArray
import org.json.JSONObject

/** The answers of one check-in on the phone, shaped like the Python `Answers`. */
class CheckinAnswers {
    var result: String? = null
    var note = ""
    var ideaDone = false
    var nextText = ""
    var nextStep = ""
    var nextThoughtId: String? = null
    val echo = LinkedHashMap<String, String>()
    val conflict = LinkedHashMap<Pair<String, String>, Pair<String, String>>()
    val stalled = LinkedHashMap<String, String>()
    val personal = LinkedHashMap<String, String>()
    val cards = LinkedHashMap<String, String>()
    val unshown = LinkedHashMap<String, String>()

    /** What phone_bridge.apply expects. Only the picked next thing's card stays "next". */
    fun toJson(): JSONObject {
        val text = nextText.trim()
        fun obj(m: Map<String, String>) = JSONObject().apply { m.forEach { (k, v) -> put(k, v) } }
        val conflicts = JSONObject()
        conflict.forEach { (key, value) ->
            val (decision, why) = value
            conflicts.put("${key.first}|${key.second}", JSONArray().put(decision).put(if (decision == "both") why.trim() else ""))
        }
        val cardOut = cards.mapValues { (id, v) -> if (v == "next" && id != nextThoughtId) "later" else v }
        return JSONObject()
            .put("result", result ?: JSONObject.NULL)
            .put("note", note.trim())
            .put("idea_done", ideaDone)
            .put("next_text", text)
            .put("next_step", nextStep.trim().ifEmpty { text })
            .put("next_thought_id", nextThoughtId ?: JSONObject.NULL)
            .put("echo", obj(echo))
            .put("conflict", conflicts)
            .put("stalled", obj(stalled))
            .put("personal", obj(personal))
            .put("cards", obj(cardOut))
            .put("unshown", obj(unshown))
    }

    companion object {
        private fun ids(arr: JSONArray?, inner: String? = null): List<String> =
            (0 until (arr?.length() ?: 0)).map { i ->
                val o = arr!!.getJSONObject(i)
                (if (inner != null) o.getJSONObject(inner) else o).getString("id")
            }

        /** The laptop window's defaults, then whatever a saved record for today says. */
        fun initial(plan: JSONObject, weekly: Boolean): CheckinAnswers {
            val a = CheckinAnswers()
            val cards = if (weekly) null else plan.optJSONArray("cards")
            ids(cards, "thought").forEach { a.cards[it] = "later" }
            ids(plan.optJSONArray("personal")).forEach { a.personal[it] = "keep" }
            if (weekly) {
                ids(plan.optJSONArray("circling"), "thought").forEach { a.echo[it] = "later" }
                ids(plan.optJSONArray("stalled")).forEach { a.stalled[it] = "later" }
                ids(plan.optJSONArray("unshown")).forEach { a.unshown[it] = "keep" }
            }
            for (c in CheckinRules.conflicts(plan, weekly)) a.conflict[c.getString("new_id") to c.getString("other_ref")] = "defer" to ""
            prefill(a, plan.optJSONObject("existing"))
            return a
        }

        private fun prefill(a: CheckinAnswers, rec: JSONObject?) {
            if (rec == null) return
            rec.optJSONObject("yesterday")?.let {
                a.result = if (it.isNull("result")) null else it.optString("result").ifEmpty { null }
                a.note = it.optString("note")
                a.ideaDone = it.optBoolean("idea_done")
            }
            rec.optJSONObject("next")?.let {
                a.nextText = it.optString("text")
                a.nextStep = it.optString("step")
                a.nextThoughtId = if (it.isNull("thought_id")) null else it.optString("thought_id").ifEmpty { null }
            }
            val decisions = rec.optJSONArray("decisions") ?: return
            for (i in 0 until decisions.length()) {
                val d = decisions.getJSONObject(i)
                val thought = d.optString("thought")
                val decision = d.optString("decision")
                when (d.optString("kind")) {
                    "echo" -> if (thought in a.echo) a.echo[thought] = decision
                    "stalled" -> if (thought in a.stalled) a.stalled[thought] = decision
                    "card" -> if (thought in a.cards) a.cards[thought] = decision
                    "unshown" -> if (thought in a.unshown) a.unshown[thought] = decision
                    "conflict" -> {
                        val key = d.optString("new") to d.optString("old")
                        if (key in a.conflict) a.conflict[key] = decision to d.optString("note")
                    }
                }
            }
        }
    }
}

/** The check-in's rules the phone screens apply, matching the laptop window. */
object CheckinRules {
    /** The conflicts the check-in asks about: the cards' (daily) or the deferred ones (weekly). */
    fun conflicts(plan: JSONObject, weekly: Boolean): List<JSONObject> {
        if (weekly) {
            val arr = plan.optJSONArray("deferred") ?: return emptyList()
            return (0 until arr.length()).map { arr.getJSONObject(it) }
        }
        val cards = plan.optJSONArray("cards") ?: return emptyList()
        return (0 until cards.length()).flatMap { i ->
            val cs = cards.getJSONObject(i).optJSONArray("conflicts") ?: JSONArray()
            (0 until cs.length()).map { cs.getJSONObject(it) }
        }
    }

    /** The key of the message to show (see labels.texts), or null when Finish may save. */
    fun missing(plan: JSONObject, a: CheckinAnswers): String? {
        if (!plan.isNull("commitment") && plan.optJSONObject("commitment") != null && a.result.isNullOrEmpty()) return "missing_result"
        if (a.nextText.isBlank()) return "missing_next"
        return null
    }

    fun movesOnAfterChoice(card: JSONObject): Boolean = (card.optJSONArray("conflicts")?.length() ?: 0) == 0
}

/** Ignores taps for a moment after the screen moved on by itself (a double tap's second half). */
class TapGuard(private val settleMs: Long = 400, private val clock: () -> Long = System::currentTimeMillis) {
    private var readyAt = 0L

    fun arm() {
        readyAt = clock() + settleMs
    }

    fun allows(): Boolean = clock() >= readyAt
}
