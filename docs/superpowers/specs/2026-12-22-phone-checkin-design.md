# Idea Capture on the phone, with check-ins: design

Date: 2026-12-22. Builds on the Android capture app in `android/` (capture sheet, outbox,
OneDrive upload, Plus Key / volume button, tile, widget) and on the desktop check-in that reads
your notes and its new look.

## Intent

The owner wants Idea Capture on his phone (OnePlus 15R, Android 17) as a full companion to the
laptop app: capture ideas into the same Idea Vault in OneDrive, and do the daily check-in and the
Sunday review on whichever device is at hand. Whichever device answers first counts for the
day. The phone must work on its own when the laptop is off or asleep, for example while
travelling.

The app exists to turn returning ideas into decisions (see `PRINCIPLES.md`). The phone must
make the check-in easier to *reach*, never easier to *avoid*.

## Goals

- One APK, installed from this repo's GitHub release (and over USB during development).
- Capture as today, into the same vault and file format.
- The full daily check-in on the phone: brief, "Did you?", note cards one at a time with the
  four choices, conflicts, "Make it concrete", next one thing, personal thoughts. Same rules,
  same results as on the laptop.
- The Sunday review on the phone, minus the held-settings screen (below).
- One check-in per day across both devices: answering on either marks the day done on both.
- Works without the laptop. Works offline from the last synced copy, without Claude's parts.

## Non-goals

- Changing the check-in rules, the card selection or the vault format.
- Editing or browsing notes on the phone beyond what the check-in and capture already do.
- Changing check-in settings (time, days, snooze, thresholds) from the phone.
- iPhone, tablets, Wear OS.
- A cloud server of our own.

## Anti-goals (a failure even if it works)

- **The phone becomes a way out of the check-in.** For example, the laptop treating the day
  as done without a real, complete answer; a phone snooze stacking on the laptop's one
  snooze; or a phone setting that moves or skips check-ins.
- **Two copies of the rules.** Card picking, urgency, Later, conflicts and the personal filter
  must exist once, in the Python code both devices run.
- **Personal thoughts reach Claude, a log or an index from the phone.**
- **Lost answers or ideas** when the two devices race or the phone is offline.

## Constraints

- Android 17 (SDK 37) on the owner's phone; the app keeps `minSdk 29`. Apps can't open
  themselves full-screen any more, so the phone can *remind* but can't *force*.
- OneDrive on Android has no folder sync, so the phone keeps its own copy of the vault through
  Microsoft Graph, signed in once with the device-code flow (`OneDrive.kt`). This needs the
  Microsoft app registration the owner hasn't done yet (client ID, public client flows on).
- The laptop's embedding model for echoes (about 220 MB) is too big for the phone.
- The Claude API key must live on the phone for it to work alone; it never goes into the vault
  or GitHub.
- Builds run on GitHub Actions; the laptop has Google's platform tools (adb) for installing
  and reading logs, but no Android SDK.
- The repo is public: nothing secret in code, tests or logs.

## Approaches considered

1. **Rebuild the check-in in Kotlin.** Small, fast, ordinary app. But every rule exists twice and
   can drift from the principles unnoticed; echoes need their own model or are dropped.
2. **Run the laptop's check-in code inside the phone app (picked).** The Python modules that make
   up the check-in run on the phone through an embedded Python (Chaquopy); only the screens and
   the OneDrive sync are new Kotlin. One set of rules, already tested; a change lands on both.
   Costs: a bigger APK (around 40 MB), 2 to 3 seconds to start Python on first use, and early
   build rounds to get Python running on Android.
3. **A small cloud server both devices call.** One copy of the rules and a thin phone app, but a
   server to host and pay for, notes passing through another service, and it still needs a
   connection.

The owner chose 2 (agreed in the earlier conversation: the phone must work alone, and one set of
rules matters more than a smaller download).

## Design

### How it fits together

```
 phone                                              laptop
 ┌───────────────────────────────┐                  ┌──────────────────────┐
 │ Kotlin: screens, reminders,   │                  │ idea_capture.py      │
 │ capture, OneDrive sync        │                  │ (Tk windows)         │
 │        │  JSON plan / answers │                  │        │             │
 │ Python: phone_bridge.py ──────┼── same modules ──┼─ checkin_flow, cards,│
 │   checkin_flow, cards, advisor│                  │   advisor, checkins, │
 │   checkins, vault, echoes     │                  │   vault, echoes      │
 │        │                      │                  │        │             │
 │ vault copy in app storage     │                  │ OneDrive folder      │
 └────────┬──────────────────────┘                  └────────┬─────────────┘
          └──────────── Microsoft Graph ── OneDrive ── sync client ┘
```

- The Python files are **copied from the repo root at build time** (a Gradle step), never kept
  as a second copy under `android/`.
