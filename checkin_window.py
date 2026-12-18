"""The check-in window: one short screen at a time, forced or on demand.

Forced means an answer is required: the window stays on top, closing does nothing, and it
can be snoozed once (when the caller allows). On demand it closes without saving.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from typing import Callable

from checkin_flow import Answers, DailyPlan, WeeklyPlan

BG = "#f7f7f5"
CARD = "#ffffff"
INK = "#1f1f1f"
QUIET = "#6b6b6b"
ACCENT = "#3b5bdb"
WARN = "#c92a2a"
FONT = ("Segoe UI", 10)
SMALL = ("Segoe UI", 9)
TITLE = ("Segoe UI", 13, "bold")
HEAD = ("Segoe UI", 10, "bold")
WRAP = 520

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


class ScrollArea(tk.Frame):
    """A vertically scrolling area for screens with many items."""

    def __init__(self, master):
        super().__init__(master, bg=BG)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, height=360)
        bar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.canvas.bind_all("<MouseWheel>", self._wheel, add="+")

    def _wheel(self, event):
        if self.winfo_exists():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")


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

        # -- chrome -------------------------------------------------------------
        self.title("Weekly review" if self.weekly else "Daily check-in")
        self.configure(bg=BG)
        self.resizable(False, False)
        outer = tk.Frame(self, bg=BG, padx=20, pady=16)
        outer.pack(fill="both", expand=True)
        self.heading = tk.Label(outer, bg=BG, fg=INK, font=TITLE, anchor="w")
        self.heading.pack(fill="x")
        self.step_label = tk.Label(outer, bg=BG, fg=QUIET, font=SMALL, anchor="w")
        self.step_label.pack(fill="x", pady=(0, 8))
        tk.Frame(outer, bg=BG, width=560, height=0).pack()  # keeps the width steady between screens
        self.body = tk.Frame(outer, bg=BG)
        self.body.pack(fill="both", expand=True)
        self.message = tk.Label(outer, bg=BG, fg=WARN, font=SMALL, anchor="w", wraplength=WRAP, justify="left")
        self.message.pack(fill="x", pady=(8, 0))

        row = tk.Frame(outer, bg=BG)
        row.pack(fill="x", pady=(10, 0))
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
        if self.weekly and self.plan.held_changes:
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
        return tk.Button(parent, text=text, command=command, relief="flat", font=FONT, padx=12, pady=3,
                         bg="#e9e9e6" if quiet else ACCENT, fg=INK if quiet else "white",
                         activebackground="#dcdcd8" if quiet else "#304cbb",
                         activeforeground=INK if quiet else "white")

    def _label(self, parent, text, font=FONT, fg=INK, **kw):
        return tk.Label(parent, text=text, bg=kw.pop("bg", BG), fg=fg, font=font, anchor="w",
                        justify="left", wraplength=kw.pop("wrap", WRAP), **kw)

    def _radios(self, parent, var, options, bg=CARD):
        row = tk.Frame(parent, bg=bg)
        for value, label in options:
            tk.Radiobutton(row, text=label, value=value, variable=var, bg=bg, fg=INK, font=FONT,
                           activebackground=bg, selectcolor=bg, bd=0, highlightthickness=0).pack(side="left", padx=(0, 10))
        return row

    def _card(self, parent):
        card = tk.Frame(parent, bg=CARD, padx=12, pady=10, highlightthickness=1, highlightbackground="#e2e2de")
        card.pack(fill="x", pady=(0, 8))
        return card

    def _center(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = (self.winfo_screenwidth() - w) // 2
        y = max(40, (self.winfo_screenheight() - h) // 3)
        self.geometry(f"+{x}+{y}")

    # -- navigation -------------------------------------------------------------
    @property
    def current(self) -> str:
        return self.screens[self.index]

    def go(self, delta: int) -> None:
        if delta > 0 and self.index == len(self.screens) - 1:
            self.finish()
            return
        self.index = max(0, min(len(self.screens) - 1, self.index + delta))
        self._show()

    def _show(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self.message.config(text="")
        name = self.current
        self.heading.config(text=TITLES[name])
        self.step_label.config(text=f"Step {self.index + 1} of {len(self.screens)}")
        getattr(self, f"_screen_{name}")(self.body)
        last = self.index == len(self.screens) - 1
        self.next_button.config(text="Finish" if last else "Next")
        self.back_button.config(state="normal" if self.index else "disabled")

    # -- screens --------------------------------------------------------------------
    def _screen_brief(self, body):
        card = self._card(body)
        self._label(card, self.plan.brief, bg=CARD).pack(fill="x")
        if self._cards():
            self._label(body, "Next: the notes worth a decision today.", font=SMALL, fg=QUIET).pack(fill="x")

    def _screen_direction(self, body):
        card = self._card(body)
        self._label(card, self.plan.direction, bg=CARD).pack(fill="x")

    def _screen_yesterday(self, body):
        c = self.plan.commitment
        card = self._card(body)
        self._label(card, f"You said you'd: {c.step or c.text}", font=HEAD, bg=CARD).pack(fill="x")
        self._label(card, f"Set on {c.set_on:%A %d %B}", font=SMALL, fg=QUIET, bg=CARD).pack(fill="x", pady=(0, 8))
        source = getattr(self.plan, "commitment_thought", None)
        if source is not None:
            self._label(card, f"from: '{source.text[:60]}', {source.created:%A}", font=SMALL, fg=QUIET,
                        bg=CARD).pack(fill="x", pady=(0, 8))
        self._label(card, "Did you?", bg=CARD).pack(fill="x")
        self._radios(card, self.result_var, [("yes", "Yes"), ("partly", "Partly"), ("no", "No")]).pack(fill="x")
        if c.thought_id:
            tk.Checkbutton(card, text="The idea itself is done", variable=self.idea_done_var, bg=CARD, fg=INK,
                           font=FONT, activebackground=CARD, selectcolor=CARD, bd=0, highlightthickness=0).pack(anchor="w", pady=(4, 0))
        self._label(card, "A line about it (optional)", font=SMALL, fg=QUIET, bg=CARD).pack(fill="x", pady=(8, 0))
        tk.Entry(card, textvariable=self.note_var, font=FONT, relief="flat", bg="#f3f3f0").pack(fill="x", ipady=3)

    def _screen_stalled(self, body):
        area = ScrollArea(body)
        area.pack(fill="both", expand=True)
        for t in self.plan.stalled:
            card = self._card(area.inner)
            self._label(card, t.text, bg=CARD, wrap=480).pack(fill="x")
            since = t.meta.get("status_changed", "")
            if since:
                self._label(card, f"Started on {since}", font=SMALL, fg=QUIET, bg=CARD).pack(fill="x")
            self._radios(card, self.stalled_vars[t.id],
                         [("continue", "Keep going"), ("done", "Done"), ("let_go", "Let go"), ("later", "Decide later")]).pack(fill="x", pady=(6, 0))

    def _screen_decisions(self, body):
        area = ScrollArea(body)
        area.pack(fill="both", expand=True)
        for item in self._echo_items():
            card = self._card(area.inner)
            self._label(card, item.thought.text, font=HEAD, bg=CARD, wrap=480).pack(fill="x")
            for match, _ in item.matches[:3]:
                note = f" (you let this go on {item.let_go_dates[match.id]})" if match.id in item.let_go_dates else ""
                label = "Came up again in" if self.weekly else "Like an earlier idea"
                self._label(card, f"{label}: {match.text}{note}", font=SMALL, fg=QUIET, bg=CARD, wrap=480).pack(fill="x")
            self._radios(card, self.echo_vars[item.thought.id],
                         [("start", "Start it"), ("later", "Later"), ("let_go", "Let go")]).pack(fill="x", pady=(6, 0))
        for c in self._conflicts():
            key = (c.new_id, c.other_ref)
            card = self._card(area.inner)
            self._label(card, "These point different ways", font=SMALL, fg=WARN, bg=CARD).pack(fill="x")
            self._label(card, f"New: {c.new_text}", font=HEAD, bg=CARD, wrap=480).pack(fill="x")
            self._label(card, f"Earlier: {c.other_text}", bg=CARD, wrap=480).pack(fill="x")
            if c.advice:
                self._label(card, f"Claude: {c.advice}", font=SMALL, fg=QUIET, bg=CARD, wrap=480).pack(fill="x", pady=(4, 0))
            later = "Decide later" if self.weekly else "Decide on Sunday"
            options = [("new", "Follow the new one"), ("old", "Keep the earlier one"), ("both", "Keep both"), ("defer", later)]
            radios = tk.Frame(card, bg=CARD)
            radios.pack(fill="x", pady=(6, 0))
            for value, label in options:
                tk.Radiobutton(radios, text=label, value=value, variable=self.conflict_vars[key], bg=CARD, fg=INK,
                               font=FONT, activebackground=CARD, selectcolor=CARD, bd=0, highlightthickness=0).pack(anchor="w")
            self._label(card, "If keeping both: how they fit", font=SMALL, fg=QUIET, bg=CARD).pack(fill="x", pady=(4, 0))
            tk.Entry(card, textvariable=self.conflict_notes[key], font=FONT, relief="flat", bg="#f3f3f0").pack(fill="x", ipady=3)

    def _conflict_choice(self, card, c):
        key = (c.new_id, c.other_ref)
        self._label(card, "Points a different way from", font=SMALL, fg=WARN, bg=CARD).pack(fill="x", pady=(6, 0))
        self._label(card, c.other_text, bg=CARD, wrap=480).pack(fill="x")
        if c.advice:
            self._label(card, f"Claude: {c.advice}", font=SMALL, fg=QUIET, bg=CARD, wrap=480).pack(fill="x", pady=(4, 0))
        options = [("new", "Follow this one"), ("old", "Keep the earlier one"), ("both", "Keep both"),
                   ("defer", "Decide on Sunday")]
        radios = tk.Frame(card, bg=CARD)
        radios.pack(fill="x", pady=(4, 0))
        for value, label in options:
            tk.Radiobutton(radios, text=label, value=value, variable=self.conflict_vars[key], bg=CARD, fg=INK,
                           font=FONT, activebackground=CARD, selectcolor=CARD, bd=0, highlightthickness=0).pack(anchor="w")
        self._label(card, "If keeping both: how they fit", font=SMALL, fg=QUIET, bg=CARD).pack(fill="x", pady=(4, 0))
        tk.Entry(card, textvariable=self.conflict_notes[key], font=FONT, relief="flat", bg="#f3f3f0").pack(fill="x", ipady=3)

    def _screen_cards(self, body):
        area = ScrollArea(body)
        area.pack(fill="both", expand=True)
        for c in self._cards():
            t = c.thought
            card = self._card(area.inner)
            self._label(card, t.text, font=HEAD, bg=CARD, wrap=480).pack(fill="x")
            self._label(card, f"{t.created:%A} {t.created.day} {t.created:%B}", font=SMALL, fg=QUIET,
                        bg=CARD).pack(fill="x")
            if c.urgency in URGENCY_WORDS:
                line = URGENCY_WORDS[c.urgency] + (f": {c.reason}" if c.reason else "")
                fg = WARN if c.urgency in ("critical", "soon") else QUIET
                self._label(card, line, font=SMALL, fg=fg, bg=CARD, wrap=480).pack(fill="x", pady=(4, 0))
            if c.take:
                self._label(card, f"Claude: {c.take}", font=SMALL, fg=QUIET, bg=CARD, wrap=480).pack(fill="x", pady=(2, 0))
            for other, label in c.related[:3]:
                prefix = "Like an earlier idea" if label == "similar" else f"Like an idea you {label}"
                self._label(card, f"{prefix}: {other.text}", font=SMALL, fg=QUIET, bg=CARD, wrap=480).pack(fill="x")
            if c.together:
                names = "; ".join(o.text[:60] for o in c.together)
                why = f" ({c.together_why})" if c.together_why else ""
                self._label(card, f"Could go together with: {names}{why}", font=SMALL, fg=QUIET, bg=CARD,
                            wrap=480).pack(fill="x", pady=(2, 0))
            for conflict in c.conflicts:
                self._conflict_choice(card, conflict)
            self._radios(card, self.card_vars[t.id], CARD_OPTIONS).pack(fill="x", pady=(6, 0))

    def _screen_unshown(self, body):
        self._label(body, "Open notes the daily check-ins didn't get to this week.", font=SMALL,
                    fg=QUIET).pack(fill="x", pady=(0, 6))
        area = ScrollArea(body)
        area.pack(fill="both", expand=True)
        for t in self.plan.unshown:
            card = self._card(area.inner)
            self._label(card, t.text, bg=CARD, wrap=480).pack(fill="x")
            self._label(card, f"{t.created:%A} {t.created.day} {t.created:%B}", font=SMALL, fg=QUIET,
                        bg=CARD).pack(fill="x")
            self._radios(card, self.unshown_vars[t.id],
                         [("keep", "Keep"), ("done", "Done already"), ("let_go", "Let go")]).pack(fill="x", pady=(6, 0))

    def _screen_changes(self, body):
        self._label(body, "You asked for these, but they make check-ins easier to avoid, so they wait "
                          "14 days and need a yes in two weekly reviews.", font=SMALL, fg=QUIET).pack(fill="x", pady=(0, 6))
        for key, description, requested_on in self.plan.held_changes:
            card = self._card(body)
            self._label(card, description, font=HEAD, bg=CARD).pack(fill="x")
            self._label(card, f"Asked for on {requested_on}", font=SMALL, fg=QUIET, bg=CARD).pack(fill="x")
            self._radios(card, self.change_vars[key], [("confirm", "Still want it"), ("drop", "Drop it"),
                                                        ("later", "Decide next week")]).pack(fill="x", pady=(6, 0))

    def _next_picks(self):
        marked = [c.thought for c in self._cards() if self.card_vars[c.thought.id].get() == "next"]
        ids = {t.id for t in marked}
        return marked + [t for t in self.plan.candidates if t.id not in ids]

    def _screen_next(self, body):
        picks_list = self._next_picks()
        if picks_list:
            self._label(body, "Pick one, or type something new.", font=SMALL, fg=QUIET).pack(fill="x")
            picks = tk.Frame(body, bg=BG)
            picks.pack(fill="x", pady=(4, 8))
            for t in picks_list[:5]:
                text = t.text if len(t.text) <= 70 else t.text[:67] + "…"
                tk.Button(picks, text=text, anchor="w", relief="flat", bg=CARD, fg=INK, font=SMALL,
                          command=lambda tid=t.id: self.pick_candidate(tid)).pack(fill="x", pady=1)
        self._label(body, "One small next step", font=HEAD).pack(fill="x")
        entry = tk.Entry(body, textvariable=self.next_var, font=FONT, relief="flat", bg=CARD)
        entry.pack(fill="x", ipady=4, pady=(2, 8))
        entry.focus_set()
        self._button(body, "Make it concrete", self.make_concrete, quiet=True).pack(anchor="w")
        self._label(body, "The step you're committing to (edit freely)", font=SMALL, fg=QUIET).pack(fill="x", pady=(8, 0))
        self.step_box = tk.Text(body, height=5, wrap="word", font=FONT, relief="flat", bg=CARD, fg=INK,
                                padx=8, pady=6, highlightthickness=1, highlightbackground="#d9d9d6")
        self.step_box.pack(fill="x")
        self.step_box.insert("1.0", self.step_var.get())
        self.step_box.bind("<KeyRelease>", lambda e: self.step_var.set(self.step_box.get("1.0", "end").strip()))

    def _screen_personal(self, body):
        self._label(body, "Only you see these. Nothing here goes to Claude.", font=SMALL, fg=QUIET).pack(fill="x", pady=(0, 6))
        area = ScrollArea(body)
        area.pack(fill="both", expand=True)
        for t in self.plan.personal:
            card = self._card(area.inner)
            self._label(card, t.text, bg=CARD, wrap=480).pack(fill="x")
            self._radios(card, self.personal_vars[t.id],
                         [("keep", "Keep private"), ("share", "Share with Claude"), ("let_go", "Let go")]).pack(fill="x", pady=(6, 0))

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
        self.message.config(text="Making it concrete…", fg=QUIET)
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
                self.message.config(text="", fg=WARN)
        except queue.Empty:
            pass
        self.after(50, self._poll)

    # -- closing --------------------------------------------------------------------
    def close_request(self) -> None:
        if self.forced:
            self.message.config(text="Answer to close. \"Didn't do it, because…\" is a fine answer.", fg=WARN)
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
        self.message.config(text=message, fg=WARN)

    def finish(self) -> bool:
        if self.plan.commitment is not None and not self.result_var.get():
            self._goto("yesterday", "Did you do it? Pick yes, partly or no.")
            return False
        next_text = self.next_var.get().strip()
        if not next_text:
            self._goto("next", "Pick or type your next one thing.")
            return False
        answers = Answers(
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
        if self.on_done(answers) is False:
            self.message.config(text="Couldn't save your check-in. Your answers are still here; "
                                     "try Finish again in a moment.", fg=WARN)
            return False
        self.destroy()
        return True
