package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class FrontMatterTest {
    private val note = """
        |---
        |id: abc
        |created: '2026-12-15T12:00:00+01:00'
        |status: open
        |echo_of: [x1, x2]
        |tags: []
        |schema: 2
        |---
        |
        |take dutch lessons twice a week
        |""".trimMargin()

    private val record = """
        |---
        |kind: daily
        |for_date: '2026-12-21'
        |next:
        |  text: Run the spike
        |  step: Run it for 30 minutes
        |decisions:
        |- kind: card
        |  thought: abc
        |  decision: later
        |device: laptop
        |---
        |
        |Next: Run the spike
        |""".trimMargin()

    private fun edit(text: String, vararg changes: Pair<String, String?>): String {
        val (fields, body) = FrontMatter.parse(text)
        for ((k, v) in changes) if (v == null) fields.remove(k) else fields[k] = v
        return FrontMatter.serialize(fields, body)
    }

    @Test
    fun roundTripIsExact() {
        assertEquals(note, FrontMatter.serialize(FrontMatter.parse(note).first, FrontMatter.parse(note).second))
        assertEquals(record, FrontMatter.serialize(FrontMatter.parse(record).first, FrontMatter.parse(record).second))
    }

    @Test
    fun keysAndBlockValues() {
        val (fields, body) = FrontMatter.parse(record)
        assertEquals(listOf("kind", "for_date", "next", "decisions", "device"), fields.keys.toList())
        assertTrue(fields["decisions"]!!.contains("decision: later"))
        assertTrue(body.contains("Next: Run the spike"))
    }

    @Test
    fun realSampleThoughtRoundTrips() {
        val dir = File("../../tests/samples/vault/thoughts")
        val files = dir.walkTopDown().filter { it.isFile && it.name.endsWith(".md") }.toList()
        assertTrue("sample vault not found at ${dir.absolutePath}", files.isNotEmpty())
        for (f in files) {
            val text = f.readText()
            val (fields, body) = FrontMatter.parse(text)
            assertEquals(f.name, text, FrontMatter.serialize(fields, body, FrontMatter.eol(text)))
        }
    }

    @Test
    fun mergeAppliesMyChangeWhenTheirsUnchanged() {
        val mine = edit(note, "status" to " done")
        assertEquals(mine, FrontMatter.mergeEdits(note, mine, note))
    }

    @Test
    fun mergeKeepsTheirsWhenTheyChangedTheSameField() {
        val mine = edit(note, "status" to " done")
        val theirs = edit(note, "status" to " let_go")
        val merged = FrontMatter.mergeEdits(note, mine, theirs)!!
        assertTrue(merged.contains("status: let_go"))
        assertEquals(listOf("status"), FrontMatter.droppedFields(note, mine, theirs))
    }

    @Test
    fun mergeAppliesUntouchedFieldAndKeepsTheirOtherChange() {
        val mine = edit(note, "later_until" to " '2026-12-29'")
        val theirs = edit(note, "echo_of" to " [x1, x2, x3]")
        val merged = FrontMatter.mergeEdits(note, mine, theirs)!!
        assertTrue(merged.contains("later_until: '2026-12-29'"))
        assertTrue(merged.contains("echo_of: [x1, x2, x3]"))
        assertTrue(FrontMatter.droppedFields(note, mine, theirs).isEmpty())
    }

    @Test
    fun mergeRemovesFieldIRemoved() {
        val base = edit(note, "later_until" to " '2026-12-29'")
        val mine = edit(base, "later_until" to null)
        assertTrue(!FrontMatter.mergeEdits(base, mine, base)!!.contains("later_until"))
    }

    @Test
    fun mergeKeepsTheirLineEndings() {
        val crlf = note.replace("\n", "\r\n")
        val mine = edit(note, "status" to " done")
        val merged = FrontMatter.mergeEdits(note, mine, crlf)!!
        assertTrue(merged.contains("status: done\r\n"))
        assertTrue(!merged.replace("\r\n", "").contains("\n"))
    }

    @Test
    fun mergeRefusesWhenTheTextItselfChanged() {
        val mine = note.replace("twice a week", "three times a week")
        assertNull(FrontMatter.mergeEdits(note, mine, note))
    }
}