- `phone_bridge.py` (new, repo root, tested with the desktop tests) is the only Python the
  Kotlin side calls: `prepare(kind, vault_dir, today) -> JSON plan`,
  `apply(kind, plan_id, answers_json, now) -> JSON result`, `concrete_step(...)`,
  `done(kind, today) -> bool`. Plans and answers are plain JSON mirrors of `DailyPlan`,
  `WeeklyPlan` and `Answers`. The bridge keeps the prepared plan in memory between `prepare`
  and `apply`, as the laptop does.
- Python packages on the phone: `pyyaml` and `numpy`. The `anthropic` SDK is **not** shipped
  (its compiled dependency is unreliable on Android). Instead `advisor.Advisor` gets a small
  built-in client (standard-library HTTPS, same `messages.create` call shape it already
  injects in tests), used on the phone; the laptop keeps the SDK.

### The vault on the phone

- The phone keeps a full copy of the vault in app-private storage: `thoughts/`, `personal/`,
  `checkins/`, `vault.json`, `README.md`, and a new `.app/` folder (below). Audio is not copied.
- **Sync down** with Graph delta queries: on app open, before preparing a check-in, after a
  capture, and in the background a few times a day (WorkManager, network required).
- **Sync up**: every file the phone writes goes through the existing outbox (extended from
  "new thought files" to "any changed vault file"), so nothing is lost offline.
  - New files upload with "fail if it exists".
  - Changed files upload with the version they were based on (If-Match). If OneDrive has a newer
    version, the phone downloads it, re-applies its own change as field edits on the YAML
    front matter (check-in changes are always field edits: status, urgency, later_until,
    checked_on, and so on), and uploads again.
- *Which change wins (my call, after the review):* a re-applied field edit only lands if
  OneDrive's copy still has the value the phone started from. If the laptop changed that field
  in the meantime (for example a later check-in set a different status), the laptop's newer value
  stays, and the phone's edit is dropped and logged without note text. A late upload of an old
  offline check-in therefore never overwrites a newer decision.
- *Conflict copies on the laptop (my call, after the review):* when the laptop finds an OneDrive
  conflict copy of a thought (same id, two files), it no longer keeps just the newest file. It
  folds the two together field by field with the same rule (a field differs from the common
  starting value on one side only: take that side; on both sides: the newer file wins), writes the
  result, and moves the copy to `.app/conflicts/` rather than deleting it.

### One check-in a day across both devices

- **Done** means a record for that day (or week) exists in `checkins/`, as today
  (`checkins.is_done`). Only a complete answer writes a record, on either device.
- **First record wins.** The phone uploads a new day's record with "fail if it exists". If the
  laptop's record got there first, the phone keeps the laptop's, puts its own vault copy back to
  match OneDrive (its other edits from that check-in are dropped with it), and says "Your laptop
  check-in was already saved for today." Reopening a day's check-in on either device later
  updates that same record, as reopening does today.
- **The laptop keeps forcing.** At check-in time it opens the forced window whenever no record
  exists, exactly as now. While the window is open, it checks every 30 s; if a record for that
  day arrives from the phone, it closes the window with "Done on your phone today". That is the
  only way it closes without an answer here, and it needs a real record.
- **OneDrive conflict copies** of a record (for example `2026-12-22-DESKTOP.md`) are ignored when
  loading records, and logged without their contents. If the laptop finds that its own record
  became the copy, it shows once: "Two check-ins were saved today; the one from your phone was
  kept." Its note decisions from that check-in stay (they're real decisions) and the copy moves to
  `.app/conflicts/`.
- **Snooze stays laptop-only.** The phone has no snooze, so there is still exactly one snooze
  of one hour per day.

### Reminders on the phone

- At the check-in time on check-in days, the phone posts a notification: "Check-in ready". It
  can't open itself, so the notification stays (ongoing, high importance) and is posted again
  each hour until the day is done on either device, then removed.
- The schedule comes from the laptop, never from phone settings: the laptop writes its effective
  check-in settings (after `guard.py`) to `.app/schedule.json` in the vault whenever they
  change. Until that file exists, the phone uses the shipped defaults (weekdays 18:00, weekly on
  Sunday). The phone has no screen to change them.
- Alarms use Android's inexact window alarm (within a few minutes), so no special alarm
  permission is needed. Setup asks for notification permission and to exempt the app from
  battery optimisation (OnePlus closes background apps aggressively), and explains why.

### The check-in screens

- Opening the notification (or "Check in now" in the app) syncs down, shows "Reading your
  notes…" with a spinner, calls `prepare`, then shows the same screens as the laptop, in the
  same order, with the same wording and rules: brief; "Did you?" with nothing preselected;
  notes one at a time ("Note 2 of 6") with the four choice chips at the bottom, moving on after a
  choice unless the note has a conflict; "Make it concrete"; next one thing; personal thoughts.
