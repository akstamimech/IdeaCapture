# Manual checklist (Windows)

Run after `install.bat`. Tick each line.

## Check-in window

- [ ] A forced check-in stays on top of other windows.
- [ ] The close button and Esc do nothing except show "Answer to close…".
- [ ] "Snooze 1 hour" appears on a forced check-in, closes it, and it reopens about an hour later.
- [ ] After one snooze, the reopened check-in has no Snooze button.
- [ ] An on-demand check-in has a Close button and no Snooze button; closing saves nothing.
- [ ] Screens with nothing to show are skipped (first run shows only "Your next one thing").
- [ ] Finish without answering "Did you?" jumps back to that question with a message.
- [ ] Finish without a next one thing jumps to that screen with a message.
- [ ] "Make it concrete" fills the step box within a few seconds, and the step stays editable.
- [ ] Without an API key, "Make it concrete" leaves the typed step as is, and the check-in still finishes.
- [ ] Reopening today's check-in on demand shows today's answers filled in.
- [ ] Radio buttons, cards and text look right on a high-DPI screen.
- [ ] With an API key and a few open notes, the check-in starts with "What you've been thinking about".
- [ ] A note like "get a haircut before the interview on Friday" is rated soon, and comes back
      every day (even after Later) until it's marked done or let go.
- [ ] Offline (Wi-Fi off), the check-in has no brief but still shows note cards.
- [ ] "Did you?" names the note your last one thing came from.
- [ ] Sunday's review lists notes the daily cards didn't show that week.

## App wiring

- [ ] At 18:00 on a weekday the daily check-in opens by itself.
- [ ] With the PC asleep at 18:00, the check-in opens on wake or login the same evening.
- [ ] Saturday: no check-in. Sunday 18:00: the weekly review opens instead.
- [ ] Win+Alt+C opens a check-in at any time, unforced.
- [ ] The tray menu's "Check in now" does the same.
- [ ] Tray "Quit" still works while a forced check-in is open.
- [ ] Ctrl+P in the capture popup shows "Personal" and saves into `personal/thoughts`.
- [ ] A personal thought shows up at the end of that day's check-in, and "Share" moves it to `thoughts/`.
- [ ] `RUN_SLOW=1 .venv\Scripts\python -m pytest tests/test_echoes.py -k multilingual` passes.


## The look (on your own PC)

- [ ] After `install.bat` has run once more, the popup, the check-in and the "Preparing" box look like Windows 11 apps.
- [ ] With Windows in dark mode (Settings → Personalization → Colors), a new check-in is dark; restart the app for the popup.
- [ ] Ctrl+P: the purple "Personal · not shared with Claude" badge and border are clearly visible, light and dark.
- [ ] The mic button turns red while listening and grey while transcribing.
- [ ] "Did you?" has nothing selected until you pick.
- [ ] Notes come one per screen ("Note 2 of 6"); a choice moves on, except on a note with a conflict.
- [ ] Choices work by keyboard: Tab to a row, Left/Right to move, Space to pick.
- [ ] At 150% display scaling every screen fits and Next/Finish stays visible.


## Phone

- [ ] Install from the release (or `adb install -r`); the self-test logs `SelfTest OK`.
- [ ] Settings: client ID saved, *Connect OneDrive* works, "Last synced" appears and the vault copy fills (no audio).
- [ ] Claude key saves; it is never shown back; "Remove key" clears it.
- [ ] Reminder sentence matches the laptop's check-in time and days.
- [ ] At check-in time the "Check-in ready" notification appears and stays; it comes back after an hour if dismissed.
- [ ] A daily check-in on the phone: same screens and wording as the laptop; "Did you?" has nothing selected; notes one per screen; a choice moves on except on a note with a conflict.
- [ ] After saving on the phone, the laptop's record has `device: phone` and the laptop's open forced window closes with "Done on your phone today."
- [ ] A check-in on the laptop first, then on the phone: the phone says "Your laptop check-in was already saved for today."
- [ ] Offline phone check-in: "Saved. It will reach OneDrive when you are online.", and it uploads later.
- [ ] Sunday review on the phone has no "Settings changes on hold" screen; held changes are asked at the laptop's next daily check-in.
- [ ] `adb logcat -s IdeaCapture` shows no note text and no personal file names.
