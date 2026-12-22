package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test
import java.io.File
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

class OutboxGroupTest {
    private fun outbox() = Outbox(Files.createTempDirectory("outbox").toFile())

    @Test
    fun groupKeepsOrderKindsAndEtagsAcrossRestart() {
        val dir = Files.createTempDirectory("outbox").toFile()
        val vault = Files.createTempDirectory("vault").toFile()
        File(vault, "rec.md").writeText("R")
        File(vault, "a.md").writeText("A")
        Outbox(dir).addGroup("g1", listOf(
            GroupItem("checkins/daily/2026/12/2026-12-22.md", Pending.Kind.NEW, null, File(vault, "rec.md")),
            GroupItem("thoughts/a.md", Pending.Kind.CHANGED, "\"{etag},1\"", File(vault, "a.md")),
            GroupItem("personal/thoughts/p.md", Pending.Kind.DELETED, "e9", null),
        ))
        val again = Outbox(dir).pending()
        assertEquals(listOf("checkins/daily/2026/12/2026-12-22.md", "thoughts/a.md", "personal/thoughts/p.md"),
            again.map { it.relativePath })
        assertEquals(listOf(Pending.Kind.NEW, Pending.Kind.CHANGED, Pending.Kind.DELETED), again.map { it.kind })
        assertEquals("\"{etag},1\"", again[1].baseEtag)
        assertEquals("g1", again[0].group)
        assertEquals("A", again[1].file.readText())
    }

    @Test
    fun capturesComeBeforeCheckinGroupsAndHaveNoGroup() {
        val box = outbox()
        val vault = Files.createTempDirectory("vault").toFile()
        File(vault, "r.md").writeText("R")
        box.addGroup("g1", listOf(GroupItem("checkins/daily/2026/12/2026-12-22.md", Pending.Kind.NEW, null, File(vault, "r.md"))))
        box.add(ThoughtFile("thoughts/2026/12/2026-12-22_090000_a.md", "x", "1"))
        val pending = box.pending()
        assertEquals("thoughts/2026/12/2026-12-22_090000_a.md", pending[0].relativePath)
        assertEquals(null, pending[0].group)
        assertEquals(Pending.Kind.NEW, pending[0].kind)
    }

    @Test
    fun removeGroupDropsEveryEntryOfIt() {
        val box = outbox()
        val vault = Files.createTempDirectory("vault").toFile()
        File(vault, "r.md").writeText("R")
        box.addGroup("g1", listOf(
            GroupItem("checkins/daily/2026/12/2026-12-22.md", Pending.Kind.NEW, null, File(vault, "r.md")),
            GroupItem("personal/thoughts/p.md", Pending.Kind.DELETED, "e9", null),
        ))
        box.add(ThoughtFile("thoughts/2026/12/2026-12-22_090000_a.md", "x", "1"))
        box.removeGroup("g1")
        assertEquals(listOf("thoughts/2026/12/2026-12-22_090000_a.md"), box.pending().map { it.relativePath })
    }
}

class OutboxCaptureReplacedTest {
    @Test
    fun aCheckinsVersionReplacesAQueuedCaptureOfTheSameNote() {
        val box = Outbox(Files.createTempDirectory("outbox").toFile())
        val vault = Files.createTempDirectory("vault").toFile()
        val path = "thoughts/2026/12/2026-12-22_090000_a.md"
        box.add(ThoughtFile(path, "captured", "1"))
        File(vault, "a.md").writeText("captured, then let go")
        box.addGroup("g1", listOf(GroupItem(path, Pending.Kind.NEW, null, File(vault, "a.md"))))
        val pending = box.pending()
        assertEquals(listOf(path), pending.map { it.relativePath })
        assertEquals("g1", pending[0].group)
        assertEquals("captured, then let go", pending[0].file.readText())
    }
}
