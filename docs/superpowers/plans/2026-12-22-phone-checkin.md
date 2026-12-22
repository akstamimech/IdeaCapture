# Idea Capture on the Phone, with Check-ins: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Android app gains the full daily check-in and Sunday review, running the laptop's own Python check-in code on the phone against a synced copy of the OneDrive vault, with one check-in per day across both devices.

**Architecture:** Python modules from the repo root are bundled into the APK with Chaquopy and driven through one new module, `phone_bridge.py` (JSON in, JSON out). Kotlin owns the screens, reminders, the vault copy and its sync with OneDrive through Microsoft Graph. The laptop publishes its effective settings and echo index into the vault's new `.app/` folder and learns to handle phone records and OneDrive conflict copies.

**Tech Stack:** Python 3.12 (desktop, pytest, Tk); Kotlin, Android Views, Chaquopy, Microsoft Graph (device-code sign-in), JobScheduler/AlarmManager; GitHub Actions builds; adb over USB for installs and logs.

**Spec:** `docs/superpowers/specs/2026-12-22-phone-checkin-design.md`

## Global Constraints

- Read `AGENTS.md` and `PRINCIPLES.md` first. No change may weaken a principle (forced laptop check-in, one snooze of one hour, exactly one next thing, echoes and conflicts get decisions, personal thoughts never reach Claude/an index/a log, no praise/streaks/counts).
- The check-in rules exist once: the Python at the repo root. Nothing under `android/` re-implements card selection, urgency, Later, conflicts or the personal filter.
- Python files are copied into the APK at build time from the repo root; never commit a second copy under `android/`.
- Phone Python packages: `pyyaml` and `numpy` only. No `anthropic` SDK on the phone.
- Vault format stays backward compatible. New: `.app/schedule.json`, `.app/echo_index.npz`, `.app/conflicts/`, thought field `echo_checked`, record field `device`, daily record field `held_asked`.
- The Claude API key and OneDrive tokens never go into the vault, logs, GitHub or Android backups.
- Logs (laptop file, Android log tag `IdeaCapture`) never contain thought text or personal file names.
- App keeps `minSdk 29`; owner's phone is Android 17 (SDK 37), arm64.
- Phone has no snooze and no screen that changes check-in time, days, weekly day, thresholds or models.
- Phone copy of the vault excludes `audio/` and `personal/audio/`.
- Desktop tests: `.venv\Scripts\python -m pytest tests -q` on the laptop (Tk tests run on the Windows desktop); CI runs them under xvfb. Never skip or delete a failing test.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Push to GitHub, add repo secrets and install on the phone only with the owner's go-ahead at that point.

## Review Focus

1. **The phone answers while the laptop's forced window is open, or both answer within OneDrive's sync delay:** exactly one record survives in `checkins/`, the laptop window closes only when a real record exists, and nothing the owner decided is silently lost (Task 6, Task 10).
2. **The phone is offline for days, then reconnects after the laptop answered those days:** queued phone records for days that already have one are not applied, the vault copy is put back, and the owner is told once (Task 10).
3. **Python fails on the phone (import error, corrupt thought file, Claude timeout):** the check-in shows "Couldn't prepare the check-in" and retries; it never crashes and never counts as done (Task 7, Task 10).
4. **A personal thought is in the vault on the phone:** it shows in the check-in, but never reaches the Claude client, the echo index or the Android log (Task 1, Task 7).
5. **The OneDrive sign-in token expires or the client ID is missing:** capture still saves to the outbox, the check-in runs from the last copy, and Settings says what to do (Task 9, Task 12).

---

## File Structure

