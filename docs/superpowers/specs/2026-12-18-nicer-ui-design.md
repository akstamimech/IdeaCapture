# A nicer look for Idea Capture: design

Agreed 2026-12-18. Builds on the note-reading check-in (branch `checkin-reads-notes`), which
adds the brief, cards and weekly "Not shown this week" screens; this restyles those too.

## Intent

The owner finds the app "pretty brutal to look at". Every window is drawn with plain Tk
widgets: flat grey buttons, small radio circles, one flat grey, no depth, no dark mode. The
check-in opens every weekday at 18:00 and has to be answered; a window that is unpleasant to
look at is one more reason to snooze it. The aim is windows that look like a current Windows
11 app, so opening the check-in doesn't feel like a chore.

## Goals

- Every window looks at home on Windows 11: the capture popup, the check-in window (daily
  and weekly, every screen), and the "Preparing your check-in…" box.
- Follows Windows light or dark mode, read when each window opens.
- Choices are large, clear and tappable, not small radio circles.
- The daily note cards are shown one at a time instead of one long scrolling list.
- Fix the bug where all three answers to "Did you?" look selected before one is picked (a Tk
  radio button quirk: an empty variable matches the default `tristatevalue`).

## Non-goals

- No change to what is asked, saved, sent to Claude or when check-ins open, except the
  one-card-at-a-time navigation below.
- No live switching when Windows changes theme while a window is open.
- The tray icon and the Android app are untouched.

## Anti-goals (would make this a failure even if it looks better)

- Slower to open. The capture popup must appear as fast as it does now when the hotkey is
  pressed; the check-in must not take noticeably longer to show.
- More memory or CPU in the background. It stays a low-cost tray app.
- Anything that weakens a principle (PRINCIPLES.md): the forced check-in still can't be
  closed, still needs an answer, still allows one snooze; no praise, streaks or idea
  counts. "Note 2 of 6" is a position in today's check-in, not a count of ideas, and must not
  read as a score.
- Personal mode ("Personal: not shared with Claude") becoming easier to miss.

## Constraints

- Python 3.12 + tkinter, Windows 10/11 desktop (high-DPI screens included), started with
  pythonw from the Startup folder.
- New dependencies must be small, pure Python and work offline once installed:
  `sv-ttk` (Sun Valley theme, 2.6.1) and `darkdetect` (0.8.0), both added to
  `requirements.txt`. No network at runtime.
- Tests keep running on Linux under `xvfb-run`; both packages work there.
- Fonts: Segoe UI (Segoe UI Variable where Windows has it), as now.

## Approaches

1. **Keep Tk, add the Windows 11 theme plus a few hand-drawn controls (chosen).**
   `sv-ttk` gives ttk widgets the Windows 11 look in light and dark; the rest
   (chips, rounded text box, progress dots, cards) are drawn on Tk canvases or styled
   frames. Small change in weight, popup stays instant, existing tests keep their shape.
2. **CustomTkinter.** Modern look out of the box, but every widget is rewritten to its own
   classes, it has its own scaling quirks on high-DPI, and it is a heavier dependency.
3. **HTML windows through the Edge WebView (pywebview).** The most freedom in looks, but each
   window starts a browser process: slower popup, more memory in the background, and a
   rewrite of all window code and tests. Works against the low-cost background app.

The owner approved approach 1 as part of the design ("that sounds about right for now").

## What the owner sees

### Everywhere

- Light or dark from Windows. Rounded cards with a soft border on a slightly tinted
  background; more space between items; one accent blue for the main action (Save, Next,
  Finish); secondary buttons quiet.
- One type scale: window title, section heading, body, small/quiet text.

### Capture popup

```
┌──────────────────────────────────────────────┐
│ What's the idea?                    🔒 Personal│  ← badge only in personal mode
│ ╭──────────────────────────────────────────╮ │
│ │ type here…                            🎤 │ │  ← rounded box, mic button inside
│ │                                          │ │
│ ╰──────────────────────────────────────────╯ │
│ Enter saves · Shift+Enter new line     [Save]│  ← hint fades to quiet once typing starts
│ Saving to OneDrive\Idea Vault                │
└──────────────────────────────────────────────┘
```

- The mic button replaces the "Record" button and shows recording state (red while
  recording, a spinner or "Transcribing…" after). Ctrl+R still toggles it.
- Personal mode shows a lock badge in the title row in a distinct colour, and the text box
  border takes the same colour, so it can't be missed.

### Check-in window

- Header: screen title and progress dots for the screens (replaces "Step 3 of 5").
- **Choices as chips:** every radio group (Did you?, card decisions, conflict choices,
  stalled, unshown, personal, held settings) becomes a row of pill buttons; the selected one
  fills with the accent colour. Keyboard: Tab between rows, arrows within a row, Space picks.
- **Daily note cards, one per screen:** "Note 2 of 6" under the title. The card shows the
  note, its date, urgency line, Claude's take, related notes, "Could go together with", any
  conflict with its own chips, and the four decision chips (Make it my next thing, Done
  already, Later, Let go) at the bottom. Later is pre-selected, as now.
  - Picking a decision chip moves to the next note, unless the card has a conflict; then it
    never auto-advances and the owner presses Next. Leaving a conflict untouched saves it as
    "Decide on Sunday", as now. Nothing new is forced. *(Builder's call, from the check.)*
  - Auto-advance hangs off the chip click, not off the answer variable, so prefilled answers
    and tests that set variables don't move screens.
  - Back goes to the previous note; past the first note it goes to the previous screen.
  - Critical notes come first, as now, with the urgency line in the warning colour.
- Brief: a single card with the brief text, larger body type.
- Did you?: chips for Yes / Partly / No, none selected until picked (fixes the bug).
- Weekly lists (stalled, unshown, personal) stay as scrolling lists of cards with chips;
  they're reviews, not decisions one by one.
- Forced behaviour unchanged: on top, closing shows "Answer to close…", one Snooze.

### Preparing box

- A small rounded card with a progress spinner and "Reading your notes…" (daily with a key)
  or "Preparing your check-in…"; Cancel stays for on-demand check-ins only.

## Decided

- Approach 1, with `sv-ttk` and `darkdetect`.
- Dark/light read once per window from Windows.
- One note card per screen with auto-advance on a decision chip (not on conflict chips).
- Mic button inside the text box replaces "Record".

## Calls made after the builder check

- **Smallest screen it must fit:** 1366×768 at 150% scaling (about 510 logical pixels of
  height for the window body). A note card's content scrolls inside the card when it doesn't
  fit; chip rows wrap onto a second line rather than clipping. The fit test uses that size.
- **Light and dark testing:** theme detection is a small function the window calls (default
  `darkdetect`), which tests replace to force light or dark. Screenshots of each screen in
  both modes are taken on Linux under xvfb during the build and sent to the owner.
- **What "Windows 11 look" is judged against:** the owner's own eyes, on their PC. The build
  ends with an explicit "owner looks at it" step after it's installed; the visual result is
  not counted as verified before that.

## Left to the builder

- How the chip, rounded box and dots are drawn (canvas or styled frames), and the exact
  colours, radii and spacing within the Windows 11 look.
- Whether the theme is applied once per Tk root or per window.
- The spinner's form.
- Test changes: the existing window tests drive the answer variables (`result_var`,
  `card_vars`, …); keep those names so the tests keep their meaning, and add tests for
  one-card navigation, auto-advance, the conflict hold, no pre-selected "Did you?", and a
  high-DPI fit check per screen. Add screenshots of each screen in light and dark to the
  manual checklist.
