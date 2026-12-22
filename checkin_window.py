"""The check-in window: one short screen at a time, forced or on demand.

Forced means an answer is required: the window stays on top, closing does nothing, and it
can be snoozed once (when the caller allows). On demand it closes without saving.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from typing import Callable

from tkinter import ttk

from checkin_flow import Answers, DailyPlan, WeeklyPlan

import theme
from theme import font
from widgets import ChipRow, Dots, RoundedBox, ScrollArea, scaled

WRAP = 520       # text width at 100% scaling
CARD_WRAP = 480
LIST_HEIGHT = 300
CARD_HEIGHT = 250
SETTLE = 0.4      # seconds a new note's chips ignore clicks (double-click guard)
TASKBAR, TITLE_BAR, MARGIN = 48, 32, 8  # at 100% scaling
MAX_HEIGHT = 480  # the window's tallest, at 100% scaling (720 px at 150%)
STEP_LINES, MIN_STEP_LINES = 4, 2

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


class CheckinWindow(tk.Toplevel):
    def __init__(self, master: tk.Misc, plan: DailyPlan | WeeklyPlan, *, forced: bool, can_snooze: bool,
                 on_done: Callable[[Answers], None], on_snooze: Callable[[], None],
                 make_step: Callable[[str, str | None], str]):
        super().__init__(master)
        self.plan = plan
        self.weekly = isinstance(plan, WeeklyPlan)
        self.forced = forced
        self.on_done = on_done
        self.on_snooze = on_snooze
        self.make_step = make_step
        self._results: queue.Queue = queue.Queue()
        self._picked: tuple[str, str] | None = None
        self._syncing = False  # set while the window itself moves a card's answer

        # -- answer state (exists before any screen is drawn) ------------------
        self.result_var = tk.StringVar(self, "")
        self.note_var = tk.StringVar(self, "")
        self.idea_done_var = tk.BooleanVar(self, False)
        self.next_var = tk.StringVar(self, "")
        self.step_var = tk.StringVar(self, "")
        # Daily: echoes and conflicts are shown on the note cards, so only card conflicts get a choice.
        self.echo_vars = {i.thought.id: tk.StringVar(self, "later") for i in self._echo_items()} if self.weekly else {}
        self.conflict_vars = {(c.new_id, c.other_ref): tk.StringVar(self, "defer") for c in self._conflicts()}
        self.conflict_notes = {k: tk.StringVar(self, "") for k in self.conflict_vars}
        self.stalled_vars = {t.id: tk.StringVar(self, "later") for t in getattr(plan, "stalled", [])}
        self.personal_vars = {t.id: tk.StringVar(self, "keep") for t in plan.personal}
        self.change_vars = {key: tk.StringVar(self, "later") for key, _, _ in getattr(plan, "held_changes", [])}
        self.card_vars = {c.thought.id: tk.StringVar(self, "later") for c in self._cards()}
        self.unshown_vars = {t.id: tk.StringVar(self, "keep") for t in getattr(plan, "unshown", [])}
        self.next_var.trace_add("write", self._next_edited)
        self._prefill()
        for tid, var in self.card_vars.items():
            var.trace_add("write", lambda *_, tid=tid: self._card_changed(tid))

        self.screens = self._screen_list()
        self.index = 0
        self.card_index = 0  # the cards screen shows one note at a time
        self._auto_advanced = False

        # -- chrome -------------------------------------------------------------
        self.title("Weekly review" if self.weekly else "Daily check-in")
        self.palette = p = theme.apply_theme(self)
        self.chip_rows: dict[str, ChipRow] = {}
        self.resizable(False, False)
        outer = tk.Frame(self, bg=p.bg, padx=scaled(self, 22), pady=scaled(self, 18))
        outer.pack(fill="both", expand=True)
        top = tk.Frame(outer, bg=p.bg)
        top.pack(fill="x", pady=(0, scaled(self, 12)))
        self.heading = tk.Label(top, bg=p.bg, fg=p.ink, font=font("title"), anchor="w")
        self.heading.pack(side="left")
        self.dots = Dots(top, len(self.screens), 0, p)
        self.dots.pack(side="right")
        self._spacer = tk.Frame(outer, bg=p.bg, width=scaled(self, 560), height=0)  # keeps the width steady
        self._spacer.pack()
        self.body = tk.Frame(outer, bg=p.bg)
        self.body.pack(fill="both", expand=True)
        self.message = tk.Label(outer, bg=p.bg, fg=p.warn, font=font("small"), anchor="w",
                                wraplength=scaled(self, WRAP), justify="left")
        self.message.pack(fill="x", pady=(scaled(self, 8), 0))

        row = tk.Frame(outer, bg=p.bg)
        row.pack(fill="x", pady=(scaled(self, 10), 0))
        self.snooze_button = None
        if forced and can_snooze:
            self.snooze_button = self._button(row, "Snooze 1 hour", self._snooze, quiet=True)
            self.snooze_button.pack(side="left")
        if not forced:
            self._button(row, "Close", self.close_request, quiet=True).pack(side="left")
        self.next_button = self._button(row, "Next", lambda: self.go(1))
        self.next_button.pack(side="right")
        self.back_button = self._button(row, "Back", lambda: self.go(-1), quiet=True)
        self.back_button.pack(side="right", padx=(0, 8))

        self.protocol("WM_DELETE_WINDOW", self.close_request)
        self.bind("<Escape>", lambda e: self.close_request())
        if forced:
            self.attributes("-topmost", True)
        self._steady_width()
        self._show()
        self._center()
        self.lift()
        self.focus_force()
        self.after(50, self._poll)

    # -- plan helpers -----------------------------------------------------------
    def _echo_items(self):
        return self.plan.circling if self.weekly else self.plan.echoes

    def _conflicts(self):
        if self.weekly:
            return self.plan.deferred
        return [c for card in self._cards() for c in card.conflicts]

    def _cards(self):
        return [] if self.weekly else self.plan.cards

    def _screen_list(self) -> list[str]:
        out = []
        if not self.weekly and self.plan.brief:
            out.append("brief")
        if self.weekly and self.plan.direction:
            out.append("direction")
        if self.plan.commitment is not None:
            out.append("yesterday")
        if self.weekly and self.plan.stalled:
            out.append("stalled")
        if self.weekly and (self._echo_items() or self._conflicts()):
            out.append("decisions")
        if self._cards():
            out.append("cards")
        if getattr(self.plan, "held_changes", None):  # daily too, after a review done on the phone
            out.append("changes")
        if self.weekly and self.plan.unshown:
            out.append("unshown")
        out.append("next")
        if self.plan.personal:
            out.append("personal")
        return out

    def _prefill(self) -> None:
        rec = self.plan.existing
        if rec is None:
            return
        if rec.yesterday:
            self.result_var.set(rec.yesterday.get("result") or "")
            self.note_var.set(rec.yesterday.get("note") or "")
            self.idea_done_var.set(bool(rec.yesterday.get("idea_done")))
        if rec.next:
            if rec.next.thought_id:
                self._picked = (rec.next.thought_id, rec.next.text)
            self.next_var.set(rec.next.text)
            self.step_var.set(rec.next.step)
        for d in rec.decisions:
            if d.get("kind") == "echo" and d.get("thought") in self.echo_vars:
                self.echo_vars[d["thought"]].set(d["decision"])
            elif d.get("kind") == "conflict" and (d.get("new"), d.get("old")) in self.conflict_vars:
                key = (d["new"], d["old"])
                self.conflict_vars[key].set(d["decision"])
                self.conflict_notes[key].set(d.get("note") or "")
            elif d.get("kind") == "stalled" and d.get("thought") in self.stalled_vars:
                self.stalled_vars[d["thought"]].set(d["decision"])
            elif d.get("kind") == "card" and d.get("thought") in self.card_vars:
                self.card_vars[d["thought"]].set(d["decision"])

    # -- widgets ------------------------------------------------------------------
    def _button(self, parent, text, command, quiet=False):
        p = self.palette
        bg, fg = (p.chip, p.chip_ink) if quiet else (p.accent, p.accent_ink)
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0, font=font("body"),
                         padx=scaled(self, 16), pady=scaled(self, 5), bg=bg, fg=fg, activebackground=bg,
                         activeforeground=fg, cursor="hand2", highlightthickness=0,
                         disabledforeground=p.quiet)

    def _label(self, parent, text, role="body", fg=None, wrap=WRAP, **kw):
        bg = kw.pop("bg", None) or parent.cget("bg")
        return tk.Label(parent, text=text, bg=bg, fg=fg or self.palette.ink, font=font(role), anchor="w",
                        justify="left", wraplength=scaled(self, wrap), **kw)

    def _quiet(self, parent, text, wrap=CARD_WRAP, **kw):
        return self._label(parent, text, role="small", fg=self.palette.quiet, wrap=wrap, **kw)

    def _chips(self, parent, key, var, options, on_pick=None, settle=0.0):
        row = ChipRow(parent, var, options, self.palette, on_pick=on_pick, width=CARD_WRAP,
                      bg=parent.cget("bg"), settle=settle)
        self.chip_rows[key] = row
        return row

    def _card(self, parent):
        box = RoundedBox(parent, self.palette, bg=parent.cget("bg"))
        box.pack(fill="x", pady=(0, scaled(self, 8)))
        return box.inner

    def _entry(self, parent, var):
        p = self.palette
        return tk.Entry(parent, textvariable=var, font=font("body"), relief="flat", bg=p.chip, fg=p.ink,
                        insertbackground=p.ink, highlightthickness=1, highlightbackground=p.border,
                        highlightcolor=p.accent)

    def _list(self, body):
        area = ScrollArea(body, self.palette, LIST_HEIGHT)
        area.pack(fill="both", expand=True)
        self._area = area
        return area.inner

    # -- fitting the screen ---------------------------------------------------------
    def _screen_height(self) -> int:
        return self.winfo_screenheight()

    def _bottom_limit(self) -> int:
        """Lowest y the window's top may take so the title bar, window and taskbar all fit."""
        return self._screen_height() - scaled(self, TASKBAR + TITLE_BAR + MARGIN) - self.winfo_reqheight()

    def _steady_width(self) -> None:
        """Draw every screen once, unseen, and keep the window as wide as the widest, so it
        doesn't change width between screens (fonts differ between PCs)."""
        index, card_index = self.index, self.card_index
        widest = 0
        for i, name in enumerate(self.screens):
            self.index = i
            for c in range(len(self._cards()) if name == "cards" else 1):
                self.card_index = c
                self.chip_rows, self._area = {}, None
                getattr(self, f"_screen_{name}")(self.body)
                self.update_idletasks()
                widest = max(widest, self.body.winfo_reqwidth())
                for child in self.body.winfo_children():
                    child.destroy()
        self.index, self.card_index = index, card_index
        self._spacer.configure(width=max(scaled(self, 560), widest))

    def _fit_screen(self) -> None:
        """Shrink the scrolling part (or the step box) if the window is too tall for the screen
        or for MAX_HEIGHT, and keep the window on screen."""
        self.update_idletasks()
        available = min(self._screen_height() - scaled(self, TASKBAR + TITLE_BAR + MARGIN),
                        scaled(self, MAX_HEIGHT))
        excess = self.winfo_reqheight() - available
        area = self._area
        if excess > 0 and area is not None:
            height = int(area.canvas["height"])
            area.canvas.configure(height=max(scaled(self, 100), height - excess))
            self.update_idletasks()
        box = getattr(self, "step_box", None)
        if excess > 0 and area is None and self.current == "next" and box is not None and box.winfo_exists():
            line = max(1, box.winfo_reqheight() // max(1, int(box["height"])))
            lines = max(MIN_STEP_LINES, int(box["height"]) - -(-excess // line))
            box.configure(height=lines)
            self.update_idletasks()
        if self.winfo_ismapped() and self.winfo_y() > self._bottom_limit():
            self.geometry(f"+{self.winfo_x()}+{max(0, self._bottom_limit())}")

    def _center(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = (self.winfo_screenwidth() - w) // 2
        y = max(0, min(max(40, (self.winfo_screenheight() - h) // 3), self._bottom_limit()))
        self.geometry(f"+{x}+{y}")

    # -- navigation -------------------------------------------------------------
    @property
    def current(self) -> str:
        return self.screens[self.index]

    def go(self, delta: int) -> None:
        if self.current == "cards" and 0 <= self.card_index + delta < len(self._cards()):
            self.card_index += delta
            self._show()
            return
        if delta > 0 and self.index == len(self.screens) - 1:
            self.finish()
            return
        self.index = max(0, min(len(self.screens) - 1, self.index + delta))
        if self.current == "cards":
            self.card_index = 0 if delta > 0 else len(self._cards()) - 1
        self._show()

    def _advance_after_decision(self) -> None:
        if self.winfo_exists() and self.current == "cards":
            self._auto_advanced = True  # the next note appears under the pointer: guard it
            try:
                self.go(1)
            finally:
                self._auto_advanced = False

    def _decided(self, c) -> None:
        """A decision chip was clicked: move on, unless the note has a conflict still to look at."""
        if not c.conflicts:
            self.after_idle(self._advance_after_decision)
            return
        self.message.config(text="This note points a different way from another one. Choose above, "
                                 "or press Next to decide on Sunday.", fg=self.palette.warn)
        anchor, area = self._conflict_anchor, self.card_area
        if anchor is not None and anchor.winfo_exists():
            self.update_idletasks()
            offset = anchor.winfo_rooty() - area.inner.winfo_rooty()
            area.canvas.yview_moveto(max(0.0, offset / max(1, area.inner.winfo_height())))

    def _show(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self.message.config(text="", fg=self.palette.warn)
        name = self.current
        self.heading.config(text=TITLES[name])
        self.dots.set(self.index)
        self.chip_rows = {}
        self._area = None
        getattr(self, f"_screen_{name}")(self.body)
        last = self.index == len(self.screens) - 1
        self.next_button.config(text="Finish" if last else "Next")
        self.back_button.config(state="normal" if self.index else "disabled")
        self._fit_screen()

    # -- screens --------------------------------------------------------------------
    def _screen_brief(self, body):
        card = self._card(body)
        self._label(card, self.plan.brief, wrap=CARD_WRAP).pack(fill="x")
        if self._cards():
            self._quiet(body, "Next: the notes worth a decision today.", wrap=WRAP).pack(fill="x")

    def _screen_direction(self, body):
        card = self._card(body)
        self._label(card, self.plan.direction, wrap=CARD_WRAP).pack(fill="x")

    def _screen_yesterday(self, body):
        c = self.plan.commitment
        gap = scaled(self, 8)
        card = self._card(body)
        self._label(card, f"You said you'd: {c.step or c.text}", role="heading", wrap=CARD_WRAP).pack(fill="x")
        self._quiet(card, f"Set on {c.set_on:%A %d %B}").pack(fill="x")
        source = getattr(self.plan, "commitment_thought", None)
        if source is not None:
            self._quiet(card, f"from: '{source.text[:60]}', {source.created:%A}").pack(fill="x")
        self._label(card, "Did you?").pack(fill="x", pady=(gap, scaled(self, 4)))
        self._chips(card, "result", self.result_var, RESULT_OPTIONS).pack(fill="x")
        if c.thought_id:
            ttk.Style(self).configure("Card.TCheckbutton", background=card.cget("bg"), foreground=self.palette.ink,
                                      font=font("body"))
            ttk.Checkbutton(card, text="The idea itself is done", variable=self.idea_done_var,
                            style="Card.TCheckbutton").pack(anchor="w", pady=(scaled(self, 6), 0))
        self._quiet(card, "A line about it (optional)").pack(fill="x", pady=(gap, 0))
        self._entry(card, self.note_var).pack(fill="x", ipady=scaled(self, 4))

    def _screen_stalled(self, body):
        inner = self._list(body)
        for t in self.plan.stalled:
            card = self._card(inner)
            self._label(card, t.text, wrap=CARD_WRAP).pack(fill="x")
            since = t.meta.get("status_changed", "")
            if since:
                self._quiet(card, f"Started on {since}").pack(fill="x")
            self._chips(card, f"stalled:{t.id}", self.stalled_vars[t.id], STALLED_OPTIONS).pack(
                fill="x", pady=(scaled(self, 6), 0))

    def _screen_decisions(self, body):
        inner = self._list(body)
        for item in self._echo_items():
            card = self._card(inner)
            self._label(card, item.thought.text, role="heading", wrap=CARD_WRAP).pack(fill="x")
            for match, _ in item.matches[:3]:
                note = f" (you let this go on {item.let_go_dates[match.id]})" if match.id in item.let_go_dates else ""
                label = "Came up again in" if self.weekly else "Like an earlier idea"
                self._quiet(card, f"{label}: {match.text}{note}").pack(fill="x")
            self._chips(card, f"echo:{item.thought.id}", self.echo_vars[item.thought.id], ECHO_OPTIONS).pack(
                fill="x", pady=(scaled(self, 6), 0))
        for c in self._conflicts():
            card = self._card(inner)
            self._label(card, "These point different ways", role="small", fg=self.palette.warn).pack(fill="x")
            self._label(card, f"New: {c.new_text}", role="heading", wrap=CARD_WRAP).pack(fill="x")
            self._label(card, f"Earlier: {c.other_text}", wrap=CARD_WRAP).pack(fill="x")
            self._conflict_choice(card, c, first="Follow the new one",
                                  later="Decide later" if self.weekly else "Decide on Sunday", show_other=False)

    def _conflict_choice(self, card, c, first="Follow this one", later="Decide on Sunday", show_other=True,
                         settle=0.0):
        key = (c.new_id, c.other_ref)
        gap = scaled(self, 6)
        if show_other:
            self._conflict_anchor = self._label(card, "Points a different way from", role="small",
                                                fg=self.palette.warn)
            self._conflict_anchor.pack(fill="x", pady=(gap, 0))
            self._label(card, c.other_text, wrap=CARD_WRAP).pack(fill="x")
        if c.advice:
            self._quiet(card, f"Claude: {c.advice}").pack(fill="x", pady=(scaled(self, 4), 0))
        options = [("new", first), ("old", "Keep the earlier one"), ("both", "Keep both"), ("defer", later)]
        self._chips(card, f"conflict:{c.new_id}|{c.other_ref}", self.conflict_vars[key], options,
                    settle=settle).pack(
            fill="x", pady=(gap, 0))
        self._quiet(card, "If keeping both: how they fit").pack(fill="x")
        self._entry(card, self.conflict_notes[key]).pack(fill="x", ipady=scaled(self, 3))

    def _card_content(self, card, c, settle=0.0):
        t, p = c.thought, self.palette
        self._label(card, t.text, role="heading", wrap=CARD_WRAP).pack(fill="x")
        self._quiet(card, f"{t.created:%A} {t.created.day} {t.created:%B}").pack(fill="x")
        # A conflict comes first, so it can't sit below the visible part of a long note.
        for conflict in c.conflicts:
            self._conflict_choice(card, conflict, settle=settle)
        if c.urgency in URGENCY_WORDS:
            line = URGENCY_WORDS[c.urgency] + (f": {c.reason}" if c.reason else "")
            fg = p.warn if c.urgency in ("critical", "soon") else p.quiet
            self._label(card, line, role="small", fg=fg, wrap=CARD_WRAP).pack(fill="x", pady=(scaled(self, 4), 0))
        if c.take:
            self._quiet(card, f"Claude: {c.take}").pack(fill="x", pady=(scaled(self, 2), 0))
        for other, label in c.related[:3]:
            prefix = "Like an earlier idea" if label == "similar" else f"Like an idea you {label}"
            self._quiet(card, f"{prefix}: {other.text}").pack(fill="x")
        if c.together:
            names = "; ".join(o.text[:60] for o in c.together)
            why = f" ({c.together_why})" if c.together_why else ""
            self._quiet(card, f"Could go together with: {names}{why}").pack(fill="x", pady=(scaled(self, 2), 0))

    def _screen_cards(self, body):
        cards = self._cards()
        self.card_index = max(0, min(self.card_index, len(cards) - 1))
        c = cards[self.card_index]
        self.card_label = self._quiet(body, f"Note {self.card_index + 1} of {len(cards)}", wrap=WRAP)
        self.card_label.pack(fill="x", pady=(0, scaled(self, 6)))
        # Long notes scroll inside the area; the decision stays in view below it.
        self.card_area = ScrollArea(body, self.palette, CARD_HEIGHT)
        self.card_area.pack(fill="both", expand=True)
        self._area = self.card_area
        self._conflict_anchor = None
        settle = SETTLE if self._auto_advanced else 0.0
        self._card_content(self._card(self.card_area.inner), c, settle)
        self._chips(body, f"card:{c.thought.id}", self.card_vars[c.thought.id], CARD_OPTIONS,
                    on_pick=lambda _v, c=c: self._decided(c), settle=settle).pack(fill="x", pady=(scaled(self, 8), 0))

    def _screen_unshown(self, body):
        self._quiet(body, "Open notes the daily check-ins didn't get to this week.", wrap=WRAP).pack(
            fill="x", pady=(0, scaled(self, 6)))
        inner = self._list(body)
        for t in self.plan.unshown:
            card = self._card(inner)
            self._label(card, t.text, wrap=CARD_WRAP).pack(fill="x")
            self._quiet(card, f"{t.created:%A} {t.created.day} {t.created:%B}").pack(fill="x")
            self._chips(card, f"unshown:{t.id}", self.unshown_vars[t.id], UNSHOWN_OPTIONS).pack(
                fill="x", pady=(scaled(self, 6), 0))

    def _screen_changes(self, body):
        self._quiet(body, "You asked for these, but they make check-ins easier to avoid, so they wait "
                          "14 days and need a yes in two weekly reviews.", wrap=WRAP).pack(fill="x", pady=(0, scaled(self, 6)))
        for key, description, requested_on in self.plan.held_changes:
            card = self._card(body)
            self._label(card, description, role="heading", wrap=CARD_WRAP).pack(fill="x")
            self._quiet(card, f"Asked for on {requested_on}").pack(fill="x")
            self._chips(card, f"change:{key}", self.change_vars[key], CHANGE_OPTIONS).pack(
                fill="x", pady=(scaled(self, 6), 0))

    def _next_picks(self):
        marked = [c.thought for c in self._cards() if self.card_vars[c.thought.id].get() == "next"]
        ids = {t.id for t in marked}
        return marked + [t for t in self.plan.candidates if t.id not in ids]

    def _screen_next(self, body):
        p = self.palette
        picks_list = self._next_picks()
        if picks_list:
            self._quiet(body, "Pick one, or type something new.", wrap=WRAP).pack(fill="x")
            picks = tk.Frame(body, bg=p.bg)
            picks.pack(fill="x", pady=(scaled(self, 4), scaled(self, 8)))
            for t in picks_list[:5]:
                text = t.text if len(t.text) <= 70 else t.text[:67] + "…"
                tk.Button(picks, text=text, anchor="w", relief="flat", bd=0, bg=p.surface, fg=p.ink,
                          activebackground=p.chip, activeforeground=p.ink, font=font("small"), cursor="hand2",
                          padx=scaled(self, 10), pady=scaled(self, 3), highlightthickness=0,
                          command=lambda tid=t.id: self.pick_candidate(tid)).pack(fill="x", pady=1)
        self._label(body, "One small next step", role="heading").pack(fill="x")
        entry = self._entry(body, self.next_var)
        entry.pack(fill="x", ipady=scaled(self, 5), pady=(scaled(self, 2), scaled(self, 8)))
        entry.focus_set()
        self._button(body, "Make it concrete", self.make_concrete, quiet=True).pack(anchor="w")
        self._quiet(body, "The step you're committing to (edit freely)", wrap=WRAP).pack(
            fill="x", pady=(scaled(self, 8), 0))
        self.step_box = tk.Text(body, width=1, height=STEP_LINES, wrap="word", font=font("body"), relief="flat", bg=p.chip,
                                fg=p.ink, insertbackground=p.ink, padx=8, pady=6, highlightthickness=1,
                                highlightbackground=p.border, highlightcolor=p.accent)
        self.step_box.pack(fill="x")
        self.step_box.insert("1.0", self.step_var.get())
        self.step_box.bind("<KeyRelease>", lambda e: self.step_var.set(self.step_box.get("1.0", "end").strip()))

    def _screen_personal(self, body):
        self._quiet(body, "Only you see these. Nothing here goes to Claude.", wrap=WRAP).pack(
            fill="x", pady=(0, scaled(self, 6)))
        inner = self._list(body)
        for t in self.plan.personal:
            card = self._card(inner)
            self._label(card, t.text, wrap=CARD_WRAP).pack(fill="x")
            self._chips(card, f"personal:{t.id}", self.personal_vars[t.id], PERSONAL_OPTIONS).pack(
                fill="x", pady=(scaled(self, 6), 0))

    # -- next one thing -----------------------------------------------------------
    # One source of truth: at most one card says "next", and it is the picked next thing.
    def _set_card(self, thought_id: str, value: str) -> None:
        self._syncing = True
        try:
            self.card_vars[thought_id].set(value)
        finally:
            self._syncing = False

    def _card_changed(self, thought_id: str) -> None:
        if self._syncing:
            return
        if self.card_vars[thought_id].get() == "next":
            self.pick_candidate(thought_id)
        elif self._picked and self._picked[0] == thought_id:
            self._picked = None
            self.next_var.set("")

    def pick_candidate(self, thought_id: str) -> None:
        for t in list(self.plan.candidates) + [c.thought for c in self._cards()]:
            if t.id == thought_id:
                self._picked = (t.id, t.text)
                self.next_var.set(t.text)
                for tid, var in self.card_vars.items():
                    if tid == thought_id and var.get() != "next":
                        self._set_card(tid, "next")
                    elif tid != thought_id and var.get() == "next":
                        self._set_card(tid, "later")
                return

    def _next_edited(self, *_):
        if self._picked and self.next_var.get() != self._picked[1]:
            old = self._picked[0]
            self._picked = None
            if old in self.card_vars and self.card_vars[old].get() == "next":
                self._set_card(old, "later")

    def get_step(self) -> str:
        return self.step_var.get()

    def _set_step(self, text: str) -> None:
        self.step_var.set(text)
        box = getattr(self, "step_box", None)
        if box is not None and box.winfo_exists():
            box.delete("1.0", "end")
            box.insert("1.0", text)

    def make_concrete(self) -> None:
        text = self.next_var.get().strip()
        if not text:
            self.message.config(text="Type your next one thing first.")
            return
        self.message.config(text="Making it concrete…", fg=self.palette.quiet)
        thought_id = self._picked[0] if self._picked else None

        def work():
            try:
                result = self.make_step(text, thought_id)
            except Exception:
                result = text
            self._results.put(result or text)

        threading.Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            while True:
                self._set_step(self._results.get_nowait())
                self.message.config(text="", fg=self.palette.warn)
        except queue.Empty:
            pass
        self.after(50, self._poll)

    # -- closing --------------------------------------------------------------------
    def close_request(self) -> None:
        if self.forced:
            self.message.config(text="Answer to close. \"Didn't do it, because…\" is a fine answer.", fg=self.palette.warn)
            self.lift()
            return
        self.destroy()

    def _snooze(self) -> None:
        self.on_snooze()
        self.destroy()

    def _goto(self, name: str, message: str) -> None:
        if name in self.screens:
            self.index = self.screens.index(name)
            self._show()
        self.message.config(text=message, fg=self.palette.warn)

    def finish(self) -> bool:
        if self.plan.commitment is not None and not self.result_var.get():
            self._goto("yesterday", "Did you do it? Pick yes, partly or no.")
            return False
        if not self.next_var.get().strip():
            self._goto("next", "Pick or type your next one thing.")
            return False
        answers = self.answers()
        if self.on_done(answers) is False:
            self.message.config(text="Couldn't save your check-in. Your answers are still here; "
                                     "try Finish again in a moment.", fg=self.palette.warn)
            return False
        self.destroy()
        return True

    def answers(self) -> Answers:
        """The answers as they stand on screen."""
        next_text = self.next_var.get().strip()
        return Answers(
            result=self.result_var.get() or None,
            note=self.note_var.get().strip(),
            idea_done=bool(self.idea_done_var.get()),
            next_text=next_text,
            next_step=self.step_var.get().strip() or next_text,
            next_thought_id=self._picked[0] if self._picked else None,
            echo={k: v.get() for k, v in self.echo_vars.items()},
            conflict={k: (v.get(), self.conflict_notes[k].get().strip() if v.get() == "both" else "")
                      for k, v in self.conflict_vars.items()},
            stalled={k: v.get() for k, v in self.stalled_vars.items()},
            personal={k: v.get() for k, v in self.personal_vars.items()},
            changes={k: v.get() for k, v in self.change_vars.items()},
            cards={k: ("later" if v.get() == "next" and (not self._picked or self._picked[0] != k) else v.get())
                   for k, v in self.card_vars.items()},
            unshown={k: v.get() for k, v in self.unshown_vars.items()},
        )
