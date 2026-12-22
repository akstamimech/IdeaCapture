package app.ideacapture

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CheckinLogicTest {
    private fun thought(id: String) = JSONObject().put("id", id).put("text", "note $id").put("status", "open")

    private fun card(id: String, conflicts: JSONArray = JSONArray()) =
        JSONObject().put("thought", thought(id)).put("urgency", "none").put("conflicts", conflicts)

    private fun conflict(newId: String, other: String) =
        JSONObject().put("new_id", newId).put("other_ref", other).put("other_text", "x").put("advice", "")

    private fun daily(commitment: Boolean = true, existing: JSONObject? = null): JSONObject = JSONObject()
        .put("commitment", if (commitment) JSONObject().put("text", "Run the spike").put("step", "30 min")
            .put("thought_id", "s1") else JSONObject.NULL)
        .put("cards", JSONArray().put(card("a")).put(card("b", JSONArray().put(conflict("b", "thought:o1")))))
        .put("personal", JSONArray().put(thought("p1")))
        .put("existing", existing ?: JSONObject.NULL)

    @Test
    fun defaultsMatchTheLaptop() {
        val a = CheckinAnswers.initial(daily(), weekly = false)
        assertEquals(mapOf("a" to "later", "b" to "later"), a.cards)
        assertEquals(mapOf(("b" to "thought:o1") to ("defer" to "")), a.conflict)
        assertEquals(mapOf("p1" to "keep"), a.personal)
        assertNull(a.result)
    }

    @Test
    fun answersJsonHasTheBridgeShape() {
        val a = CheckinAnswers.initial(daily(), weekly = false)
        a.result = "partly"
        a.nextText = "Book a lesson"
        a.conflict["b" to "thought:o1"] = "both" to "they fit"
        a.cards["a"] = "done"
        val j = a.toJson()
        assertEquals("partly", j.getString("result"))
        assertEquals("Book a lesson", j.getString("next_text"))
        assertEquals("Book a lesson", j.getString("next_step"))  // the step defaults to the text
        assertEquals("both", j.getJSONObject("conflict").getJSONArray("b|thought:o1").getString(0))
        assertEquals("they fit", j.getJSONObject("conflict").getJSONArray("b|thought:o1").getString(1))
        assertEquals("done", j.getJSONObject("cards").getString("a"))
        assertEquals("keep", j.getJSONObject("personal").getString("p1"))
    }

    @Test
    fun onlyThePickedCardStaysNext() {
        val a = CheckinAnswers.initial(daily(), weekly = false)
        a.cards["a"] = "next"
        a.cards["b"] = "next"
        a.nextThoughtId = "b"
        a.nextText = "note b"
        val cards = a.toJson().getJSONObject("cards")
        assertEquals("later", cards.getString("a"))
        assertEquals("next", cards.getString("b"))
    }

    @Test
    fun conflictNoteOnlyKeptWhenKeepingBoth() {
        val a = CheckinAnswers.initial(daily(), weekly = false)
        a.conflict["b" to "thought:o1"] = "new" to "stale note"
        assertEquals("", a.toJson().getJSONObject("conflict").getJSONArray("b|thought:o1").getString(1))
    }

    @Test
    fun finishNeedsResultAndNextLikeTheLaptop() {
        val plan = daily()
        val a = CheckinAnswers.initial(plan, weekly = false)
        assertEquals("missing_result", CheckinRules.missing(plan, a))
        a.result = "no"
        assertEquals("missing_next", CheckinRules.missing(plan, a))
        a.nextText = "   "
        assertEquals("missing_next", CheckinRules.missing(plan, a))
        a.nextText = "Book it"
        assertNull(CheckinRules.missing(plan, a))
        val noCommitment = daily(commitment = false)
        val b = CheckinAnswers.initial(noCommitment, weekly = false)
        b.nextText = "x"
        assertNull(CheckinRules.missing(noCommitment, b))
    }

    @Test
    fun aChoiceMovesOnUnlessTheCardHasAConflict() {
        assertTrue(CheckinRules.movesOnAfterChoice(card("a")))
        assertFalse(CheckinRules.movesOnAfterChoice(card("b", JSONArray().put(conflict("b", "thought:o1")))))
    }

    @Test
    fun tapGuardIgnoresASecondTapRightAfterMovingOn() {
        var now = 1000L
        val guard = TapGuard(400) { now }
        assertTrue(guard.allows())
        guard.arm()
        now += 200
        assertFalse(guard.allows())
        now += 250
        assertTrue(guard.allows())
    }

    @Test
    fun reopeningPrefillsSavedAnswers() {
        val existing = JSONObject()
            .put("yesterday", JSONObject().put("result", "yes").put("note", "went well").put("idea_done", true))
            .put("next", JSONObject().put("text", "note a").put("step", "do a").put("thought_id", "a"))
            .put("decisions", JSONArray()
                .put(JSONObject().put("kind", "card").put("thought", "a").put("decision", "next"))
                .put(JSONObject().put("kind", "conflict").put("new", "b").put("old", "thought:o1")
                    .put("decision", "both").put("note", "fits")))
        val a = CheckinAnswers.initial(daily(existing = existing), weekly = false)
        assertEquals("yes", a.result)
        assertEquals("went well", a.note)
        assertTrue(a.ideaDone)
        assertEquals("note a", a.nextText)
        assertEquals("do a", a.nextStep)
        assertEquals("a", a.nextThoughtId)
        assertEquals("next", a.cards["a"])
        assertEquals("both" to "fits", a.conflict["b" to "thought:o1"])
    }

    @Test
    fun weeklyDefaults() {
        val plan = JSONObject().put("commitment", JSONObject.NULL)
            .put("stalled", JSONArray().put(thought("s")))
            .put("circling", JSONArray().put(JSONObject().put("thought", thought("e")).put("matches", JSONArray())))
            .put("deferred", JSONArray().put(conflict("n", "direction:2026-W50")))
            .put("unshown", JSONArray().put(thought("u")))
            .put("personal", JSONArray())
            .put("existing", JSONObject.NULL)
        val a = CheckinAnswers.initial(plan, weekly = true)
        assertEquals(mapOf("s" to "later"), a.stalled)
        assertEquals(mapOf("e" to "later"), a.echo)
        assertEquals(mapOf(("n" to "direction:2026-W50") to ("defer" to "")), a.conflict)
        assertEquals(mapOf("u" to "keep"), a.unshown)
    }
}