| File | Responsibility |
|---|---|
| `claude_http.py` (new) | Tiny Claude Messages client on the standard library, same `messages.create` shape as the SDK |
| `app_files.py` (new) | Read/write `.app/schedule.json`, publish `.app/echo_index.npz` |
| `echoes.py` (modify) | `PublishedIndex`: read-only index from published vectors |
| `checkin_flow.py` (modify) | `echo_checked` catch-up, `DailyPlan.unchecked`, `DailyPlan.held_changes` |
| `checkins.py` (modify) | `device`, `held_asked` fields; ignore conflict-copy records |
| `vault.py` (modify) | `fold_conflict_copies` |
| `idea_capture.py`, `checkin_window.py` (modify) | Laptop wiring: publish `.app/`, close on phone record, held changes after phone review |
| `phone_bridge.py` (new) | The only Python the phone calls |
| `tests/test_claude_http.py`, `tests/test_app_files.py`, `tests/test_phone_bridge.py` (new) | Desktop tests for the above |
| `android/app/build.gradle.kts`, `android/build.gradle.kts`, `android/settings.gradle.kts` (modify) | Chaquopy, Python copy step |
| `android/app/src/main/java/app/ideacapture/Bridge.kt` (new) | Calls `phone_bridge` on a background thread |
| `.../SelfTestActivity.kt` (new) | Runs the bridge on a bundled sample vault, logs `SelfTest OK`/`FAIL` |
| `.../FrontMatter.kt` (new) | Parse/serialize YAML front matter by top-level key; field-edit merge |
| `.../VaultMirror.kt` (new) | Vault copy in app storage, delta sync down, change tracking |
| `.../Outbox.kt`, `Uploads.kt`, `OneDrive.kt`, `GraphPaths.kt` (modify) | Any changed file, conditional uploads, deletes, delta, download |
| `.../CheckinActivity.kt` (new) | Preparing, the screens, applying, record-first upload |
| `.../CheckinScreens.kt` (new) | Builds each screen's views from the JSON plan |
| `.../Reminders.kt` (new) | Next reminder time, alarms, notification, hourly repost, boot |
| `.../ClaudeKey.kt` (new) | Encrypted storage of the API key |
| `.../SettingsActivity.kt`, `AndroidManifest.xml`, `res/values/strings.xml` (modify) | Setup flow, key, permissions |
| `.github/workflows/android.yml` (modify) | Python copy + sample vault for the self-test, fail on CI desktop tests |

---

### Task 0: Make the desktop tests pass on GitHub again

CI fails `test_every_screen_fits_at_150_percent[daily]` (cards screen 739 px > 720), its `[weekly]` steady-width check (one screen 926 px vs 905) and `test_long_card_fits_at_150_percent`; they pass on the laptop. GitHub's fonts are larger.

**Files:** Modify: `checkin_window.py`, `tests/test_checkin_window.py` (only if a test asserts the wrong thing).

- [ ] **Step 1:** Reproduce with the CI log of run `51027292049` (`gh run view 51027292049 --log-failed`) and, if needed, a CI run that uploads `tools/screenshots.py` output as an artifact. Identify which weekly screen is wider and why the cards screen is taller.
- [ ] **Step 2:** Fix in the window, not the limits: the window's width is fixed for the whole check-in at the widest screen's requested width (no per-screen growth), and the card scroll area's height is reduced so the cards screen fits 720 px at 150% with GitHub's fonts. The 720 px and steady-width assertions stay.
- [ ] **Step 3:** Run `.venv\Scripts\python -m pytest tests -q` → all pass; push only with the owner's go-ahead, then confirm `desktop-tests` is green on GitHub.
- [ ] **Step 4:** Commit: `Check-in window: steady width and fits 150% with larger fonts`.

### Task 1: Built-in Claude client

**Files:** Create: `claude_http.py`, `tests/test_claude_http.py`.

**Interfaces:**
- Produces: `class HttpClient(api_key: str, timeout: float = 30, opener=urllib.request.urlopen)` with attribute `messages` whose `create(model: str, max_tokens: int, system: str, messages: list[dict], timeout: float | None = None)` returns an object with `.content: list` of blocks having `.text: str`. POST `https://api.anthropic.com/v1/messages`, headers `x-api-key`, `anthropic-version: 2023-06-01`, `content-type: application/json`. Raises on non-2xx (Advisor already turns exceptions into `None`). One retry on 429/5xx/timeout, like the SDK's `max_retries=1`.

- [ ] **Step 1: Write the failing tests** in `tests/test_claude_http.py`:
  - `test_create_posts_messages_request`: fake opener captures the request; assert URL, the three headers, JSON body `{"model", "max_tokens", "system", "messages"}`, and that `reply.content[0].text == "hi"` from a fake body `{"content":[{"type":"text","text":"hi"}]}`.
  - `test_timeout_argument_is_used`: `create(..., timeout=120)` passes 120 to the opener; default is the constructor's 30.
  - `test_retries_once_then_raises`: opener raises `HTTPError(503)` twice → exactly 2 calls, raises.
  - `test_advisor_with_http_client_refuses_personal`: `Advisor("k", client=HttpClient("k", opener=fake)).read_notes([personal_thought], ...)` raises `PrivacyError` and the opener is never called.
  - `test_key_never_logged`: with `caplog` at DEBUG, a failing call logs nothing containing the key.
- [ ] **Step 2:** Run `.venv\Scripts\python -m pytest tests/test_claude_http.py -q` → FAIL (module missing).
- [ ] **Step 3:** Implement `claude_http.py` with `urllib.request` and `json` only.
- [ ] **Step 4:** Run the file's tests, then the full suite → PASS.
- [ ] **Step 5:** Commit: `Built-in Claude client for the phone`.

