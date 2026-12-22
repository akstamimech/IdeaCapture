# Idea Capture for Android

Captures ideas on the phone into the same Idea Vault in OneDrive as the desktop app, and runs
the same daily check-in and Sunday review. The check-in on the phone is the desktop's own
Python code (`phone_bridge.py` and the modules it uses, copied from the repo root when the app
is built and run with Chaquopy), so the rules exist once.

## Install

On the phone, open this repository's **Releases**, download `IdeaCapture.apk` from
"Idea Capture for Android (latest)" and open it. Android asks once to allow installing apps
from your browser. Later builds install over it as updates (every build is signed with the
same key, kept in the repo's `ANDROID_KEYSTORE_*` secrets).

## Register the app with Microsoft (once, about 10 minutes, on a computer)

1. Go to portal.azure.com and sign in with the personal Microsoft account that has your OneDrive.
2. Search for **App registrations**, then **New registration**.
3. Name it *Idea Capture*, choose **Personal Microsoft accounts only**, leave the redirect URI
   empty and click **Register**.
4. Copy the **Application (client) ID**. It isn't a secret.
5. Go to **Authentication**, set **Allow public client flows** to **Yes** and save.

## Set up

Open Settings with the *Settings* button on the capture sheet. Long-press the app icon for **Check in**.

1. **OneDrive:** paste the client ID, tap *Connect OneDrive*. The code is copied for you; paste
   it on the page that opens and sign in. The phone then copies your vault (not the audio).
2. **Claude:** paste your Anthropic API key (optional). It stays encrypted on the phone.
3. **Reminders:** allow notifications, and let the app run in the background so OnePlus
   doesn't stop the reminders. The times shown come from your laptop's settings.
4. **Check in now** opens a check-in at any time.
5. **Button, tile, widget:** as before (Accessibility service for the Plus Key, volume-down
   hold, quick-settings tile, home-screen widget).

## How the phone and laptop share the check-in

- One check-in a day across both: whichever saves its record in `checkins/` first counts.
  The phone saves the record with "fail if it exists"; if the laptop's got there first, the
  phone puts its copy back and says so.
- The laptop still forces its window at check-in time whenever no record exists, and closes
  it when a record arrives from the phone. The phone can't force: it shows a reminder that
  stays, posted again every hour, until the day is done on either device. Only the laptop
  can snooze (one snooze of one hour).
- Check-in times, days and models come from the laptop (`.app/schedule.json`); the phone has
  no screen to change them. Held settings changes are asked on the laptop.
- Ideas coming back: the phone uses the laptop's published index (`.app/echo_index.npz`).
  Notes the laptop hasn't seen yet are marked `echo_checked: false`, and the laptop's next
  check-in looks for echoes on them.
- When both devices changed the same note, the newer decision wins: the phone's edit lands
  only where OneDrive still has the value it started from.

## How it works

- `phone_bridge.py` (repo root): JSON in, JSON out; never raises to Kotlin.
- `Bridge.kt` starts Python and calls the bridge; `SelfTestActivity` runs it on a bundled
  made-up sample vault.
- `VaultMirror.kt` keeps the phone's copy of the vault and the last synced version of each file;
  `Sync.down` reads OneDrive's changes (delta) into it.
- `Outbox.kt` / `Uploads.kt` send captures and check-ins, record first, with conditional
  uploads and field-by-field merges (`FrontMatter.kt`).
- `CheckinActivity.kt` shows the screens; `CheckinLogic.kt` holds the answer rules.
- `Reminders.kt` schedules the reminder (inexact alarm, no special permission).
- `ClaudeKey.kt` and `TokenStore.kt` keep secrets encrypted with the Android keystore.
- Personal thoughts sync to your phone like everything else and never reach Claude, the echo
  index or a log.

## Build and test

GitHub Actions builds and tests it on every push to `master`, and on demand for a branch
(`gh workflow run android.yml --ref <branch>`). Versions: Chaquopy 17.2.0, Python 3.12,
`pyyaml==6.0.3`, `numpy==1.26.2`, Android Gradle plugin 8.7.3, arm64 only.

Over USB, with Google's platform tools:

    adb install -r IdeaCapture.apk
    adb shell am start -n app.ideacapture/.SelfTestActivity
    adb logcat -d -s IdeaCapture        # expect "SelfTest OK ..."
    adb shell am start -n app.ideacapture/.SelfTestActivity --ez fire_reminder true
