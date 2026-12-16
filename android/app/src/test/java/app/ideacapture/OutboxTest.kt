package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test
import java.nio.file.Files

class OutboxTest {
    private fun outbox() = Outbox(Files.createTempDirectory("outbox").toFile())

    @Test
    fun keepsPathAndContentUntilRemoved() {
        val box = outbox()
        box.add(ThoughtFile("thoughts/2026/12/2026-12-16_204507_a.md", "A", "a"))
        box.add(ThoughtFile("personal/thoughts/2026/12/2026-12-16_204508_b.md", "B", "b"))
        val pending = box.pending()
        assertEquals(listOf("thoughts/2026/12/2026-12-16_204507_a.md", "personal/thoughts/2026/12/2026-12-16_204508_b.md"),
            pending.map { it.relativePath })
        assertEquals("B", pending[1].file.readText())
        box.remove(pending[0])
        assertEquals(listOf("personal/thoughts/2026/12/2026-12-16_204508_b.md"), box.pending().map { it.relativePath })
    }

    @Test
    fun oldestFirstByCaptureTime() {
        val box = outbox()
        box.add(ThoughtFile("thoughts/2026/12/2026-12-16_090000_later.md", "x", "1"))
        box.add(ThoughtFile("personal/thoughts/2026/12/2026-12-16_080000_earlier.md", "y", "2"))
        assertEquals("personal/thoughts/2026/12/2026-12-16_080000_earlier.md", box.pending()[0].relativePath)
    }

    @Test
    fun ignoresHalfWrittenFiles() {
        val box = outbox()
        box.add(ThoughtFile("thoughts/2026/12/2026-12-16_090000_a.md", "x", "1"))
        java.io.File(box.dir, "partial.tmp").writeText("half")
        assertEquals(1, box.pending().size)
        assertFalse(box.pending()[0].file.name.endsWith(".tmp"))
    }
}