- Weekly review: the same screens as the laptop's, **except held settings changes**. Those
  decisions change the laptop's `config.json` and `guard.json`, so they stay on the laptop; the
  phone's review leaves them undecided (neither confirmed nor dropped).
- *Held changes after a phone review (my call, after the review):* if a week's review was done on
  the phone and settings changes are held, the laptop adds the held-changes screen to its next
  daily check-in, and that answer counts as that week's review for `guard.py`. So the two
  confirmations and the 14 days still apply; they just aren't stuck waiting for a laptop Sunday.
- Look: Material 3, follows Android's light/dark setting, the same accent and neutrals as the
  laptop's theme, large tap targets. Nothing that counts ideas, no praise.
- Answers go to `apply`; the result is written to the vault copy and queued for upload; the
  screen closes with "Saved".

### Claude on the phone

- The API key is entered once in the phone's Settings (paste), encrypted with the Android
  keystore like the OneDrive token (`TokenStore.kt`). It is never written to the vault, logs or
  backups (`allowBackup` off for that store).
- The same `Advisor` methods, models and limits as the laptop, including `guard_private`: personal
  thoughts are refused before anything is sent.
- Without a key or a connection, the check-in still runs without the brief, fresh ratings,
  conflicts and "Make it concrete", as the laptop does.

### Echoes on the phone

- The laptop writes its echo index (vectors and ids of shared thoughts only, no text) to
  `.app/echo_index.npz` in the vault after each sync. The phone loads it read-only.
- Notes the laptop hasn't indexed yet (for example captured on the phone while the laptop was
  off) get no echo matches on the phone that day; Claude's grouping ("Could go together with")
  still links them.
- *Catching up (my call, after the review):* the phone marks each note it checked without an echo
  check with a new field `echo_checked: false`. The laptop's `prepare_daily` treats those notes as
  still needing an echo check, even though `checked_on` is set: it runs the check, and any note
  that echoes an earlier idea gets a card (and `echo_of`, so Sunday's "circling" list sees it) at
  the laptop's next check-in; then the field is cleared. Notes with no echo are cleared without a
  card. Without this, `apply_daily` stamping `checked_on` would hide those echoes for good.

### Personal thoughts

- They sync to the phone like everything else (they're already in the owner's OneDrive) and show
  in the check-in as on the laptop. They never go to Claude, the echo index or a log. The
  existing privacy tests cover the shared Python; new tests cover the bridge and the phone's
  Claude client.

### Logs and debugging

- Python and Kotlin logs go to Android's log under the tag `IdeaCapture`, following the laptop's
  rule: no thought text, no personal file names. During development they're read over USB.

### Setup flow on the phone (first run)

1. Connect OneDrive (client ID, then the device code; as today).
2. Paste the Claude API key (optional; can be done later).
3. Allow notifications; exempt from battery optimisation.
4. First full sync, then "Ready. Your check-in reminder is at 18:00 on weekdays."

### Laptop changes

- Write `.app/schedule.json` and `.app/echo_index.npz` to the vault (both new, documented in the
  vault README; the vault stays backward compatible).
- Close an open check-in window when the day's record arrives from the phone.
- Ignore OneDrive conflict copies when loading records; fold conflict copies of thoughts.
- Run the echo check for notes marked `echo_checked: false`.
- Ask held settings changes at the next daily check-in after a phone review.

### Building and installing

- GitHub Actions builds and tests on every push to `master`, as now, and publishes
  `IdeaCapture.apk` to the `android-latest` release.
- A new signing key is made on the laptop (the earlier one was lost), stored outside the repo,
  and added to the repo's GitHub secrets, so every build installs over the last.
- During development, builds are installed over USB with adb and logs read the same way.

## Left to the builder

- The exact Chaquopy, Python, Gradle and Android plugin versions that build cleanly together for
  `compileSdk`/`targetSdk` 35 or newer. A first spike should prove: Python starts on the phone,
  `import yaml, numpy` works, and `prepare` runs on a sample vault.
- The JSON shapes for plans, answers and results, and the bridge's error handling (a Python
  error must show "Couldn't prepare the check-in, trying again" and log, never crash or count as
  done).
- How the Graph delta token, file versions and the extended outbox are stored.
- Kotlin UI structure (Compose or Views; the current app uses Views).
- Exact notification channel settings and wording within the rules above.
- Test layout: bridge and Claude-client tests with the desktop tests; Kotlin unit tests for the
  field-edit merge and the first-record-wins upload; an on-device smoke test over USB.

## Risks

- Python on Android may take a few build rounds; the USB connection keeps those rounds short.
- The Microsoft registration may ask for a directory or subscription for a personal account; if so,
  that's sorted out with the owner before the sync work.
- OnePlus battery management may still delay reminders; the hourly repost and the laptop's forced
  window cover a missed one.
