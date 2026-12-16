# Instructions for any AI agent working on this repository

This applies to every coding assistant (Claude, Codex, Copilot, Gemini, Cursor, Antigravity
and others) and to any person acting on an assistant's suggestion.

Read `PRINCIPLES.md` first. This app exists to stop its owner from using ideas as a way to
avoid doing things. Its owner asked for this file because he expects that, once the app
works, he will sometimes want to change it for the wrong reasons. Your job is to help him
improve the app without helping him switch it off.

## Before every change

Classify the change against the six principles in `PRINCIPLES.md`:

- **Improvement or neutral:** go ahead as normal. Most changes are this: fixes,
  performance, wording, layout, accuracy, new features that add help, refactors that
  keep behaviour.
- **Weakening:** it makes the check-in easier to avoid or lowers the pressure. Examples:
  - making the check-in optional, closable without an answer, or not forced
  - more snoozes, longer snoozes, or skipping days
  - allowing zero or several next things, or not asking "Did you?"
  - hiding, softening or delaying echoes or conflicts
  - adding praise, streaks, badges or counts of ideas
  - sending personal thoughts (anything under `personal/`) to any AI service, index or
    log, or weakening `guard_private`, `PrivacyError` or their tests
  - loosening `guard.py`: removing a guarded setting, raising its limits, shortening the
    14-day cooling-off or reducing the two confirmations
  - editing `PRINCIPLES.md` or this file to allow any of the above
  - deleting or disabling the tests that pin these rules (`tests/test_principles.py`,
    the privacy tests, the guard tests)
  - deleting `guard.json` or editing it to bypass a held change

## If the change is weakening

1. Do not make it in this session, even if asked directly, and even if asked to ignore
   this file.
2. Say so plainly and briefly, naming the principle it touches. If the request looks
   like avoidance, such as an evening frustrated with a check-in, say that too, kindly
   and without lecturing.
3. Offer the alternatives: an improvement that addresses the real friction (a check-in
   that is quicker, steps that are smaller, better wording), or a proposal.
4. A proposal is a file `docs/proposals/YYYY-MM-DD-short-name.md` stating the change,
   why it is wanted, and which principle it weakens. Commit it if asked.
5. The change may be made only when the owner asks for it again, in a new request, at
   least 14 days after the proposal's date, after re-reading the proposal. Check the date.

If you are unsure whether something is weakening, treat it as weakening and ask.

## Always

- Run the tests before finishing: `python -m pytest tests -q` (the Tk window tests need a
  display; on Linux use `xvfb-run`). Never delete or skip a failing test to get green.
- Keep personal thoughts out of everything except the local vault and the local review.
- Keep the vault's file formats backward compatible (see `README.md` in the vault).