### Task 2: `.app/` settings and echo index, and the read-only index

**Files:** Create: `app_files.py`, `tests/test_app_files.py`. Modify: `echoes.py`, `tests/test_echoes.py`, `vault.py` (`VAULT_README`).

**Interfaces:**
- Produces in `app_files.py`:
  - `SETTING_KEYS = ("checkin_time", "checkin_days", "weekly_day", "echo_threshold", "daily_model", "weekly_model", "read_model")`
  - `DEFAULTS` = the laptop's shipped defaults for those keys (from `idea_capture.DEFAULT_CONFIG`; `18:00`, `mon`–`fri`, `sun`, `0.75`, and the three model names).
  - `write_settings(root: Path, cfg: dict) -> bool` — writes `.app/schedule.json` with only `SETTING_KEYS` (plus `"written": ISO time`) atomically via `vault.write_atomic`; returns `False` without writing if the content (ignoring `written`) is unchanged.
  - `read_settings(root: Path) -> dict` — `DEFAULTS` overlaid with the file's known keys; unreadable or missing file → `DEFAULTS` (logged without contents).
  - `publish_echo_index(root: Path, src: Path) -> None` — copies `src` to `.app/echo_index.npz` atomically if it differs.
- Produces in `echoes.py`: `class PublishedIndex(path: Path)` with `known(thought) -> bool` (id present and stored hash equals `_hash(thought.text)`), `sync(thoughts) -> None` (no-op), `nearest(thought, k, before)` and `echoes(thought, threshold, before)` — same results as `EchoIndex` for known thoughts, `[]` for unknown. Also `SafeIndex.known(thought) -> bool` delegating to the wrapped index if it has `known`, else `True`.

