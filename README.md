# Idea Capture

Press **Ctrl+Alt+I** anywhere, type or say an idea, press **Enter**. It is saved as one
Markdown file in `Idea Vault` inside your personal OneDrive, so it syncs to the cloud.

## Install

1. Put this folder somewhere permanent, for example `Documents\IdeaCapture`.
2. Double-click `install.bat`. It needs Python 3 (from python.org, or your conda Python).

It creates a private Python environment here, installs the dependencies, adds a shortcut
to your Startup folder so the app runs when you log in, and opens the popup once. Running
`install.bat` again updates the app and restarts it.

## Running in the background

The app runs hidden, with no window or taskbar button, and waits for the hotkey. A small
blue bulb in the system tray (bottom right, sometimes behind the ^ arrow) shows it is on.
Click it for a new idea, right-click to open your vault folder or quit.

While idle it uses roughly 40 to 60 MB of memory and no noticeable CPU. The voice model
loads only when you start a voice note (loading begins as you talk) and is freed again
after 10 idle minutes.

If the hotkey does nothing, the app isn't running: start it from the Startup shortcut
(Win+R, `shell:startup`, double-click `Idea Capture`) or run `install.bat` again.

## Use

| Key | Does |
| --- | --- |
| Ctrl+Alt+I | Open the popup from anywhere |
| Enter | Save the idea |
| Shift+Enter | New line |
| Ctrl+R | Start or stop a voice note; the transcript appears for you to check |
| Esc | Hide; a typed draft is kept for next time |
| Ctrl+Shift+Q | Quit the app |

The first voice note downloads the Whisper speech model once (about 500 MB for `small`),
then everything runs on your PC. Nothing is sent anywhere except through OneDrive sync.

## Settings

`config.json` is created next to the app on first run. Restart the app after changing it.

- `vault_path`: leave empty for `OneDrive\Idea Vault` (personal OneDrive), or set a folder.
- `hotkey`: e.g. `ctrl+alt+i`, `ctrl+shift+space`, `win+alt+n`.
- `whisper_model`: `base` is faster, `medium` more accurate.
- `whisper_language`: empty to auto-detect, or `en`, `nl` and so on.
- `keep_audio`: keep the original recording of voice notes.
- `unload_voice_model_after_minutes`: free the voice model after this long idle; `0` keeps it.
- `tray_icon`: `false` hides the tray icon.

If the popup says personal OneDrive was not found, sign in to OneDrive with your personal
account, or set `vault_path` to its folder.

## Remove

Quit the app from its tray icon, delete `Idea Capture.lnk` from your Startup folder
(press Win+R, type `shell:startup`), then delete this folder. Your vault stays in OneDrive.

Problems are written to `idea_capture.log` in this folder.
