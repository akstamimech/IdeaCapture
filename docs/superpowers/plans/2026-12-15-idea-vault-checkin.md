# Idea Vault Check-in Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a forced daily check-in, a weekly review and on-demand check-ins to Idea Capture, turning recurring and conflicting ideas into decisions, with personal thoughts kept from Claude by code.

**Architecture:** The single-file app is split into focused modules. Pure logic (vault files, check-in records, scheduling, echo index, Claude payloads, check-in planning and applying) is tested with pytest on any OS; the Tk check-in window and app wiring are tested by a manual checklist on Windows. All state lives in vault files on OneDrive; only the embedding cache and settings live in the app folder.

**Tech Stack:** Python 3.10+, tkinter, PyYAML, fastembed (ONNX, no PyTorch) with `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, anthropic SDK, numpy, pytest. Existing: faster-whisper, sounddevice, pystray, pillow.

**Spec:** Claude Doc "Idea Vault check-in design", https://claude.ai/artifact/CX8YkwhoD24SybUJzv9SED

## Global Constraints

- Anything under `personal/` is never passed to the embedding index or to Claude. Enforced in code: `EchoIndex.sync` and every `Advisor` method raise `PrivacyError` on a private thought.
- Decisions on personal thoughts are stored only on those thoughts, never in check-in records.
- Daily check-in: 18:00, Monday to Friday. Weekly review: Sunday 18:00. Saturday: none. All three are settings.
- Snooze: once per check-in, for 1 hour. After that the window stays on top and cannot be closed until answered. Tray Quit still works.
- A check-in missed at 18:00 opens at the next app start or tick that same day.
- Context limits: up to 5 nearest earlier thoughts per today thought; the last 4 weekly direction lines; above 50 thoughts in a week, send only each thought's first line.
- Embedding model: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` via fastembed, CPU. Must match across English, Hindi and Dutch.
- Echo threshold: cosine similarity ≥ 0.75, setting `echo_threshold`.
- Claude models: `claude-haiku-5-5` for daily calls, `claude-sonnet-5-5` for the weekly call; settings `daily_model`, `weekly_model`.
- Claude tone: plain and direct, no praise, no encouragement, no counting of ideas.
- API key: `anthropic_api_key` in the app's `config.json`, falling back to env `ANTHROPIC_API_KEY`. Never written to the vault.
- No key, no network or a bad response: the check-in still runs without the concrete step, conflicts or direction line.
- Statuses: `open`, `started`, `done`, `let_go`. A file without `status` is `open`.
- Vault schema 2. Schema 1 files are read as-is and only rewritten when a field on them changes.
- "Stalled": status `started` with `status_changed` more than 14 days ago and not the next one thing in any record from the last 14 days.
- Day boundary: local midnight.
- Check-in hotkey default `win+alt+c`, setting `checkin_hotkey`.
- No praise, streaks or idea counts anywhere in the UI.

## Review Focus

1. **A malformed or half-synced vault file** (empty `.md`, broken header, OneDrive conflict copy): skipped with a log line; the check-in never crashes. Test: `test_iter_thoughts_skips_malformed_files` (Task 2).
2. **First run with an empty vault**: no records, no index, no thoughts; the check-in shows only the next-one-thing step. Test: `test_prepare_daily_on_empty_vault` (Task 7).
3. **Claude unavailable or returning non-JSON**: concrete step is `None`, conflicts are `[]`, direction is `None`, no exception. Test: `test_advisor_degrades_on_bad_response` (Task 6).
4. **A gap in check-ins** (missed Monday, holiday week): Tuesday's check-in asks about the newest open commitment, however old. Test: `test_open_commitment_across_gap` (Task 3).
5. **Hindi text**: a Devanagari thought round-trips through save, load and update unchanged, and gets a valid filename. Test: `test_hindi_thought_round_trip` (Task 2).

---

## File Structure

| File | Responsibility |
| --- | --- |
| `vault.py` (new) | Thought files: paths, save, load, iterate, update fields, share personal thoughts. Moved out of `idea_capture.py`. |
| `checkins.py` (new) | Daily and weekly record files, open commitment, direction lines, deferred conflicts. |
| `scheduler.py` (new) | When a check-in is due; snooze rules. |
| `echoes.py` (new) | Embedding cache of shared thoughts; nearest neighbours and echoes. |
| `advisor.py` (new) | Claude payloads with limits, privacy guard, API calls with graceful failure. |
| `checkin_flow.py` (new) | Prepare a daily or weekly check-in plan; apply answers to the vault. No UI. |
| `checkin_window.py` (new) | Tk window for check-ins, forced and on-demand. |
| `idea_capture.py` (modify) | Wiring: personal toggle, second hotkey, tray item, scheduler tick, settings. |
| `tests/` (new) | pytest for every module above except the two UI files. |