- [ ] **Step 1: Write the failing tests:**
  - `test_write_settings_only_setting_keys` (cfg containing `anthropic_api_key` → key absent from the file), `test_write_settings_unchanged_returns_false`, `test_read_settings_defaults_when_missing_or_corrupt`, `test_read_settings_overlays_known_keys_only`, `test_publish_echo_index_copies_atomically`.
  - In `tests/test_echoes.py`: `test_published_index_matches_full_index_for_known` (build an `EchoIndex` with the fake embedder used there, save, open as `PublishedIndex`, compare `echoes`/`nearest`), `test_published_index_unknown_thought_has_no_matches_and_known_false` (new id, and an existing id with edited text), `test_safe_index_over_published_refuses_personal`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; add `.app/` to `VAULT_README` (what each file is, that it's written by the laptop, safe to delete).
- [ ] **Step 4:** Run the suite → PASS.
- [ ] **Step 5:** Commit: `Vault .app folder: shared settings and echo index`.

### Task 3: Echo catch-up for notes the phone checked

**Files:** Modify: `checkin_flow.py`, `tests/test_checkin_flow.py`.

**Interfaces:**
- Consumes: `SafeIndex.known` (Task 2).
- Produces: `DailyPlan.unchecked: list[str]` (ids of `plan.new` whose echo check couldn't run: `not index.known(t)`). `apply_daily` sets `echo_checked=False` on those and `echo_checked=True` on any thought it echo-checked that had `echo_checked: false`.
- `prepare_daily` calls `getattr(index, "known", lambda t: True)(t)`, so existing fake indexes in the tests keep working.
- Rule in `prepare_daily`: thoughts with `meta.get("echo_checked") is False` are echo-checked even if `checked_on` is set and outside `NEW_WINDOW`, when `index.known(t)`. Those with matches join `echoes`, count as new for card selection (they get a card, ahead of plain new notes like other echoing notes) and get `echo_of` through `_apply_echoes`/`_apply_cards` as today. Those without matches get no card. Both are marked `echo_checked=True` on apply.

- [ ] **Step 1: Write the failing tests:**
  - `test_unknown_new_notes_marked_echo_unchecked` (index whose `known` is false for one note → after `apply_daily`, that file has `echo_checked: false`, the other doesn't have the field).
  - `test_laptop_catches_up_echo_unchecked_note` (note checked 10 days ago with `echo_checked: false` that echoes an earlier note → `prepare_daily` gives it a card with the earlier note in `related`; after apply it has `echo_of` and `echo_checked: true`).
  - `test_echo_unchecked_without_match_gets_no_card_and_is_cleared`.
  - `test_weekly_circling_sees_caught_up_echo` (two caught-up echoes of the same idea this week → it's in `prepare_weekly(...).circling`).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the suite → PASS.
- [ ] **Step 5:** Commit: `Echo check catches up on notes the phone checked`.

### Task 4: Records from two devices and OneDrive conflict copies

**Files:** Modify: `checkins.py`, `vault.py`, `tests/test_checkins.py`, `tests/test_vault.py`.

**Interfaces:**
- Produces in `checkins.py`: `DailyRecord.device: str = "laptop"`, `DailyRecord.held_asked: str | None = None` (ISO week), `WeeklyRecord.device: str = "laptop"`; written to and read from front matter (missing → `"laptop"`/`None`). Record loading (`load_daily`, `load_weekly`, `_all_records`, `is_done`) only accepts files named exactly `YYYY-MM-DD.md` / `YYYY-Www.md`. New `conflict_copies(root: Path, d: date) -> list[Path]` returns other files in that day's folder whose name starts with `d.isoformat()`.
- Produces in `vault.py`: `fold_conflict_copies(root: Path) -> int` — for every thought id with more than one file (shared and personal separately): union of front-matter fields, the newer file (by file modification time) wins on differing values and for the body; writes the result to the file with the canonical name (the one without a device suffix, else the oldest), moves the others to `.app/conflicts/<same relative path>`; returns how many were folded. Logs counts only. (The laptop has no common starting version, so "changed on one side only" reduces to: a field present on one side only is kept; differing values take the newer file.)

- [ ] **Step 1: Write the failing tests:**
  - `test_record_device_and_held_asked_round_trip`, `test_old_record_without_device_reads_as_laptop`.
  - `test_conflict_copy_of_record_is_ignored` (`2026-12-22.md` and `2026-12-22-DESKTOP-ABC.md` → `load_daily` reads the first; `conflict_copies` returns the second).
  - `test_fold_conflict_copies_merges_fields_newer_wins` (copy A has `later_until`, copy B newer has `status: done` → result has both, `status: done`; copy moved under `.app/conflicts/`; `iter_thoughts` yields one thought).
  - `test_fold_conflict_copies_personal_stays_personal_and_logs_no_words`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the suite → PASS.
- [ ] **Step 5:** Commit: `Records name their device; fold OneDrive conflict copies`.

### Task 5: Held settings changes after a phone review

**Files:** Modify: `checkin_flow.py`, `checkin_window.py`, `tests/test_checkin_flow.py`, `tests/test_checkin_window.py`.

**Interfaces:**
- Consumes: `WeeklyRecord.device`, `DailyRecord.held_asked` (Task 4).
- Produces: `DailyPlan.held_changes: list[tuple[str, str, str]] = []` and `DailyPlan.held_week: str | None = None`; `needs_held_changes(root: Path, today: date) -> str | None` in `checkin_flow.py` returns the ISO week of the latest weekly record if it was made on the phone, is from this week or last week, and no daily record since it has `held_asked` equal to that week; else `None`. `apply_daily` writes `held_asked=plan.held_week` when `plan.held_changes` was shown. The daily window shows the existing `"changes"` screen (same options and wording) when `plan.held_changes` is non-empty, placed where the weekly review puts it (after cards).

- [ ] **Step 1: Write the failing tests:** `test_needs_held_changes_after_phone_review`, `test_no_held_changes_after_laptop_review`, `test_held_changes_asked_once` (after one daily record with `held_asked`, returns `None`), and in the window tests `test_daily_shows_changes_screen_when_held_changes`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the suite → PASS.
- [ ] **Step 5:** Commit: `Ask held settings changes after a review done on the phone`.

### Task 6: Laptop wiring

**Files:** Modify: `idea_capture.py`, `tests/test_app_checkin.py`.

**Interfaces:**
- Consumes: `write_settings`, `publish_echo_index` (Task 2); `fold_conflict_copies`, `conflict_copies` (Task 4); `needs_held_changes` (Task 5).

Behaviour:
- At start and after `apply_change_decisions`, call `write_settings(self.vault, self.cfg)`.
- In `_prepare_worker`, call `fold_conflict_copies(self.vault)` before preparing, and `publish_echo_index(self.vault, APP_DIR / "echo_index.npz")` after preparing. For daily plans, if `needs_held_changes` returns a week, fill `plan.held_changes` from `self.guard.pending()` and `plan.held_week`; in `on_done`, call `apply_change_decisions(answers.changes, <that week's weekly record for_date>)`.
- In `tick`, while a check-in window is open and the window hasn't saved, if `is_done(self.vault, kind, today)` becomes true, destroy the window and show status "Done on your phone today."
- After any daily `apply`, if `conflict_copies(self.vault, today)` is non-empty and the canonical record's `device == "phone"`, show status once: "Two check-ins were saved today; the one from your phone was kept." and move the copies to `.app/conflicts/`.

- [ ] **Step 1: Write the failing tests:** `test_settings_published_at_start_without_key`, `test_window_closes_when_phone_record_arrives` (write a record with `device: phone` while the forced window is open, pump `tick` → window gone, status text as above), `test_window_does_not_close_without_record`, `test_held_changes_in_daily_after_phone_review_counted_for_that_week` (guard confirmation date equals the phone review's date).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the suite → PASS.
- [ ] **Step 5:** Commit: `Laptop: publish settings and echoes, respect phone check-ins`.

### Task 7: `phone_bridge.py`

**Files:** Create: `phone_bridge.py`, `tests/test_phone_bridge.py`, `tests/samples/vault/` (small sample vault: 6 shared thoughts incl. one echo pair and one conflict, 1 personal, 2 daily records, 1 weekly record; no real data).

**Interfaces:**
- Consumes: `HttpClient` (Task 1), `read_settings`, `PublishedIndex`, `SafeIndex` (Task 2), `DailyPlan.unchecked` (Task 3), `device` (Task 4).
- Produces (all take/return `str` JSON; never raise to Kotlin — errors return `{"ok": false, "error": "<short reason, no thought text>"}` and are logged):
  - `prepare(kind: str, vault_dir: str, today: str, api_key: str) -> str` → `{"ok": true, "plan_id": str, "kind": "daily"|"weekly", "screens": [names in laptop order, minus "changes"], "plan": {...}}`. Thoughts serialize as `{"id","text","created","status","personal"}`; cards as `{"thought","urgency","reason","take","related":[{"thought","why"}],"conflicts":[{"new_id","other_ref","other_text","advice"}],"together":[thought],"together_why"}`; plus `brief`, `commitment` (`{"text","step","thought_id"}` or null), `commitment_thought`, `personal`, `existing` (record summary or null), weekly `direction`, `stalled`, `circling`, `deferred`, `unshown`. Option lists and titles come from `checkin_window` constants (`TITLES`, `CARD_OPTIONS`, …) under `"labels"`, so wording exists once. `held_changes` always `[]`.
  - `apply(plan_id: str, answers_json: str, now: str) -> str` → `{"ok": true, "record_path": "checkins/daily/…", "changed": [relative paths written or moved, from a before/after snapshot of the vault dir], "deleted": [relative paths]}`. Answers JSON mirrors `Answers`; `conflict` keys are `"new_id|other_ref"`. Records get `device="phone"`. `changes` answers are ignored.
  - `concrete_step(plan_id: str, text: str, thought_id: str | None) -> str` → `{"ok": true, "step": str}`.
  - `is_done(kind: str, vault_dir: str, today: str) -> str` → `{"ok": true, "done": bool}`.
  - `settings(vault_dir: str) -> str` → `read_settings` as JSON.
- Index: `SafeIndex(PublishedIndex(<vault>/.app/echo_index.npz))`. Advisor: `Advisor(api_key or None, settings models, client=HttpClient(api_key) if api_key else None, read_model=...)`. Plans are kept in a module dict by `plan_id` (uuid4), at most 4, oldest dropped.

- [ ] **Step 1: Write the failing tests** (copy the sample vault to `tmp_path` in each):
  - `test_prepare_daily_returns_screens_and_cards` (screens start with `"yesterday"` when no key; cards present; no `"changes"`).
  - `test_prepare_with_fake_claude_has_brief` (monkeypatch `claude_http.urllib.request.urlopen` to return a valid `read_notes` reply).
  - `test_personal_text_never_sent` (capture every request body sent by the fake opener; the personal thought's text and id never appear; personal thought appears in `plan.personal`).
  - `test_apply_daily_writes_phone_record_and_lists_changes` (`device: phone` in the record; `changed` includes the record and every thought file whose fields changed; personal "share" answer → old path in `deleted`, new path in `changed`).
  - `test_apply_marks_unknown_notes_echo_unchecked` (no published index → every new note gets `echo_checked: false`).
  - `test_prepare_error_is_json_not_exception` (vault dir missing → `{"ok": false}`; the error string contains no thought text).
  - `test_weekly_has_no_changes_screen_and_ignores_change_answers`.
  - `test_labels_match_window_constants`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement `phone_bridge.py`. It must import without `tkinter`: move the label constants from `checkin_window.py` into a new `checkin_labels.py` that both import.
- [ ] **Step 4:** Run the suite → PASS.
- [ ] **Step 5:** Commit: `Phone bridge: JSON check-in for the Android app`.

### Task 8: Python inside the APK, signing, and the self-test (spike)

**Files:** Modify: `android/build.gradle.kts`, `android/settings.gradle.kts`, `android/app/build.gradle.kts`, `.github/workflows/android.yml`, `android/app/src/main/AndroidManifest.xml`. Create: `android/app/src/main/java/app/ideacapture/Bridge.kt`, `SelfTestActivity.kt`.

**Interfaces:**
- Produces: `object Bridge { fun prepare(ctx, kind: String, today: LocalDate, apiKey: String?): JSONObject; fun apply(ctx, planId: String, answers: JSONObject, now: ZonedDateTime): JSONObject; fun concreteStep(ctx, planId: String, text: String, thoughtId: String?): JSONObject; fun isDone(ctx, kind: String, today: LocalDate): JSONObject; fun settings(ctx): JSONObject }` — each runs `phone_bridge` via Chaquopy on the caller's thread (callers use a background executor), against `VaultMirror.dir(ctx)` (Task 9; until then `File(ctx.filesDir, "vault")`), and returns `{"ok": false, "error": …}` if Python itself throws.
- Gradle: Chaquopy plugin with `python { version "3.12"; pip { install("pyyaml"); install("numpy") } }`, `abiFilters` `arm64-v8a`; a `copyPython` task copies `vault.py, checkins.py, cards.py, advisor.py, claude_http.py, checkin_flow.py, checkin_labels.py, echoes.py, app_files.py, phone_bridge.py` from the repo root into a build directory used as the Python source set; `tests/samples/vault` is packaged as an asset for the self-test only.
- `SelfTestActivity` (exported, no data of the owner's): copies the sample vault asset to cache, runs `prepare("daily")` and `apply` with a fixed answer set, logs `SelfTest OK <screens>` or `SelfTest FAIL <error>` under tag `IdeaCapture`, finishes.

- [ ] **Step 1:** Pick the Chaquopy version compatible with AGP 8.7.x (or raise AGP/Kotlin/compileSdk together if needed); record the chosen versions in `android/README.md`.
- [ ] **Step 2:** Make a new signing key on the laptop with `keytool` (alias `ideacapture`, RSA 3072, validity 10000 days), stored in `%LOCALAPPDATA%\IdeaCapture\signing\` with a random password file. With the owner's go-ahead, add `ANDROID_KEYSTORE_B64` and `ANDROID_KEYSTORE_PASSWORD` with `gh secret set` (never print them).
- [ ] **Step 3:** Implement the Gradle changes, `Bridge.kt`, `SelfTestActivity`; in CI add a step that fails if `copyPython` output doesn't contain each listed file.
- [ ] **Step 4:** With the owner's go-ahead, push; wait for the `android` job; download the artifact with `gh run download`.
- [ ] **Step 5:** Install over USB: `adb install -r IdeaCapture.apk`; run `adb shell am start -n app.ideacapture/.SelfTestActivity`; `adb logcat -d -s IdeaCapture` → contains `SelfTest OK`. Iterate on failures from the log.
- [ ] **Step 6:** Commit: `Run the check-in's Python inside the Android app`.

### Task 9: The vault copy on the phone and its sync

**Files:** Create: `FrontMatter.kt`, `VaultMirror.kt`, `android/app/src/test/java/app/ideacapture/FrontMatterTest.kt`, `VaultMirrorTest.kt`. Modify: `Outbox.kt`, `Uploads.kt`, `OneDrive.kt`, `GraphPaths.kt`, `OutboxTest.kt`, `GraphPathsTest.kt`.

**Interfaces:**
- Produces:
  - `object FrontMatter { fun parse(text: String): Pair<LinkedHashMap<String, String>, String>; fun serialize(fields: Map<String, String>, body: String): String; fun mergeEdits(base: String, mine: String, theirs: String): String? }` — keys are top-level YAML keys, values their raw text (including indented continuation lines), so lists round-trip. `mergeEdits` applies each field where `mine != base` onto `theirs` only if `theirs[field] == base[field]` (or field absent in both base and theirs); returns `null` if the body differs between base and mine (never the case for check-in edits).
  - `class VaultMirror(dir: File, base: File)` — `dir` is the working copy, `base` holds the last-synced version of each file plus `etags.json` and the delta link. `fun applyRemote(path: String, bytes: ByteArray, etag: String)`, `fun removeRemote(path: String)`, `fun snapshot(): Map<String, String>` (path → sha256), `fun diff(before: Map<String,String>): Pair<List<String>, List<String>>` (changed, deleted), `fun restore(paths: List<String>)` (copy back from `base`), `fun etag(path: String): String?`, `companion fun dir(ctx: Context): File`. Excludes `audio/`, `personal/audio/`.
  - `OneDrive`: `fun delta(link: String?): DeltaPage` (items with path, eTag, deleted flag, download URL; `nextLink`/`deltaLink`), `fun download(url: String): ByteArray`, `fun uploadNew(path: String, bytes: ByteArray): String /*etag*/` (`?@microsoft.graph.conflictBehavior=fail`; throws `AlreadyExists` on 409), `fun uploadIfMatch(path: String, bytes: ByteArray, etag: String): String` (throws `Changed` on 412), `fun delete(path: String, etag: String)`. All refresh the token on 401 once, as `upload` does today. Delta root: `/me/drive/root:/Idea Vault:/delta`.
  - `Outbox` holds `Pending(file, relativePath, kind: New|Changed|Deleted, baseEtag: String?)`; capture keeps using `add(ThoughtFile)` (kind New).
  - `Uploads.runNow` uploads in order, resolving `Changed` → download theirs, `FrontMatter.mergeEdits(base, mine, theirs)`, upload with the new eTag; a `null` merge or a field dropped by the rule is logged (path only) and theirs is kept.
  - `Sync.down(ctx)` (in `VaultMirror.kt`): pages the delta, writes into the mirror (skipping files with pending outbox entries), stores the new delta link.

- [ ] **Step 1: Write the failing JVM tests:** `FrontMatterTest`: round-trip of a real thought file from `tests/samples/vault` with a list field; `mergeEdits` applies a status change when theirs is unchanged; keeps theirs when theirs changed the same field; applies a field theirs didn't touch while keeping theirs' other change. `VaultMirrorTest`: snapshot/diff detects changed, new and deleted files; `restore` puts back base content; `audio/` paths are refused. `OutboxTest`: the three kinds survive a restart (files on disk). `GraphPathsTest`: delta, conflict-fail upload and item paths encode spaces and `#`.
- [ ] **Step 2:** Run in CI (`testReleaseUnitTest`) → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** CI green; on the phone (signed in), `Sync.down` fills the mirror: `adb logcat -s IdeaCapture` shows `Synced N files` and no thought text.
- [ ] **Step 5:** Commit: `Phone keeps a synced copy of the vault`.

### Task 10: The check-in on the phone

**Files:** Create: `CheckinActivity.kt`, `CheckinScreens.kt`. Modify: `AndroidManifest.xml`, `res/values/strings.xml`, `res/values/themes.xml`, `res/values/colors.xml` (+ `values-night/`).

**Interfaces:**
- Consumes: `Bridge` (Task 8), `VaultMirror`, `Sync`, `Outbox`, `OneDrive` (Task 9), `ClaudeKey.get(ctx): String?` (Task 12; until then `null`).

Behaviour:
- Opening: `Sync.down` (skip quietly if offline), then "Reading your notes…" with a spinner while `Bridge.prepare` runs on a background executor (timeout 150 s). `{"ok": false}` or timeout → "Couldn't prepare the check-in. Trying again…" with a Try again button; nothing is written.
- Screens in `plan.screens` order, titles and option labels from `plan.labels`. "Did you?" has nothing preselected. Cards one per screen ("Note 2 of 6"), choice chips fixed at the bottom; a choice moves on unless the card has a conflict (then a Next button; an unanswered conflict defers, as on the laptop); a 0.4 s double-tap guard after moving on; the conflict block comes first on its card. Next screen: text field, "Make it concrete" (only with a key) calling `Bridge.concreteStep`. Finish requires the same answers the laptop requires. Light/dark follows the system; colours from the laptop's palette (`theme.py` LIGHT/DARK accent and neutrals). Back steps back; leaving the activity keeps answers in memory only (nothing written).
- Saving: `before = mirror.snapshot()`, `Bridge.apply`, `(changed, deleted) = mirror.diff(before)`. Then upload the record first: `uploadNew` for a new day's record, `uploadIfMatch` when reopening. On `AlreadyExists` → `mirror.restore(changed + deleted)`, show "Your laptop check-in was already saved for today.", close. Offline → queue the whole set in the outbox with the record first and a `group` id; `Uploads.runNow` applies the same rule when it runs later (record `AlreadyExists` → restore and drop the group, post one notification with the same sentence). Success → queue the other files, close with "Saved".

- [ ] **Step 1: Write the failing JVM tests** for the pure parts in `CheckinScreens.kt`: `answersJson` builds the bridge's answers shape (incl. `"new_id|other_ref"` keys); `canFinish` false until result and next text are given (same rule as the laptop window); card auto-advance is suppressed for cards with conflicts; the double-tap guard ignores a second choice within 400 ms.
- [ ] **Step 2:** Run in CI → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** CI green. Over USB on the owner's phone (with the owner's go-ahead, signed in): run a daily check-in end to end; `adb logcat -s IdeaCapture` shows `Saved check-in` and no thought text; the laptop sees the record and `device: phone`; screenshots (`adb exec-out screencap -p`) of each screen in light and dark go to the owner.
- [ ] **Step 5:** Commit: `Check-in and Sunday review on the phone`.

### Task 11: Reminders

**Files:** Create: `Reminders.kt`, `android/app/src/test/java/app/ideacapture/RemindersTest.kt`. Modify: `AndroidManifest.xml` (receiver for alarm and `BOOT_COMPLETED`, `POST_NOTIFICATIONS`, `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`), `strings.xml`.

**Interfaces:**
- Consumes: `Bridge.settings`, `Bridge.isDone`, `Sync.down`.
- Produces: `object ReminderTimes { fun next(now: ZonedDateTime, checkinTime: LocalTime, days: Set<DayOfWeek>, weeklyDay: DayOfWeek): Pair<ZonedDateTime, String /*daily|weekly*/> }` — the same days rule as `scheduler.due_kind` (the weekly day replaces that day's daily). `Reminders.schedule(ctx)` sets an inexact window alarm (`setWindow`, 10-minute window) for `next`; on fire: `Sync.down`, `Bridge.isDone`; not done → post (or re-post) the ongoing high-importance notification "Check-in ready" opening `CheckinActivity`, and set an alarm one hour later; done → cancel the notification and schedule the next day. Rescheduled after boot, after saving a check-in, and after `Sync.down` sees a changed `.app/schedule.json`.

- [ ] **Step 1: Write the failing tests:** `RemindersTest`: weekday before 18:00 → today 18:00 daily; Friday 19:00 → Sunday 18:00 weekly when days are mon–fri and weekly is Sunday; Saturday → Sunday weekly; custom days from settings; DST change day keeps 18:00 local.
- [ ] **Step 2:** Run in CI → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** CI green. `SelfTestActivity` accepts the extra `fire_reminder=true`, which runs the alarm's fire path now. On the phone: `adb shell am start -n app.ideacapture/.SelfTestActivity --ez fire_reminder true` → the notification appears (`adb shell dumpsys notification` lists `app.ideacapture`); after a check-in on the phone it's gone.
- [ ] **Step 5:** Commit: `Check-in reminders on the phone`.

### Task 12: Setup, the Claude key, docs and the on-phone checklist

**Files:** Create: `ClaudeKey.kt`. Modify: `SettingsActivity.kt`, `AndroidManifest.xml` (`allowBackup=false`, or a backup rule excluding the key and token stores), `strings.xml`, `android/README.md`, `README.md`, `tests/manual_checklist.md`.

**Interfaces:**
- Produces: `object ClaudeKey { fun get(ctx): String?; fun set(ctx, key: String); fun clear(ctx) }` — encrypted with the Android keystore exactly as `TokenStore.kt` does.

Behaviour (Settings, in this order): **OneDrive** (as today, plus "Last synced …" or the problem in plain words: no client ID, signed out, offline); **Claude** (paste key, "Remove key"; the key is never shown back, only "Key saved"); **Reminders** (asks for notifications; asks to exempt from battery optimisation with one sentence why; shows "Your check-in reminder is at 18:00 on weekdays" from `Bridge.settings`, read-only); **Check in now**; the existing button, tile and widget sections. First run walks these four in order.

- [ ] **Step 1: Write the failing JVM test** for the pure part: `reminderSummary(settings)` gives "Your check-in reminder is at 18:00 on weekdays, and the weekly review on Sundays." for the defaults and a correct sentence for custom days.
- [ ] **Step 2:** Run in CI → FAIL.
- [ ] **Step 3:** Implement; update `android/README.md` (install, Microsoft registration steps, setup, how the phone and laptop share the check-in, adb self-test), `README.md` (phone section), and `tests/manual_checklist.md` (phone: setup, reminder, check-in on phone closes the laptop window, offline check-in, conflict copy message, personal never in logs via `adb logcat`).
- [ ] **Step 4:** CI green; full desktop suite green; install on the phone over USB and walk the manual checklist with the owner.
- [ ] **Step 5:** Commit: `Phone setup: OneDrive, Claude key, reminders`.
