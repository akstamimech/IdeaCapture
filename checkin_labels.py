"""The check-in's wording and screen order, shared by the laptop window and the phone.

No Tk here, so the phone (phone_bridge.py) can import it. Change wording here and both
devices change together.
"""
from __future__ import annotations

TITLES = {
    "brief": "What you've been thinking about",
    "direction": "This week's direction",
    "yesterday": "Your last one thing",
    "stalled": "Started, but not moving",
    "decisions": "Ideas that came back",
    "cards": "Your notes",
    "changes": "Settings changes on hold",
    "unshown": "Not shown this week",
    "next": "Your next one thing",
    "personal": "Personal thoughts (never sent to Claude)",
}

CARD_OPTIONS = [("next", "Make it my next thing"), ("done", "Done already"), ("later", "Later"), ("let_go", "Let go")]
URGENCY_WORDS = {"critical": "Critical", "soon": "Soon", "someday": "Someday"}
RESULT_OPTIONS = [("yes", "Yes"), ("partly", "Partly"), ("no", "No")]
STALLED_OPTIONS = [("continue", "Keep going"), ("done", "Done"), ("let_go", "Let go"), ("later", "Decide later")]
ECHO_OPTIONS = [("start", "Start it"), ("later", "Later"), ("let_go", "Let go")]
UNSHOWN_OPTIONS = [("keep", "Keep"), ("done", "Done already"), ("let_go", "Let go")]
PERSONAL_OPTIONS = [("keep", "Keep private"), ("share", "Share with Claude"), ("let_go", "Let go")]
CHANGE_OPTIONS = [("confirm", "Still want it"), ("drop", "Drop it"), ("later", "Decide next week")]

TEXTS = {
    "brief_next": "Next: the notes worth a decision today.",
    "you_said": "You said you'd:",
    "set_on": "Set on",
    "from": "from:",
    "did_you": "Did you?",
    "idea_done": "The idea itself is done",
    "note_optional": "A line about it (optional)",
    "started_on": "Started on",
    "came_up_again": "Came up again in",
    "like_earlier": "Like an earlier idea",
    "like_idea_you": "Like an idea you",
    "you_let_go_on": "you let this go on",
    "point_different": "These point different ways",
    "new": "New:",
    "earlier": "Earlier:",
    "follow_new": "Follow the new one",
    "follow_this": "Follow this one",
    "keep_earlier": "Keep the earlier one",
    "keep_both": "Keep both",
    "decide_later": "Decide later",
    "decide_sunday": "Decide on Sunday",
    "points_from": "Points a different way from",
    "claude": "Claude:",
    "both_note": "If keeping both: how they fit",
    "together": "Could go together with:",
    "note_n_of": "Note {n} of {total}",
    "unshown_intro": "Open notes the daily check-ins didn't get to this week.",
    "changes_intro": ("You asked for these, but they make check-ins easier to avoid, so they wait "
                      "14 days and need a yes in two weekly reviews."),
    "asked_on": "Asked for on",
    "pick_one": "Pick one, or type something new.",
    "one_small_step": "One small next step",
    "make_concrete": "Make it concrete",
    "step_label": "The step you're committing to (edit freely)",
    "personal_intro": "Only you see these. Nothing here goes to Claude.",
    "conflict_blocked": ("This note points a different way from another one. Choose above, "
                         "or press Next to decide on Sunday."),
    "missing_result": "Did you do it? Pick yes, partly or no.",
    "missing_next": "Pick or type your next one thing.",
    "type_next_first": "Type your next one thing first.",
    "making_concrete": "Making it concrete…",
    "save_failed": "Couldn't save your check-in. Your answers are still here; try Finish again in a moment.",
}


def conflict_options(first: str, later: str) -> list[tuple[str, str]]:
    return [("new", first), ("old", TEXTS["keep_earlier"]), ("both", TEXTS["keep_both"]), ("defer", later)]


def screen_names(plan, weekly: bool) -> list[str]:
    """Which screens a check-in shows, in order."""
    cards = [] if weekly else plan.cards
    echo_items = plan.circling if weekly else plan.echoes
    conflicts = plan.deferred if weekly else [c for card in cards for c in card.conflicts]
    out = []
    if not weekly and plan.brief:
        out.append("brief")
    if weekly and plan.direction:
        out.append("direction")
    if plan.commitment is not None:
        out.append("yesterday")
    if weekly and plan.stalled:
        out.append("stalled")
    if weekly and (echo_items or conflicts):
        out.append("decisions")
    if cards:
        out.append("cards")
    if getattr(plan, "held_changes", None):  # daily too, after a review done on the phone
        out.append("changes")
    if weekly and plan.unshown:
        out.append("unshown")
    out.append("next")
    if plan.personal:
        out.append("personal")
    return out
