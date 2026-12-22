# Idea Capture

Press **Win+Alt+I** anywhere, type or say an idea, press **Enter**. It is saved as one
Markdown file in `Idea Vault` inside your personal OneDrive, so it syncs to the cloud.

Every weekday evening a short check-in turns ideas that keep coming back into a decision:
start with one small step, or let them go.

## Install

1. Put this folder somewhere permanent and local, for example `C:\Users\<you>\IdeaCapture`
   (not inside a OneDrive-backed-up Documents folder).
2. Double-click `install.bat`. It needs Python 3 (from python.org, or your conda Python).

It creates a private Python environment here, installs the dependencies, adds a shortcut
to your Startup folder so the app runs when you log in, and opens the popup once. Running
`install.bat` again updates the app and restarts it.

To let Claude make your next steps concrete and spot conflicting ideas, paste an Anthropic
API key into `anthropic_api_key` in `config.json`, then restart the app. Without a key the
check-in still works, without those two parts.

## Running in the background

The app runs hidden and waits for its hotkeys. A small blue bulb in the system tray
(bottom right, sometimes behind the ^ arrow) shows it is on. Click it for a new idea,
right-click to check in, open your vault folder or quit.

The windows follow your Windows light or dark mode (Settings → Personalization → Colors).
The popup picks it up when the app starts; check-ins each time they open. After updating to
this look, run `install.bat` once more so it installs the two small theme packages; until
then the app still works, just with plainer buttons.

While idle it uses little memory and no noticeable CPU. The voice model and the idea-matching
model load only when needed and are freed again afterwards.

If the hotkey does nothing, the app isn't running: start it from the Startup shortcut
(Win+R, `shell:startup`, double-click `Idea Capture`) or run `install.bat` again.

## Capturing ideas

| Key | Does |
| --- | --- |
| Win+Alt+I | Open the popup from anywhere |
| Enter | Save the idea |
| Shift+Enter | New line |
| Ctrl+R or the mic button | Start or stop a voice note (the mic turns red while listening); the transcript appears for you to check |
| Ctrl+P | Mark this idea personal: "Personal · not shared with Claude" and a purple border; it resets after saving |
| Esc | Hide; a typed draft is kept for next time |
| Ctrl+Shift+Q | Quit the app |

The first voice note downloads the Whisper speech model once (about 500 MB for `small`).

## Check-ins

- **Daily, weekdays at 18:00, 1 to 2 minutes.** It opens by itself and stays on top until
  answered. You can snooze it once for an hour. If your PC was off or asleep, it opens when
  you're back that evening. Claude reads all your open shared notes once (up to 80, the
  urgent ones first), then the check-in shows:
  1. A short brief of what you've been thinking about.
  2. Whether you did your last one thing (yes, partly or no), and which note it came from.
  3. Up to five of your notes as cards, plus any critical ones (at most three more). Notes
     Claude rates *soon* come first, then new ones since your last check-in (up to a week
     back, so weekends count), then the ones you haven't seen for longest. Each card shows
     Claude's take, why it's urgent, earlier notes like it, notes it could go together with,
     and anything it contradicts. Each ends in a decision: **Make it my next thing**,
     **Done already**, **Later** (back in 7 days; never quiets a soon or critical note) or
     **Let go**.
  4. Your next one thing, which Claude can make concrete.
  5. Today's personal thoughts: keep private, share with Claude, or let go.

  Without a connection there is no brief, and the cards are picked from the ratings Claude
  gave last time.
- **Weekly review, Sundays at 18:00, about 5 minutes.** One line on your direction, ideas
  circling all week, started ideas that stalled, conflicts you left for Sunday, the open
  notes the daily cards didn't reach this week (keep, done or let go), and every personal
  thought still private.
- **Anytime:** **Win+Alt+C** or "Check in now" in the tray. It closes without saving if you
  change your mind, and reopening today's check-in lets you change your answers.

The first check-in downloads a small multilingual model (about 220 MB) that matches ideas
across English, Hindi and Dutch. It runs on your PC.

## On your phone

The Android app captures ideas into the same vault and runs the same check-in, from the same
code. Check in on whichever device is at hand: the first answer saved counts for the day, and
the laptop's forced window still opens whenever neither has answered (and closes itself when
the phone's answer arrives). The phone reminds you instead of forcing. See
`android/README.md` for installing, the one-time Microsoft registration and setup.

## Principles and changing the app

`PRINCIPLES.md` lists the six things that make the app work. Changing settings so that
check-ins are easier to avoid (fewer days, a later time, an echo threshold above 0.85)
doesn't take effect straight away: the app holds the change, shows a note, and asks about it
in your Sunday reviews. It applies only after 14 days and a "Still want it" in two reviews.
Everything else applies at once. `AGENTS.md` asks any coding assistant to treat code changes
the same way.

## Privacy

Personal thoughts live in `personal/` in the vault. The app never passes them to the
idea-matching model or to Claude; that is enforced in code. They do sync to your personal
OneDrive like everything else. For shared thoughts, Claude only ever receives today's ideas
and a few related earlier ones, or one week of ideas for the weekly review, never the whole vault.

## Settings

`config.json` sits next to the app; new settings are added to it automatically. Restart the
app after changing it.

- `vault_path`: leave empty for `OneDrive\Idea Vault` (personal OneDrive), or set a folder.
- `hotkey`, `checkin_hotkey`: e.g. `win+alt+i`, `ctrl+shift+space`. Avoid `ctrl+alt+…` on
  layouts where Ctrl+Alt acts as AltGr.
- `checkin_time`, `checkin_days`, `weekly_day`: when check-ins open.
- `anthropic_api_key`: stays on this PC, never written to the vault. The `ANTHROPIC_API_KEY`
  environment variable works too.
- `daily_model`, `weekly_model`, `read_model`: the Claude models used (`read_model` reads
  your open notes for the daily check-in).
- `echo_threshold`: how alike two ideas must be (0 to 1) to count as one coming back.
- `whisper_model`, `whisper_language`, `keep_audio`, `unload_voice_model_after_minutes`,
  `tray_icon`: as before.

## Remove

Quit the app from its tray icon, delete `Idea Capture.lnk` from your Startup folder
(press Win+R, type `shell:startup`), then delete this folder. Your vault stays in OneDrive.

Problems are written to `idea_capture.log` in this folder.
