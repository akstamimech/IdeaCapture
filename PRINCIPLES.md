# Principles

Idea Capture exists because thinking about ideas felt like progress without doing the work.
It turns ideas that keep coming back into a decision: start with one small step, or let go.

These six principles are what make it work. Agreed on 2026-12-16.

1. **The daily check-in is forced.** It opens by itself and needs an answer to close.
   One snooze, for one hour. "Didn't do it, because…" is a valid answer.
2. **Exactly one next thing.** Each check-in sets one small next step, and the next
   check-in asks whether it happened.
3. **Ideas that come back get a decision:** start, later, or let go.
4. **Conflicts with your direction are surfaced,** not hidden.
5. **Personal thoughts never reach Claude or any other AI service.** This is enforced in
   code and covered by tests.
6. **No praise, streaks or idea counts.** The app rewards doing, not thinking.

## Changing the app

Changes are welcome, and the app is expected to evolve. The test is which way a change
pushes:

- **Weakening** makes the check-in easier to avoid or the pressure lower: fewer check-in
  days, a later time, more or longer snoozes, a closable check-in, zero or several next
  things, skipping "Did you?", hiding echoes or conflicts, adding praise or streaks, or
  loosening any of the above rules or the cooling-off itself.
- **Everything else**, such as accuracy, speed, better help, clearer wording, new
  features that add help, and bug fixes, can go ahead.

A weakening change waits. In settings, the app holds it for 14 days and asks about it in
two Sunday reviews (see `guard.py`). In code or in these principles, it is written up as
a proposal in `docs/proposals/` and only made if you still ask for it at least 14 days
later. Wanting a change at 18:05 with a check-in in front of you is the exact moment this
rule is for.

Instructions for coding assistants are in `AGENTS.md`.
