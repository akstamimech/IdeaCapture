# Check-in That Reads Your Notes: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the daily check-in read all open shared notes, brief the user on them, rate their urgency, and ask about at most five of them (plus critical ones), each ending in a decision.

**Architecture:** One new Claude call (`Advisor.read_notes`) per check-in returns a brief, per-thought urgency/take, groups and conflicts. A pure selector (`cards.py`) picks the day's cards from those ratings, falling back to ratings saved on the thoughts when Claude is unreachable. `checkin_flow` builds and applies the plan; `checkin_window` gains brief, cards and weekly "Not shown this week" screens.

**Tech Stack:** Python 3.12, tkinter, PyYAML, anthropic SDK, pytest (Tk tests under `xvfb-run`).

**Spec:** Claude Doc "Idea Vault check-in design", revised 2026-12-18 (rev 24), https://claude.ai/artifact/CX8YkwhoD24SybUJzv9SED. Read its Daily check-in, Weekly review, How Claude is used, Data and Calls sections.

## Global Constraints

- Personal thoughts never reach Claude or the index; `guard_private` stays the backstop. Personal thoughts get none of the fields Claude sets.
- Daily cards: at most 5, plus critical ones, at most 3 more.
- Card slots in order: *soon* (and new thoughts that contradict something), new since the last check-in, longest without being shown.
- Urgencies: `critical`, `soon`, `someday`, `none`.
- **Later** sets `later_until` = today + 7 days; it never quiets a *soon* or *critical* thought.
- Card decisions: **Make it my next thing**, **Done already**, **Later**, **Let go**.
- Daily read: at most 80 open thoughts (all *soon*/*critical* first, then newest), each cut to 300 characters; model `claude-sonnet-5-5`. Concrete step stays `claude-haiku-5-5`.
- Claude unreachable: no brief; cards from saved ratings; unrated thoughts count as `none`.
- New thought fields: `urgency`, `urgency_reason`, `urgency_rated`, `last_shown`, `later_until`.
- The brief is saved in the day's check-in record.
- Tone rule unchanged: no praise, streaks or idea counts (`advisor.SYSTEM`).

## Review Focus

1. **Claude returns ids it wasn't sent, bad urgencies or broken JSON:** unknown ids dropped, bad urgency → `none`, broken reply → `None` and the check-in falls back. Test: `test_read_notes_drops_unknown_ids_and_bad_urgency` (Task 1).
2. **Offline check-in:** saved ratings still pick the cards, no brief. Test: `test_prepare_daily_offline_uses_saved_ratings` (Task 3).
3. **A personal thought anywhere near the read:** never in the payload, never rated. Test: `test_prepare_daily_never_sends_personal_to_read_notes` (Task 3).
4. **Over 80 open thoughts:** payload capped, *soon*/*critical* kept first. Test: `test_notes_payload_caps_at_80_keeping_urgent` (Task 1).
5. **Reopening today's check-in:** cards still open come back with today's answers filled in; answering twice leaves one record with the latest decisions. Test: `test_redo_daily_keeps_one_record_with_latest_card_decisions` (Task 4).

---

## File Structure

| File | Change |
| --- | --- |
| `advisor.py` | `Rating`, `NotesRead`, `build_notes_payload`, `Advisor.read_notes`, `read_model` |
| `cards.py` (new) | Pure card selection |
| `checkin_flow.py` | `Card`; `DailyPlan` gains `brief`, `cards`, `commitment_thought`; `WeeklyPlan` gains `unshown`; `Answers` gains `cards`, `unshown`; prepare/apply changes |
| `checkins.py` | `DailyRecord.brief` |
| `checkin_window.py` | brief, cards and unshown screens; "from:" on Did you? |
| `idea_capture.py` | `read_model` setting, passed to `Advisor` |
| `README.md`, `tests/manual_checklist.md` | Describe the new check-in |

### Task 1: Claude reads the notes

**Files:** Modify `advisor.py`; Test `tests/test_advisor.py`

**Interfaces:**
- Produces:
  - `URGENCIES = ("critical", "soon", "someday", "none")`, `MAX_OPEN = 80`, `MAX_CHARS = 300`
  - `@dataclass Rating: urgency: str; reason: str; take: str`
  - `@dataclass NotesRead: brief: str; ratings: dict[str, Rating]; groups: list[tuple[list[str], str]]; conflicts: list[Conflict]`
  - `build_notes_payload(open_thoughts: list[Thought], related: dict[str, list[Thought]], commitment: str | None, directions: list[tuple[str, str]], today: date) -> dict` with keys `today` (ISO), `open` (`[{"id","text","date","days_open","status","urgency","last_decision"}]`), `related` (`[{"ref","text","status"}]`), `commitment`, `directions`
  - `Advisor(api_key, daily_model="claude-haiku-5-5", weekly_model="claude-sonnet-5-5", client=None, read_model="claude-sonnet-5-5")`
  - `Advisor.read_notes(open_thoughts, related, commitment, directions, today) -> NotesRead | None`

- [ ] **Step 1: Write the failing tests**
  - `test_notes_payload_caps_at_80_keeping_urgent`: 90 open thoughts, 3 with `urgency: soon`, 1 `critical`, all older than the rest → payload has 80 entries, includes all 4 urgent ids, the rest are the newest 76; a 400-character text arrives as 300.
  - `test_read_notes_rejects_private`: any private thought in `open_thoughts` or `related` → `PrivacyError`, client never called.
  - `test_read_notes_parses_reply`: reply `{"brief":"B","thoughts":[{"id":"a","urgency":"soon","reason":"R","take":"T"}],"groups":[{"ids":["a","b"],"why":"same errand"}],"conflicts":[{"new_id":"a","other_ref":"thought:b","advice":"Lean a"}]}` with `a`, `b` open → `NotesRead("B", {"a": Rating("soon","R","T")}, [(["a","b"], "same errand")], [Conflict("a","thought:b", <b text>, "Lean a", <a text>)])`.
  - `test_read_notes_drops_unknown_ids_and_bad_urgency`: ids not sent are dropped from ratings, groups and conflicts; `"urgency":"asap"` → `"none"`; a group left with fewer than 2 ids is dropped; reply `"not json"` or a raised exception → `None`.
  - `test_read_notes_uses_read_model`: the call uses `claude-sonnet-5-5`, `max_tokens=2000`, system `SYSTEM`.
- [ ] **Step 2:** `python -m pytest tests/test_advisor.py -q` → FAIL (names missing).
- [ ] **Step 3: Implement** in `advisor.py`. Prompt: Claude reads the open notes like a sharp friend; for each it returns urgency with a one-line reason and a one-line take on it; groups of thoughts that could be acted on together; today's notes that contradict an earlier one or a direction; a 2 to 4 sentence brief of what the person has been thinking about. JSON only, in the shape above. `related` refs are `thought:<id>`; directions refs as in `build_conflict_payload`.
- [ ] **Step 4:** `python -m pytest tests -q` → PASS.
- [ ] **Step 5:** `git commit -am "Claude reads open notes: brief, urgency, groups, conflicts"`

### Task 2: Pick the day's cards

**Files:** Create `cards.py`; Test `tests/test_cards.py`

**Interfaces:**
- Consumes: `vault.Thought`
- Produces: `select_cards(open_thoughts: list[Thought], urgency: dict[str, str], new_ids: set[str], conflict_ids: set[str], today: date, max_cards: int = 5, max_extra_critical: int = 3) -> list[Thought]` — critical first (oldest first, at most 3), then the regular cards in slot order. `urgency` maps id → urgency (missing = `none`).

- [ ] **Step 1: Write the failing tests** (thoughts built in-memory like `tests/test_echoes.py`):
  - `test_critical_always_shown_up_to_three_extra`: 5 critical + 6 soon → 3 critical + 5 soon = 8 cards, critical first.
  - `test_slot_order_soon_then_new_then_longest_ignored`: 2 soon, 2 new, 3 old never shown → soon, soon, new, new, oldest-ignored.
  - `test_conflicting_new_thought_counts_as_soon`: a new thought in `conflict_ids` lands in the soon slots ahead of other new ones.
  - `test_later_holds_someday_but_not_soon`: `later_until` after today excludes a someday thought from the ignored slots but not a soon one; on that date it is eligible again.
  - `test_longest_ignored_uses_last_shown_then_created`: shown 10 days ago beats shown 2 days ago; never shown counts from its creation date.
  - `test_no_duplicates_and_empty_input`: a soon thought that is also new appears once; `[]` → `[]`.
- [ ] **Step 2:** `python -m pytest tests/test_cards.py -q` → FAIL.
- [ ] **Step 3: Implement** `cards.py`. Dates read with the same tolerance as `checkin_flow._as_date` (bad values → ignored).
- [ ] **Step 4:** `python -m pytest tests -q` → PASS.
- [ ] **Step 5:** `git add cards.py tests/test_cards.py && git commit -m "Pick the day's check-in cards"`

### Task 3: Prepare the daily check-in from the read

**Files:** Modify `checkin_flow.py`, `checkins.py`; Test `tests/test_checkin_flow.py`, `tests/test_checkins.py`

**Interfaces:**
- Consumes: Task 1 `Advisor.read_notes`, `Rating`, `NotesRead`; Task 2 `select_cards`
- Produces:
  - `@dataclass Card: thought: Thought; urgency: str; reason: str; take: str; related: list[tuple[Thought, str]]; conflicts: list[Conflict]; together: list[Thought]; together_why: str = ""` — `related` labels: `"similar"` or `"let go on <date>"`; `together`: the other thoughts in its group, `together_why` the group's reason
  - `DailyPlan` adds `brief: str | None = None`, `cards: list[Card] = []`, `commitment_thought: Thought | None = None` (keeps `echoes`, `conflicts`, `new` for apply)
  - `DailyRecord` adds `brief: str | None = None` (serialized; old records load with `None`)

Rules for `prepare_daily`: open = shared with status `open` or `started`. `new` keeps its current rule. `related` for each new thought = `index.nearest(t, 5, t.day)`, let-go included. Call `advisor.read_notes(open, related, commitment step, last 4 direction lines, today)`. When it returns, write `urgency`, `urgency_reason`, `urgency_rated` (today) onto each rated thought whose rating changed, via `update_thought`. Effective urgency = fresh rating, else saved, else `none`. `conflict_ids` = new ids with a conflict. `plan.conflicts` = all conflicts (as now, for apply). `commitment_thought` = `find_thought(root, commitment.thought_id)` when set. `find_conflicts` is no longer called for the daily check-in.

- [ ] **Step 1: Write the failing tests** (fake advisor gains `read_notes`):
  - `test_prepare_daily_builds_cards_with_brief_and_ratings`: 3 open thoughts, fake read rates one `soon` with a take → `plan.brief`, that card first with its take and reason, ratings saved on the file (`urgency`, `urgency_reason`, `urgency_rated`).
  - `test_prepare_daily_offline_uses_saved_ratings`: `read_notes` returns `None`; a thought saved with `urgency: critical` is the first card; `plan.brief is None`.
  - `test_prepare_daily_never_sends_personal_to_read_notes`: personal thought today; nothing the fakes receive is private; it is in `plan.personal`.
  - `test_cards_carry_related_conflicts_and_groups`: a new thought with a let-go neighbour gets `("let go on 2026-12-01")`; its conflict appears on its card; a group of two puts each in the other's `together`.
  - `test_done_and_let_go_are_not_read_or_shown`.
  - `test_commitment_thought_is_found`.
  - In `test_checkins.py`: `test_daily_record_keeps_brief` (round trip) and `test_old_daily_record_without_brief_loads`.
- [ ] **Step 2:** `python -m pytest tests -q` → the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** `python -m pytest tests -q` → PASS (update older daily tests whose fake advisor lacks `read_notes`).
- [ ] **Step 5:** `git commit -am "Prepare the daily check-in from Claude's read of open notes"`

### Task 4: Apply card decisions

**Files:** Modify `checkin_flow.py`; Test `tests/test_checkin_flow.py`

**Interfaces:**
- Produces: `Answers.cards: dict[str, str]` (thought id → `next`, `done`, `later`, `let_go`); `CARD_DECISIONS = ("next", "done", "later", "let_go")`.

`apply_daily` additions, after the existing steps 1 to 3: every card's thought gets `last_shown` = today; `done` → status `done`; `let_go` → status `let_go`; `later` → `later_until` = today + 7; `next` → nothing (the window offers it as the next one thing; choosing it marks it started via the existing rule). Each decision recorded as `{"kind": "card", "thought": id, "decision": d}`. The record stores `plan.brief`.

- [ ] **Step 1: Write the failing tests:**
  - `test_card_decisions_update_thoughts`: done, let_go, later (later_until = 2026-12-22 for 2026-12-15), next; all four get `last_shown`.
  - `test_redo_daily_keeps_one_record_with_latest_card_decisions`.
  - `test_brief_is_saved_in_record`.
  - `test_card_answer_for_unknown_id_is_ignored`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** `python -m pytest tests -q` → PASS.
- [ ] **Step 5:** `git commit -am "Apply card decisions and save the brief"`

### Task 5: Weekly "Not shown this week"

**Files:** Modify `checkin_flow.py`; Test `tests/test_checkin_flow.py`

**Interfaces:**
- Produces: `WeeklyPlan.unshown: list[Thought] = []` (open shared thoughts created before today whose `last_shown` is missing or before the week's Monday, oldest first); `Answers.unshown: dict[str, str]` (`keep`, `done`, `let_go`).

- [ ] **Step 1: Failing tests:** `test_weekly_lists_thoughts_not_shown_this_week` (shown Tuesday → absent; shown last week or never → present; done → absent); `test_apply_weekly_unshown_decisions` (done/let_go set status, keep changes nothing, recorded as `{"kind": "unshown", ...}`).
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** `python -m pytest tests -q` → PASS.
- [ ] **Step 5:** `git commit -am "Weekly review lists what the daily cards skipped"`

### Task 6: The window

**Files:** Modify `checkin_window.py`; Test `tests/test_checkin_window.py`

**Interfaces:**
- Consumes: `Card`, `DailyPlan.brief/cards/commitment_thought`, `WeeklyPlan.unshown`, `Answers.cards/unshown`
- Produces: `CheckinWindow.card_vars: dict[str, tk.StringVar]` (default `"later"`), `unshown_vars` (default `"keep"`); screens `brief`, `cards`, `unshown`.

Daily screen order: `brief` (if any), `yesterday`, `cards` (if any), `next`, `personal`. Weekly keeps its screens and adds `unshown` before `next`. Titles: `brief` "What you've been thinking about", `cards` "Your notes", `unshown` "Not shown this week". Each card shows: the thought, its weekday and date, urgency in words when not `none` ("Soon: <reason>"), Claude's take, related lines, "Could go together with: …", each conflict with Claude's advice and the four existing conflict options, then the four decisions. Prefill: `card` decisions from `plan.existing` fill `card_vars`. "Did you?" shows `from: '<first 60 chars of the thought>', <weekday>` when `commitment_thought` is set. Picking **Make it my next thing** on a card calls `pick_candidate` for it; the next screen lists cards marked next before started thoughts.

- [ ] **Step 1: Failing tests:** `test_daily_screens_with_brief_and_cards`; `test_card_decisions_collected_with_later_default`; `test_make_it_next_picks_candidate` (next_var = thought text, next_thought_id = its id); `test_did_you_names_the_source_thought`; `test_weekly_unshown_screen_and_answers`; `test_cards_screen_fits_at_high_dpi` (as the existing next-screen test, with 8 cards scrolls instead of clipping).
- [ ] **Step 2:** `xvfb-run -a python -m pytest tests/test_checkin_window.py -q` → FAIL. **Step 3:** implement (cards in the existing `ScrollArea`). **Step 4:** full suite under xvfb → PASS. Look at a screenshot of the cards screen.
- [ ] **Step 5:** `git commit -am "Check-in window: brief, note cards and weekly catch-up"`

### Task 7: Wire it in and document

**Files:** Modify `idea_capture.py`, `README.md`, `tests/manual_checklist.md`; Test `tests/test_app_config.py`

- [ ] **Step 1: Failing test:** `test_new_install_defaults` also asserts `d["read_model"] == "claude-sonnet-5-5"`; `test_load_config_adds_missing_settings_and_keeps_user_values` asserts `read_model` is added.
- [ ] **Step 2:** run → FAIL. **Step 3:** add `"read_model": "claude-sonnet-5-5"` to `DEFAULT_CONFIG` and pass `read_model=cfg.get("read_model", …)` to `Advisor` in `_prepare_worker`. README "Check-ins" section describes the brief, five cards plus critical, the four decisions and the weekly catch-up; checklist adds: brief appears, a haircut-style note rated soon keeps returning, offline check-in still shows cards.
- [ ] **Step 4:** `python -m pytest tests -q` and `xvfb-run -a /usr/bin/python3.12 -m pytest tests -q` → PASS.
- [ ] **Step 5:** `git commit -am "Wire the note-reading check-in into the app"`
