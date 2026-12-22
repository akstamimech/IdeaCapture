package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class VaultMirrorTest {
    private fun mirror(): VaultMirror {
        val root = Files.createTempDirectory("mirror").toFile()
        return VaultMirror(File(root, "vault"), File(root, "base"))
    }

    @Test
    fun applyRemoteWritesCopyAndBaseAndRemembersEtag() {
        val m = mirror()
        m.applyRemote("thoughts/2026/12/a.md", "A".toByteArray(), "e1", "id1")
        assertEquals("A", File(m.dir, "thoughts/2026/12/a.md").readText())
        assertEquals("A", m.baseText("thoughts/2026/12/a.md"))
        assertEquals("e1", m.etag("thoughts/2026/12/a.md"))
        assertEquals("thoughts/2026/12/a.md", m.pathForId("id1"))
    }

    @Test
    fun snapshotAndDiffFindChangedNewAndDeleted() {
        val m = mirror()
        m.applyRemote("thoughts/a.md", "A".toByteArray(), "e1", "1")
        m.applyRemote("personal/thoughts/p.md", "P".toByteArray(), "e2", "2")
        m.applyRemote("checkins/daily/2026/12/2026-12-21.md", "R".toByteArray(), "e3", "3")
        val before = m.snapshot()
        File(m.dir, "thoughts/a.md").writeText("A2")
        File(m.dir, "personal/thoughts/p.md").delete()
        File(m.dir, "thoughts/p.md").writeText("P")
        val (changed, deleted) = m.diff(before)
        assertEquals(listOf("thoughts/a.md", "thoughts/p.md"), changed)
        assertEquals(listOf("personal/thoughts/p.md"), deleted)
    }

    @Test
    fun restorePutsBackBaseAndRemovesNewFiles() {
        val m = mirror()
        m.applyRemote("thoughts/a.md", "A".toByteArray(), "e1", "1")
        File(m.dir, "thoughts/a.md").writeText("changed")
        File(m.dir, "thoughts/new.md").writeText("new")
        m.restore(listOf("thoughts/a.md", "thoughts/new.md"))
        assertEquals("A", File(m.dir, "thoughts/a.md").readText())
        assertFalse(File(m.dir, "thoughts/new.md").exists())
    }

    @Test
    fun removeRemoteForgetsTheFile() {
        val m = mirror()
        m.applyRemote("thoughts/a.md", "A".toByteArray(), "e1", "1")
        m.removeRemote("thoughts/a.md")
        assertFalse(File(m.dir, "thoughts/a.md").exists())
        assertNull(m.etag("thoughts/a.md"))
        assertNull(m.baseText("thoughts/a.md"))
    }

    @Test
    fun markUploadedMakesTheCopyTheNewBase() {
        val m = mirror()
        m.applyRemote("thoughts/a.md", "A".toByteArray(), "e1", "1")
        File(m.dir, "thoughts/a.md").writeText("A2")
        m.markUploaded("thoughts/a.md", "e2", null)
        assertEquals("A2", m.baseText("thoughts/a.md"))
        assertEquals("e2", m.etag("thoughts/a.md"))
    }

    @Test
    fun etagsSurviveANewInstance() {
        val root = Files.createTempDirectory("mirror").toFile()
        VaultMirror(File(root, "vault"), File(root, "base")).applyRemote("thoughts/a b.md", "A".toByteArray(), "e1", "id 1")
        val again = VaultMirror(File(root, "vault"), File(root, "base"))
        assertEquals("e1", again.etag("thoughts/a b.md"))
        assertEquals("thoughts/a b.md", again.pathForId("id 1"))
    }

    @Test
    fun audioIsNeverMirrored() {
        assertTrue(VaultMirror.excluded("audio/2026/12/x.wav"))
        assertTrue(VaultMirror.excluded("personal/audio/2026/12/x.wav"))
        assertFalse(VaultMirror.excluded("thoughts/2026/12/x.md"))
        val m = mirror()
        try {
            m.applyRemote("audio/x.wav", ByteArray(1), "e", "i")
            throw AssertionError("audio was accepted")
        } catch (expected: IllegalArgumentException) {
        }
    }
}
