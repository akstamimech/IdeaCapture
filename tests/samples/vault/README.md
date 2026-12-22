# Idea Vault

Every thought captured with Idea Capture lives here as one Markdown file.

## Folders

- `thoughts/YYYY/MM/` holds one `.md` file per shared thought, named
  `YYYY-MM-DD_HHMMSS_first-few-words.md`; `audio/YYYY/MM/` holds voice recordings.
- `personal/thoughts/` and `personal/audio/` hold thoughts marked personal. Idea Capture
  never sends these to Claude. They still sync with OneDrive.
- `checkins/daily/` and `checkins/weekly/` hold the record of each check-in.
- `vault.json` records the schema version of this vault.
- `.app/` is written by the desktop app for the phone app: `schedule.json` (check-in times and
  models, never the API key) and `echo_index.npz` (numbers for spotting ideas that come back,
  shared thoughts only, no text). `.app/conflicts/` keeps OneDrive conflict copies after they
  were merged. Safe to delete; the desktop app writes it again.

## Thought file format

Each file starts with a YAML header between `---` lines, then the thought as plain text.
Key fields: `id`, `created` (local time with offset), `created_utc`, `device`, `source`
(`text` or `voice`), `status` (`open`, `started`, `done`, `let_go`), `status_changed`,
`echo_of`, `conflicts_with`, `supersedes`, `conflict_note`, `private` (personal only),
`schema`. Voice thoughts add `audio`, `audio_seconds`, `transcriber`, `language`,
`edited_after_transcription` and, when edited, `raw_transcript`.

The files open as-is in Obsidian and any text editor.