---

### Task 1: Repository and test setup

**Files:**
- Create: `.gitignore`, `requirements-dev.txt`, `tests/conftest.py`

**Interfaces:**
- Produces: fixture `vault(tmp_path) -> Path` returning an initialised vault root; fixture `now() -> datetime` returning `2026-12-15 18:05` in a fixed `+01:00` zone.

- [ ] **Step 1:** `git init` in the IdeaCapture folder. `.gitignore`: `.venv/`, `__pycache__/`, `config.json`, `idea_capture.log`, `echo_index.npz`, `*.tmp`.
- [ ] **Step 2:** `requirements-dev.txt`: `-r requirements.txt` and `pytest`.
- [ ] **Step 3:** `tests/conftest.py` with the two fixtures; `vault` calls `vault.ensure_vault` (Task 2 makes it importable, so write the fixture now and run it after Task 2).
- [ ] **Step 4:** Commit: `git add -A && git commit -m "Set up repository and tests"`

### Task 2: Vault module, schema 2

**Files:**
- Create: `vault.py`, `tests/test_vault.py`
- Modify: `idea_capture.py` (import `save_thought`, `ensure_vault`, `slugify`, `write_wav` from `vault`; delete them and `yaml_value` locally)
- Modify: `requirements.txt` (add `pyyaml`)

**Interfaces:**
- Produces:
  - `SCHEMA_VERSION = 2`, `STATUSES = ("open", "started", "done", "let_go")`
  - `@dataclass Thought: id: str; path: Path; created: datetime; text: str; meta: dict` with properties `status -> str`, `private -> bool`, `day -> date` (local date of `created`)
  - `ensure_vault(root: Path) -> None`: also creates `personal/thoughts`, `personal/audio`, `checkins/daily`, `checkins/weekly`; writes or upgrades `vault.json` to `schema_version: 2`
  - `save_thought(root, text, *, source="text", private=False, audio=None, transcript=None, language=None, model=None, keep_audio=True, now=None) -> Path`
  - `load_thought(path: Path) -> Thought` (raises `ValueError` on a missing or unparseable header)
  - `iter_thoughts(root: Path, *, private: bool = False) -> Iterator[Thought]`: `private=False` reads only `thoughts/`, `private=True` reads only `personal/thoughts/`, oldest first
  - `find_thought(root: Path, thought_id: str) -> Thought | None` (shared only)
  - `update_thought(thought: Thought, *, today: date, **fields) -> Thought`
  - `share_thought(root: Path, thought: Thought) -> Thought`

- [ ] **Step 1: Write the failing tests** in `tests/test_vault.py`:

```python
def test_save_shared_thought_has_schema2_header(vault, now):
    t = load_thought(save_thought(vault, "Drone tag idea", now=now))
    assert t.path.parent == vault / "thoughts" / "2026" / "12"
    assert t.status == "open" and not t.private
    assert t.meta["schema"] == 2 and t.text == "Drone tag idea"

def test_save_private_goes_to_personal(vault, now):
    t = load_thought(save_thought(vault, "secret", private=True, now=now))
    assert t.path.parent == vault / "personal" / "thoughts" / "2026" / "12"
    assert t.private and t.meta["private"] is True

def test_iter_thoughts_never_mixes_shared_and_personal(vault, now):
    save_thought(vault, "shared", now=now); save_thought(vault, "mine", private=True, now=now)
    assert [t.text for t in iter_thoughts(vault)] == ["shared"]
    assert [t.text for t in iter_thoughts(vault, private=True)] == ["mine"]

def test_schema1_file_loads_as_open(vault):
    p = vault / "thoughts" / "2026" / "12" / "2026-12-15_224233_old.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('---\nid: "abc"\ncreated: "2026-12-15T22:42:33+01:00"\nsource: "text"\ntags: []\nschema: 1\n---\n\nOld idea\n', encoding="utf-8")
    t = load_thought(p)
    assert (t.id, t.status, t.private, t.text) == ("abc", "open", False, "Old idea")

def test_update_status_sets_status_changed(vault, now):
    t = load_thought(save_thought(vault, "x", now=now))
    t2 = update_thought(t, today=date(2026, 12, 16), status="started")
    assert load_thought(t.path).meta["status_changed"] == "2026-12-16" and t2.status == "started"

def test_update_rejects_unknown_status(vault, now):
    t = load_thought(save_thought(vault, "x", now=now))
    with pytest.raises(ValueError): update_thought(t, today=now.date(), status="maybe")

def test_share_moves_file_and_audio_and_drops_private(vault, now):
    audio = np.zeros(16000, dtype="float32")
    t = load_thought(save_thought(vault, "mine", private=True, source="voice", audio=audio, model="small", now=now))
    s = share_thought(vault, t)
    assert not t.path.exists() and s.path.parent == vault / "thoughts" / "2026" / "12"
    assert "private" not in s.meta and (vault / s.meta["audio"]).exists()
    assert s.meta["audio"].startswith("audio/")

def test_iter_thoughts_skips_malformed_files(vault, now):
    save_thought(vault, "good", now=now)
    d = vault / "thoughts" / "2026" / "12"
    (d / "empty.md").write_text("", encoding="utf-8")
    (d / "broken.md").write_text("---\nid: [unclosed\n---\n\nx", encoding="utf-8")
    assert [t.text for t in iter_thoughts(vault)] == ["good"]

def test_hindi_thought_round_trip(vault, now):
    text = "ड्रोन को पकड़ने वाला खेल"
    p = save_thought(vault, text, now=now)
    assert p.name.endswith("_idea.md")
    t = update_thought(load_thought(p), today=now.date(), status="started")
    assert load_thought(p).text == text and t.status == "started"
```

Plus the existing behaviours carried over from v0.2: `test_slugify`, `test_filename_collision_gets_suffix`, `test_voice_thought_records_raw_transcript_when_edited` (assertions as in the v0.2 manual test: `-2` suffix; `edited_after_transcription: true` and `raw_transcript` present).

- [ ] **Step 2:** Run `python -m pytest tests/test_vault.py -v`. Expected: FAIL, `vault` not importable.
- [ ] **Step 3: Implement `vault.py`.** Move the v0.2 save code across. Write every header with `yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)`; read with `yaml.safe_load`. New captures get `status: open`, `schema: 2`, and `private: true` when private. `update_thought` merges fields, sets `status_changed = today.isoformat()` when `status` is among them, bumps `schema` to 2, and writes through a `.tmp` file then `os.replace`. `iter_thoughts` logs and skips files whose load raises. `share_thought` moves the audio to `audio/YYYY/MM/` too and rewrites the `audio` field.
- [ ] **Step 4:** Remove the moved functions from `idea_capture.py`, import them from `vault`, and pass `private=self.private` in `CaptureApp.save` (the attribute arrives in Task 9; default it to `False` here).
- [ ] **Step 5:** Run `python -m pytest tests -v` and `python -m py_compile idea_capture.py`. Expected: all PASS, compiles.
- [ ] **Step 6:** Commit: `git commit -am "Move vault format to its own module; add schema 2"` (add new files first).

### Task 3: Check-in records

**Files:**
- Create: `checkins.py`, `tests/test_checkins.py`

