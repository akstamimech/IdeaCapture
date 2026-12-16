package app.ideacapture

import java.text.Normalizer
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.UUID

/** What the person captured, before it becomes a vault file. */
data class Capture(
    val text: String,
    val source: String = "text",
    val private: Boolean = false,
    val transcript: String? = null,
    val language: String? = null,
)

/** One thought as a vault file: where it goes (relative to the vault) and what it says. */
data class ThoughtFile(val relativePath: String, val content: String, val id: String)

/**
 * The Idea Vault's thought format (schema 2), identical to the desktop app's vault.py:
 * a YAML header between --- lines, then the thought as plain text. Strings are written as
 * JSON-style double-quoted strings, which are valid YAML.
 */
object VaultFormat {
    const val SCHEMA = 2
    private val STAMP = DateTimeFormatter.ofPattern("yyyy-MM-dd_HHmmss")
    private val ISO = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ssXXX")
    private val UTC = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'")

    fun slugify(text: String, maxWords: Int = 6, maxLen: Int = 48): String {
        val ascii = Normalizer.normalize(text, Normalizer.Form.NFKD).filter { it.code < 128 }
        val words = Regex("[a-z0-9]+").findAll(ascii.lowercase(Locale.ROOT)).map { it.value }.take(maxWords).toList()
        val slug = words.joinToString("-").take(maxLen).trim('-')
        return slug.ifEmpty { "idea" }
    }

    fun quote(value: String): String {
        val sb = StringBuilder("\"")
        for (ch in value) {
            when {
                ch == '\\' -> sb.append("\\\\")
                ch == '"' -> sb.append("\\\"")
                ch == '\n' -> sb.append("\\n")
                ch == '\r' -> sb.append("\\r")
                ch == '\t' -> sb.append("\\t")
                ch.code < 0x20 -> sb.append(String.format(Locale.ROOT, "\\u%04x", ch.code))
                else -> sb.append(ch)
            }
        }
        return sb.append('"').toString()
    }

    fun build(
        c: Capture,
        now: ZonedDateTime,
        device: String,
        os: String,
        appVersion: String,
        id: String = UUID.randomUUID().toString(),
    ): ThoughtFile {
        val text = c.text.trim()
        val folder = (if (c.private) "personal/thoughts" else "thoughts") +
            "/%04d/%02d".format(Locale.ROOT, now.year, now.monthValue)
        val path = "$folder/${now.format(STAMP)}_${slugify(text)}.md"

        val header = StringBuilder("---\n")
        fun line(key: String, value: String) = header.append(key).append(": ").append(value).append('\n')
        line("id", quote(id))
        line("created", quote(now.format(ISO)))
        line("created_utc", quote(now.withZoneSameInstant(ZoneOffset.UTC).format(UTC)))
        val tz = TimeZone.getTimeZone(now.zone)
        line("timezone", quote(tz.getDisplayName(tz.inDaylightTime(Date.from(now.toInstant())), TimeZone.SHORT, Locale.ROOT)))
        line("device", quote(device))
        line("os", quote(os))
        line("source", quote(c.source))
        line("status", quote("open"))
        if (c.private) line("private", "true")
        if (c.source == "voice") {
            val edited = c.transcript != null && c.transcript.trim() != text
            line("transcriber", quote("android speech"))
            line("language", c.language?.let { quote(it) } ?: "null")
            line("edited_after_transcription", edited.toString())
            if (edited) line("raw_transcript", quote(c.transcript!!.trim()))
        }
        line("tags", "[]")
        line("app", quote("idea-capture-android $appVersion"))
        line("schema", SCHEMA.toString())
        header.append("---\n\n").append(text).append('\n')
        return ThoughtFile(path, header.toString(), id)
    }
}
