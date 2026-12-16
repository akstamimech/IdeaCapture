package app.ideacapture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.ZoneId
import java.time.ZonedDateTime

class VaultFormatTest {
    private val now = ZonedDateTime.of(2026, 12, 16, 20, 45, 7, 0, ZoneId.of("Europe/Amsterdam"))

    private fun build(c: Capture, id: String = "fixed-id") =
        VaultFormat.build(c, now, device = "OnePlus 15R", os = "Android 16", appVersion = "0.1.0", id = id)

    @Test
    fun sharedThoughtGoesToThoughtsByMonth() {
        val t = build(Capture("Drone tag with LED trails"))
        assertEquals("thoughts/2026/12/2026-12-16_204507_drone-tag-with-led-trails.md", t.relativePath)
    }

    @Test
    fun personalThoughtGoesToPersonal() {
        val t = build(Capture("secret", private = true))
        assertTrue(t.relativePath.startsWith("personal/thoughts/2026/12/"))
        assertTrue(t.content.contains("\nprivate: true\n"))
    }

    @Test
    fun headerMatchesTheDesktopFormat() {
        val c = build(Capture("Line one\nLine \"two\"")).content
        val expected = """
            |---
            |id: "fixed-id"
            |created: "2026-12-16T20:45:07+01:00"
            |created_utc: "2026-12-16T19:45:07Z"
            |timezone: "CET"
            |device: "OnePlus 15R"
            |os: "Android 16"
            |source: "text"
            |status: "open"
            |tags: []
            |app: "idea-capture-android 0.1.0"
            |schema: 2
            |---
            |
            |Line one
            |Line "two"
            |""".trimMargin()
        assertEquals(expected, c)
    }

    @Test
    fun voiceThoughtRecordsLanguageAndRawTranscriptWhenEdited() {
        val c = build(Capture("Edited", source = "voice", transcript = "Raw words", language = "nl-NL")).content
        assertTrue(c.contains("\nsource: \"voice\"\n"))
        assertTrue(c.contains("\ntranscriber: \"android speech\"\n"))
        assertTrue(c.contains("\nlanguage: \"nl-NL\"\n"))
        assertTrue(c.contains("\nedited_after_transcription: true\n"))
        assertTrue(c.contains("\nraw_transcript: \"Raw words\"\n"))
        val unedited = build(Capture("Same", source = "voice", transcript = "Same", language = "en-US")).content
        assertTrue(unedited.contains("\nedited_after_transcription: false\n"))
        assertFalse(unedited.contains("raw_transcript"))
    }

    @Test
    fun hindiTextIsKeptAndGetsAFallbackName() {
        val text = "ड्रोन को पकड़ने वाला खेल"
        val t = build(Capture(text))
        assertTrue(t.relativePath.endsWith("_idea.md"))
        assertTrue(t.content.endsWith("\n$text\n"))
    }

    @Test
    fun quotesAndControlCharactersAreEscaped() {
        assertEquals("\"a\\\\b \\\"c\\\" \\n \\t \\u0001 é\"", VaultFormat.quote("a\\b \"c\" \n \t \u0001 é"))
    }

    @Test
    fun slugifyMatchesTheDesktopApp() {
        assertEquals("drone-tag-but-with-led-trails", VaultFormat.slugify("Drone tag, but with LED trails & café vibes: what if?!"))
        assertEquals("idea", VaultFormat.slugify("!!!"))
        assertEquals("cafe-ideas", VaultFormat.slugify("Café ideas"))
    }

    /** Writes sample files for the desktop app's loader to check (CI sets -DvaultSamples). */
    @Test
    fun writeSamplesForTheDesktopLoader() {
        val dir = System.getProperty("vaultSamples").orEmpty()
        if (dir.isEmpty()) return
        val samples = listOf(
            build(Capture("Plain idea from the phone"), id = "sample-text"),
            build(Capture("ड्रोन को पकड़ने वाला खेल"), id = "sample-hindi"),
            build(Capture("Edited \"voice\"\nsecond line", source = "voice", transcript = "raw", language = "hi-IN"), id = "sample-voice"),
            build(Capture("only mine", private = true), id = "sample-private"),
        )
        for (s in samples) {
            val f = File(dir, s.relativePath)
            f.parentFile.mkdirs()
            f.writeText(s.content, Charsets.UTF_8)
        }
    }
}
