package app.ideacapture

/**
 * The YAML header of a vault file, read field by field without a YAML library: each top-level
 * key keeps its raw text (everything after "key:", including indented or "- " continuation
 * lines), so lists and nested values round-trip byte for byte.
 *
 * Used to merge the phone's check-in edits (always header field edits) onto a newer version
 * from OneDrive: a field the phone changed is applied only if OneDrive still has the value the
 * phone started from. Otherwise the newer value wins.
 */
object FrontMatter {
    private val KEY = Regex("^([A-Za-z_][A-Za-z0-9_-]*):(.*)$")

    /** "\r\n" if the file uses Windows line endings (files the laptop wrote), else "\n". */
    fun eol(text: String): String = if (text.contains("\r\n")) "\r\n" else "\n"

    /** Fields in order, and the rest of the file after the closing "---" line ("\n" line endings). */
    fun parse(text: String): Pair<LinkedHashMap<String, String>, String> {
        val t = text.replace("\r\n", "\n")
        require(t.startsWith("---\n")) { "missing header" }
        val end = t.indexOf("\n---\n", 3)
        require(end >= 0) { "unterminated header" }
        val header = t.substring(4, end)
        val rest = t.substring(end + 5)
        val fields = LinkedHashMap<String, String>()
        var key: String? = null
        val value = StringBuilder()
        fun flush() {
            key?.let { fields[it] = value.toString() }
            value.setLength(0)
        }
        for (line in header.split("\n")) {
            val m = KEY.matchEntire(line)
            if (m != null) {
                flush()
                key = m.groupValues[1]
                value.append(m.groupValues[2])
            } else {
                require(key != null) { "header line before any key" }
                value.append("\n").append(line)
            }
        }
        flush()
        return fields to rest
    }

    fun serialize(fields: Map<String, String>, rest: String, eol: String = "\n"): String {
        val text = "---\n" + fields.entries.joinToString("\n") { (k, v) -> "$k:$v" } + "\n---\n" + rest
        return if (eol == "\n") text else text.replace("\n", eol)
    }

    /**
     * My edits (base → mine) applied onto theirs, field by field, where theirs still has base's
     * value. Null if the text below the header differs between base and mine (never the case
     * for check-in edits), so the caller keeps theirs.
     */
    fun mergeEdits(base: String, mine: String, theirs: String): String? {
        val (b, bRest) = parse(base)
        val (m, mRest) = parse(mine)
        val (t, tRest) = parse(theirs)
        if (bRest != mRest) return null
        val out = LinkedHashMap(t)
        for (k in (b.keys + m.keys)) {
            if (m[k] == b[k]) continue
            if (t[k] != b[k]) continue  // they changed it too: theirs is newer
            val mine2 = m[k]
            if (mine2 == null) out.remove(k) else out[k] = mine2
        }
        return serialize(out, tRest, eol(theirs))
    }

    /** Fields I changed that theirs changed too, so my value was dropped. */
    fun droppedFields(base: String, mine: String, theirs: String): List<String> {
        val (b, _) = parse(base)
        val (m, _) = parse(mine)
        val (t, _) = parse(theirs)
        return (b.keys + m.keys).distinct().filter { m[it] != b[it] && t[it] != b[it] && t[it] != m[it] }
    }
}
