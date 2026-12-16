# Idea Capture for Android

Captures ideas on the phone into the same Idea Vault in OneDrive as the desktop app, in the
same file format (checked in CI by loading the phone's files with the desktop `vault.py`).

## Install

On the phone, open this repository's **Releases**, download `IdeaCapture.apk` from
"Idea Capture for Android (latest)" and open it. Android asks once to allow installing apps
from your browser. Later builds install over it as updates.

## Set up

1. **OneDrive:** in the app's Settings, paste the client ID of the app you registered with
   Microsoft and tap *Connect OneDrive*. The code is copied for you; paste it on the page
   that opens and sign in with your personal account.
2. **Button:** *Open Accessibility settings*, turn on *Idea Capture button*, come back and
   tap *Test a button*, then press the Plus Key. If it shows up, tap *Use this button*.
   Holding volume-down also opens capture (switch in Settings).
3. **Tile and widget:** the buttons in Settings add them.

## How it works

- `VaultFormat.kt` writes thoughts exactly like `vault.py` (schema 2).
- `Outbox.kt` keeps every saved idea on the phone until it has uploaded.
- `OneDrive.kt` signs in with Microsoft's device-code flow and uploads with Microsoft Graph
  (`Files.ReadWrite`, `offline_access`); the refresh token is encrypted with the Android keystore.
- `KeyService.kt` is an accessibility service that only receives key presses.
- Personal thoughts go to `personal/` in the vault, as on the desktop. They are uploaded to
  your own OneDrive and never sent to Claude or any AI service.

## Build

GitHub Actions builds and tests it on every push to `master` (`.github/workflows/android.yml`).
Locally: `gradle testReleaseUnitTest assembleRelease` in this folder, with the Android SDK.