**Interfaces:**
- Consumes: `vault.Thought`
- Produces:
  - `@dataclass Commitment: text: str; step: str; thought_id: str | None; set_on: date`
  - `@dataclass DailyRecord: for_date: date; answered_at: datetime; yesterday: dict | None; next: Commitment | None; decisions: list[dict]`
  - `@dataclass WeeklyRecord: week: str; for_date: date; answered_at: datetime; yesterday: dict | None; direction: str | None; next: Commitment | None; decisions: list[dict]`
  - `yesterday` dict keys: `commitment` (Commitment as dict), `result` (`"yes" | "partly" | "no"`), `note` (str), `idea_done` (bool)
  - decision dicts: `{"kind": "echo", "thought": id, "decision": "start" | "later" | "let_go"}`; `{"kind": "conflict", "new": id, "old": ref, "decision": "new" | "old" | "both" | "defer", "note": str}`; `{"kind": "stalled", "thought": id, "decision": "continue" | "done" | "let_go"}`
  - `iso_week(d: date) -> str` like `"2026-W51"`
  - `write_daily(root, rec: DailyRecord) -> Path` at `checkins/daily/YYYY/MM/YYYY-MM-DD.md` (overwrites: an on-demand redo replaces the day's record)
  - `load_daily(root, d: date) -> DailyRecord | None`
  - `write_weekly(root, rec: WeeklyRecord) -> Path` at `checkins/weekly/YYYY-Www.md`; `load_weekly(root, week: str) -> WeeklyRecord | None`
  - `is_done(root, kind: str, d: date) -> bool` (`kind` is `"daily"` or `"weekly"`)
  - `open_commitment(root, before: date) -> Commitment | None`: the `next` of the newest record, daily or weekly, with `for_date < before`
  - `last_direction_lines(root, n: int = 4, before: date | None = None) -> list[tuple[str, str]]`: `(week, line)` oldest first, skipping weeks with no line
  - `records_between(root, start: date, end: date) -> list[DailyRecord | WeeklyRecord]`, inclusive, by `for_date`
  - `deferred_conflicts(root, start: date, end: date) -> list[dict]`: conflict decisions `"defer"` in that range with no later non-defer decision on the same `(new, old)` pair

- [ ] **Step 1: Write the failing tests**, including:

```python
def test_daily_record_round_trip(vault, now):
    rec = DailyRecord(date(2026,12,15), now, None, Commitment("spike", "Run prompt X", "abc", date(2026,12,15)), [{"kind": "echo", "thought": "t1", "decision": "start"}])
    write_daily(vault, rec)
    assert load_daily(vault, date(2026,12,15)) == rec
    assert (vault / "checkins/daily/2026/12/2026-12-15.md").exists()

def test_open_commitment_uses_newest_earlier_record(vault, now):
    write_daily(vault, DailyRecord(date(2026,12,14), now, None, Commitment("a", "a", None, date(2026,12,14)), []))
    write_daily(vault, DailyRecord(date(2026,12,15), now, None, Commitment("b", "b", None, date(2026,12,15)), []))
    assert open_commitment(vault, before=date(2026,12,15)).text == "a"
    assert open_commitment(vault, before=date(2026,12,16)).text == "b"

def test_open_commitment_across_gap(vault, now):
    write_daily(vault, DailyRecord(date(2026,12,11), now, None, Commitment("friday", "f", None, date(2026,12,11)), []))
    assert open_commitment(vault, before=date(2026,12,22)).text == "friday"

def test_weekly_next_counts_as_commitment(vault, now):
    write_weekly(vault, WeeklyRecord("2026-W51", date(2026,12,20), now, None, "Focus on autonomy", Commitment("w", "w", None, date(2026,12,20)), []))
    assert open_commitment(vault, before=date(2026,12,21)).text == "w"

def test_last_direction_lines_keeps_last_four_oldest_first(vault, now): ...
    # write weeks W45..W51 with lines L45..L51 → assert [w for w, _ in result] == ["2026-W48", ..., "2026-W51"]

def test_deferred_conflict_resolved_later_is_not_returned(vault, now): ...
    # defer (n1, old1) on 14th, decide "new" on 15th → deferred_conflicts(...) == []
```

- [ ] **Step 2:** Run `python -m pytest tests/test_checkins.py -v`. Expected: FAIL, module missing.
- [ ] **Step 3: Implement `checkins.py`.** Records are YAML headers (dates as ISO strings) with a short human-readable body: the result line, the next one thing, one line per decision. Records never contain personal thought text or ids.
- [ ] **Step 4:** Run `python -m pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `git add checkins.py tests/test_checkins.py && git commit -m "Add daily and weekly check-in records"`

### Task 4: Scheduler

**Files:**
- Create: `scheduler.py`, `tests/test_scheduler.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Schedule: at: time = time(18, 0); daily_days: frozenset[int] = frozenset({0,1,2,3,4}); weekly_day: int = 6` (Monday = 0)
  - `schedule_from_config(cfg: dict) -> Schedule` reading `checkin_time` (`"18:00"`), `checkin_days` (`["mon","tue","wed","thu","fri"]`), `weekly_day` (`"sun"`); invalid values fall back to the defaults with a log line
  - `due_kind(now: datetime, sched: Schedule, done: Callable[[str, date], bool]) -> str | None`
  - `class Snooze: def can_snooze(self, kind: str, d: date) -> bool; def snooze(self, kind: str, now: datetime) -> bool; def is_snoozed(self, now: datetime) -> bool` (1 hour, once per kind per date)

- [ ] **Step 1: Write the failing tests:** `test_daily_due_after_1800_on_weekday` (Tue 18:00 → `"daily"`, 17:59 → `None`); `test_not_due_when_done`; `test_sunday_is_weekly_saturday_nothing`; `test_missed_checkin_still_due_later_same_day` (Tue 23:30, not done → `"daily"`); `test_not_due_next_morning` (Wed 09:00 → `None`); `test_snooze_once_per_day` (first `snooze` True, second False, `is_snoozed` True at +59 min and False at +61 min); `test_bad_config_falls_back` (`checkin_time: "25:99"` → `time(18,0)`).
- [ ] **Step 2:** Run `python -m pytest tests/test_scheduler.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `scheduler.py`.
- [ ] **Step 4:** Run `python -m pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `git add scheduler.py tests/test_scheduler.py && git commit -m "Add check-in scheduling and snooze"`

### Task 5: Echo index

**Files:**
- Create: `echoes.py`, `tests/test_echoes.py`
- Modify: `requirements.txt` (add `fastembed`)

**Interfaces:**
- Consumes: `vault.Thought`
- Produces:
  - `class PrivacyError(Exception)`; also the one imported by `advisor.py`
  - `class Embedder(Protocol): def embed(self, texts: list[str]) -> np.ndarray` (shape `(n, d)`, rows L2-normalised)
  - `class FastEmbedder` with `MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"`; loads lazily on first `embed`
  - `class EchoIndex(cache_path: Path, embedder: Embedder)` with `sync(thoughts: Iterable[Thought]) -> None`, `nearest(thought: Thought, k: int, before: date) -> list[tuple[str, float]]`, `echoes(thought: Thought, threshold: float, before: date) -> list[tuple[str, float]]` (`nearest` with `k=5`, then `>= threshold`)

- [ ] **Step 1: Write the failing tests** with a `FakeEmbedder` mapping known texts to fixed unit vectors:
  - `test_sync_rejects_private_thought`: raises `PrivacyError`.
  - `test_nearest_only_returns_earlier_days`: same-day thoughts excluded; results sorted by score, at most `k`.
  - `test_echoes_apply_threshold`: a 0.9 match returned, a 0.5 match not, at `threshold=0.75`.
  - `test_sync_embeds_only_new_or_changed`: the fake counts calls; a second `sync` with the same thoughts embeds nothing; changing one text re-embeds only that one.
  - `test_cache_survives_restart`: new `EchoIndex` on the same `cache_path` answers `nearest` without calling `embed` for known ids.
  - `test_multilingual_model_matches_across_languages`, marked `@pytest.mark.slow` and skipped unless `RUN_SLOW=1`: with `FastEmbedder`, "I want to learn Dutch" is closer to "मुझे डच सीखनी है" and to "Ik wil Nederlands leren" than to "Fix the drone battery mount", for each pair.
- [ ] **Step 2:** Run `python -m pytest tests/test_echoes.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `echoes.py`. Cache as `.npz` holding ids, text hashes (sha1), days (ISO strings) and vectors; similarity is the dot product of normalised vectors. Ids missing from the latest `sync` are dropped.
- [ ] **Step 4:** Run `python -m pytest tests -v`. Expected: PASS (slow test skipped).
- [ ] **Step 5:** Commit: `git add echoes.py tests/test_echoes.py requirements.txt && git commit -m "Add multilingual echo index"`

### Task 6: Advisor (Claude calls)

**Files:**
- Create: `advisor.py`, `tests/test_advisor.py`
- Modify: `requirements.txt` (add `anthropic`)

**Interfaces:**
- Consumes: `vault.Thought`, `echoes.PrivacyError`
- Produces:
  - `@dataclass Conflict: new_id: str; other_ref: str; other_text: str; advice: str`. `other_ref` is `"thought:<id>"`, `"commitment"` or `"week:<YYYY-Www>"`.
  - `build_step_prompt(step: str, linked: Thought | None, echoes: list[Thought]) -> str`
  - `build_conflict_payload(today: list[Thought], neighbours: dict[str, list[Thought]], directions: list[tuple[str, str]]) -> dict` with keys `today` (`[{"id","text"}]`), `earlier` (`[{"ref","text"}]`, deduplicated), at most 5 neighbours per today thought
  - `build_weekly_payload(thoughts: list[Thought], records: list, direction_lines: list[tuple[str, str]]) -> dict`; when `len(thoughts) > 50`, each text is cut to its first line
  - `class Advisor(api_key: str | None, daily_model: str = "claude-haiku-5-5", weekly_model: str = "claude-sonnet-5-5", client=None)` with `available: bool`, `concretize(step, linked, echoes) -> str | None`, `find_conflicts(today, neighbours, directions) -> list[Conflict]`, `direction_line(thoughts, records, direction_lines) -> str | None`

- [ ] **Step 1: Write the failing tests** with a fake client whose `messages.create(**kw)` records `kw` and returns an object with `.content[0].text`:
  - `test_every_method_rejects_private_thoughts`: each of the three methods raises `PrivacyError` when any thought passed in is private, and the fake client is never called.
  - `test_conflict_payload_limits_neighbours_to_five`.
  - `test_weekly_payload_first_lines_above_50`: 51 two-line thoughts → every text has no newline; 50 → texts unchanged.
  - `test_find_conflicts_parses_json_and_drops_unknown_refs`: response `{"conflicts":[{"new_id":"n1","other_ref":"thought:o1","advice":"Lean new"},{"new_id":"n1","other_ref":"thought:zzz","advice":"x"}]}` → one `Conflict`.
  - `test_advisor_degrades_on_bad_response`: client raising an exception, or returning `"not json"`, gives `None`, `[]`, `None`.
  - `test_unavailable_without_key`: `Advisor(None).available is False` and methods return `None`/`[]` without a client.
  - `test_models_per_call`: daily calls use `claude-haiku-5-5`, the weekly call `claude-sonnet-5-5`.
- [ ] **Step 2:** Run `python -m pytest tests/test_advisor.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `advisor.py`.** Calls go through `client.messages.create(model=..., max_tokens=..., system=SYSTEM, messages=[...])`; the real client is `anthropic.Anthropic(api_key=...)` created lazily. `max_tokens`: 300 for `concretize`, 800 for `find_conflicts`, 120 for `direction_line`. Conflicts are requested as JSON only. Exact system prompt:

```text
You help one person act on their own ideas. Be plain and direct. No praise, no encouragement, no motivational language, no counting of ideas. Keep answers short.
```

  Task instructions per call: `concretize` asks for one concrete first action doable in under 30 minutes, as a ready-to-run prompt or a specific task, in at most 4 lines; `find_conflicts` asks which today thoughts point the opposite way from an earlier item, and for each, one or two sentences on which way to lean and why or how both could hold, returning only the JSON shape above; `direction_line` asks for one sentence on whether this week's ideas feed the recent direction or pull in new ones.
- [ ] **Step 4:** Run `python -m pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `git add advisor.py tests/test_advisor.py requirements.txt && git commit -m "Add Claude advisor with privacy guard"`

### Task 7: Check-in planning and applying

**Files:**
- Create: `checkin_flow.py`, `tests/test_checkin_flow.py`

**Interfaces:**
- Consumes: everything from Tasks 2 to 6
- Produces:
  - `@dataclass EchoItem: thought: Thought; matches: list[tuple[Thought, float]]; let_go_dates: dict[str, str]` (match id → `status_changed` for matches that are `let_go`)
  - `@dataclass DailyPlan: for_date: date; commitment: Commitment | None; candidates: list[Thought]; echoes: list[EchoItem]; conflicts: list[Conflict]; personal: list[Thought]; existing: DailyRecord | None`
  - `@dataclass WeeklyPlan: week: str; for_date: date; commitment: Commitment | None; direction: str | None; candidates: list[Thought]; circling: list[EchoItem]; stalled: list[Thought]; deferred: list[Conflict]; personal: list[Thought]; existing: WeeklyRecord | None`
  - `@dataclass Answers: result: str | None = None; note: str = ""; idea_done: bool = False; next_text: str = ""; next_step: str = ""; next_thought_id: str | None = None; echo: dict[str, str] = field(default_factory=dict); conflict: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict); stalled: dict[str, str] = field(default_factory=dict); personal: dict[str, str] = field(default_factory=dict)`
  - `prepare_daily(root, today: date, index: EchoIndex, advisor: Advisor, threshold: float) -> DailyPlan`
  - `prepare_weekly(root, today: date, index: EchoIndex, advisor: Advisor, threshold: float) -> WeeklyPlan`
  - `concrete_step(advisor: Advisor, root, text: str, thought_id: str | None) -> str` (falls back to `text`)
  - `apply_daily(root, plan: DailyPlan, answers: Answers, now: datetime) -> DailyRecord`
  - `apply_weekly(root, plan: WeeklyPlan, answers: Answers, now: datetime) -> WeeklyRecord`

`prepare_daily` rules: `commitment = open_commitment(root, before=today)`. Today's shared thoughts are those with `day == today`; `index.sync(iter_thoughts(root))` first. An `EchoItem` exists for each today thought with at least one echo. Conflicts: directions are started thoughts (`thought:<id>`), the open commitment (`commitment`) and `last_direction_lines(root, 4, before=today)` (`week:<w>`); neighbours are `index.nearest(t, 5, before=today)`; call `advisor.find_conflicts` only when there are today thoughts. `candidates` = started thoughts. `personal` = personal thoughts with `day == today`. `existing = load_daily(root, today)`.

`prepare_weekly` rules: the week is the ISO week ending on `today`. `circling` = shared thoughts referenced in `echo_of` by two or more thoughts created this week. `stalled` per Global Constraints. `deferred` from `deferred_conflicts` over the week, as `Conflict`s with empty advice. `personal` = all personal thoughts with status `open`. `direction` from `advisor.direction_line` over this week's shared thoughts, the week's records and the last 4 direction lines.

`apply_*` effects, in this order:
1. `result == "yes"` and `idea_done` and the commitment has a `thought_id` → that thought `done`.
2. Echo answers: `start` → `started`, `later` → no change, `let_go` → `let_go`. Every shown today thought gets `echo_of` = its match ids.
3. Conflict answers, keyed `(new_id, other_ref)`: `new` → when `other_ref` is a thought, it becomes `let_go` and the new thought gets `supersedes` and `conflicts_with` += that id; `old` → new thought `let_go`, `conflicts_with` += id; `both` → `conflicts_with` += id and `conflict_note` = the note; `defer` → record only.
4. Stalled answers: `continue` → `update_thought(..., status="started")` (refreshes `status_changed`), `done`, `let_go`.
5. Personal answers: `keep` → nothing, `share` → `share_thought`, `let_go` → status `let_go`. None of these go into the record.
6. `next_thought_id` naming an `open` thought → `started`.
7. Write the record with `next = Commitment(next_text, next_step or next_text, next_thought_id, plan.for_date)` when `next_text` is set; decisions listed for echo, conflict and stalled answers only.

- [ ] **Step 1: Write the failing tests** with a fake index (fixed neighbours) and fake advisor:
  - `test_prepare_daily_on_empty_vault`: no exceptions; `commitment is None`, all lists empty, `existing is None`.
  - `test_prepare_daily_lists_only_echoing_today_thoughts`.
  - `test_prepare_daily_never_passes_personal_to_index_or_advisor`: a personal thought saved today; the fakes record every thought they receive; none is private; it appears in `plan.personal`.
  - `test_apply_conflict_new_supersedes_old`: `old` → `let_go`; new has `supersedes == [old.id]`.
  - `test_apply_personal_decisions_not_in_record`: share one, let go another; record text contains neither id nor text; shared one now under `thoughts/`.
  - `test_apply_idea_done_marks_linked_thought`.
  - `test_redo_same_day_overwrites_record`: applying twice for one date leaves one file, with the second answers.
  - `test_prepare_weekly_finds_stalled_and_circling` (a started thought with `status_changed` 20 days ago is stalled; one 10 days ago is not).
- [ ] **Step 2:** Run `python -m pytest tests/test_checkin_flow.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `checkin_flow.py`.
- [ ] **Step 4:** Run `python -m pytest tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `git add checkin_flow.py tests/test_checkin_flow.py && git commit -m "Plan and apply daily and weekly check-ins"`

### Task 8: Check-in window

**Files:**
- Create: `checkin_window.py`, `tests/manual_checklist.md`

**Interfaces:**
- Consumes: `DailyPlan`, `WeeklyPlan`, `Answers`, `concrete_step` (Task 7)
- Produces: `class CheckinWindow(master: tk.Tk, plan: DailyPlan | WeeklyPlan, *, forced: bool, can_snooze: bool, on_done: Callable[[Answers], None], on_snooze: Callable[[], None], make_step: Callable[[str, str | None], str])`. `make_step` is called from a worker thread; results return to Tk through `after`.

Screens, one at a time, each skipped when it has nothing to show: (weekly) direction line, read-only; yesterday's one thing (yes, partly, no, a note, and "the idea itself is done" when linked); (weekly) stalled starts; echoes and conflicts, each conflict with the earlier side and Claude's advice; next one thing (pick from candidates or type, then "Make it concrete" shows the step in an editable box); personal thoughts (keep, share, let go), last. A small "Personal" label marks that screen.

Forced behaviour: `forced=True` → topmost, the close button and Escape do nothing except show "Answer to close", and the Snooze button shows only when `can_snooze`. `forced=False` (on demand) → closes normally without saving. When `plan.existing` is set, the screens start filled with its answers.

- [ ] **Step 1:** Write `tests/manual_checklist.md`: one line per behaviour above, plus Review Focus items 2 and 3 as seen on screen.
- [ ] **Step 2:** Implement `checkin_window.py`, keeping the look of the capture popup (same colours and Segoe UI fonts).
- [ ] **Step 3:** Run `python -m py_compile checkin_window.py`. Expected: no output.
- [ ] **Step 4:** Commit: `git add checkin_window.py tests/manual_checklist.md && git commit -m "Add check-in window"`

### Task 9: Wire it into the app

**Files:**
- Modify: `idea_capture.py`, `README.md`, `requirements.txt`, `tests/manual_checklist.md`

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1: Settings.** Add to `DEFAULT_CONFIG`: `"checkin_time": "18:00"`, `"checkin_days": ["mon","tue","wed","thu","fri"]`, `"weekly_day": "sun"`, `"checkin_hotkey": "win+alt+c"`, `"anthropic_api_key": ""`, `"daily_model": "claude-haiku-5-5"`, `"weekly_model": "claude-sonnet-5-5"`, `"echo_threshold": 0.75`. `APP_VERSION = "0.3.0"`.
- [ ] **Step 2: Personal toggle.** `CaptureApp.private: bool`; Ctrl+P toggles it and shows "Personal: not shared with Claude" next to the title; it resets to `False` after each save; `save` passes `private=self.private`.
- [ ] **Step 3: Hotkeys.** Change `hotkey_loop` to take `bindings: list[tuple[int, int, Callable[[], None]]]`, registering ids 1, 2, … in one thread; the capture hotkey and `checkin_hotkey` both go through it; a failed registration reports which hotkey through the existing error event.
- [ ] **Step 4: Tray.** Add "Check in now" above "Open vault folder", posting the `checkin_now` event.
- [ ] **Step 5: Scheduler tick.** Every 30 s on the Tk loop: if no check-in window is open and `due_kind(...)` returns a kind and `Snooze.is_snoozed(now)` is False, start that check-in forced. `checkin_now` starts the kind for today (weekly on the weekly day, otherwise daily) unforced. Preparation runs in a worker thread with a fresh `EchoIndex(APP_DIR / "echo_index.npz", FastEmbedder())` and `Advisor(key, ...)`; a "Preparing your check-in…" status shows meanwhile; the plan returns through the events queue. On done, `apply_*` runs and the window closes; the embedder is released afterwards.
- [ ] **Step 6:** `requirements.txt` final list: `numpy`, `sounddevice`, `faster-whisper`, `pystray`, `pillow`, `pyyaml`, `fastembed`, `anthropic`.
- [ ] **Step 7:** README: the check-in, the personal toggle, the new settings, where to paste the API key, that personal thoughts never reach Claude but do sync to OneDrive.
- [ ] **Step 8:** Add the wiring to `tests/manual_checklist.md`: 18:00 forced open; snooze once; missed check-in opens at next start; Win+Alt+C and tray item; Ctrl+P; Saturday quiet; Sunday weekly.
- [ ] **Step 9:** Run `python -m pytest tests -v` and `python -m py_compile idea_capture.py checkin_window.py`. Expected: PASS, no output.
- [ ] **Step 10:** On the Windows PC: run `install.bat`, then go through `tests/manual_checklist.md`, then run `RUN_SLOW=1 .venv\Scripts\python -m pytest tests/test_echoes.py -k multilingual`. Expected: every item ticked; slow test PASS.
- [ ] **Step 11:** Commit: `git commit -am "Wire check-ins into Idea Capture 0.3"`
