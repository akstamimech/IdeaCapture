"""Hand-drawn controls for the Windows 11 look: chips, rounded boxes, progress dots, a spinner
and a scrolling area. Plain Tk underneath, so they open as fast as the old widgets."""
from __future__ import annotations

import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Callable

from theme import Palette, font


def scaled(widget: tk.Misc, n: float) -> int:
    """n pixels at 100% Windows scaling, in pixels at the current scaling."""
    try:
        factor = float(widget.tk.call("tk", "scaling")) / (96 / 72)
    except tk.TclError:
        factor = 1.0
    return int(round(n * max(factor, 1.0)))


def rounded_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw) -> int:
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
              x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(points, smooth=True, **kw)


class Chip(tk.Canvas):
    """One pill-shaped choice."""

    def __init__(self, master, label: str, palette: Palette, bg: str, on_click: Callable[[], None]):
        self.label, self.palette, self.selected, self.focused = label, palette, False, False
        f = tkfont.Font(master, font=font("body"))
        self.pad_x, self.pad_y = scaled(master, 14), scaled(master, 6)
        w = f.measure(label) + 2 * self.pad_x
        h = f.metrics("linespace") + 2 * self.pad_y
        super().__init__(master, width=w, height=h, bg=bg, highlightthickness=0, bd=0,
                         takefocus=1, cursor="hand2")
        self.bind("<Button-1>", lambda e: on_click())
        self.bind("<space>", lambda e: on_click())
        self.bind("<Return>", lambda e: on_click())
        self.bind("<FocusIn>", lambda e: self._focus(True))
        self.bind("<FocusOut>", lambda e: self._focus(False))
        self.draw()

    def _focus(self, on: bool):
        self.focused = on
        self.draw()

    def set_selected(self, on: bool):
        if on != self.selected:
            self.selected = on
            self.draw()

    def draw(self):
        p = self.palette
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        fill = p.accent if self.selected else p.chip
        outline = p.ink if self.focused else (p.accent if self.selected else p.border)
        rounded_rect(self, 1, 1, w - 1, h - 1, h / 2, fill=fill, outline=outline, width=2 if self.focused else 1)
        self.create_text(w / 2, h / 2, text=self.label, font=font("body"),
                         fill=p.accent_ink if self.selected else p.chip_ink)


class ChipRow(tk.Frame):
    """A row of chips bound to a StringVar. The look follows the variable; only a click (or
    `pick`) calls on_pick, so answers filled in by code never trigger it."""

    def __init__(self, master, var: tk.StringVar, options: list[tuple[str, str]], palette: Palette,
                 on_pick: Callable[[str], None] | None = None, width: int = 520, bg: str | None = None,
                 settle: float = 0.0):
        bg = bg or palette.surface
        # Clicks in the first `settle` seconds are ignored: the second click of a double-click
        # must not answer a row that has only just appeared under the pointer.
        self._ready_at = time.monotonic() + settle
        super().__init__(master, bg=bg)
        self.var, self.on_pick = var, on_pick
        self.chips: dict[str, Chip] = {}
        limit, gap = scaled(self, width), scaled(self, 6)
        line, used = None, 0
        order = []
        for value, label in options:
            if line is None:
                line = tk.Frame(self, bg=bg)
                line.pack(anchor="w", pady=(0, gap))
            chip = Chip(line, label, palette, bg, lambda v=value: self.pick(v))
            w = int(chip["width"])
            if used and used + gap + w > limit:
                chip.destroy()
                line = tk.Frame(self, bg=bg)
                line.pack(anchor="w", pady=(0, gap))
                chip = Chip(line, label, palette, bg, lambda v=value: self.pick(v))
                used = 0
            chip.pack(side="left", padx=(0, gap))
            used += w + gap
            self.chips[value] = chip
            order.append(chip)
        for i, chip in enumerate(order):
            chip.bind("<Right>", lambda e, i=i: order[min(i + 1, len(order) - 1)].focus_set())
            chip.bind("<Left>", lambda e, i=i: order[max(i - 1, 0)].focus_set())
        self._trace = var.trace_add("write", lambda *_: self._refresh())
        self.bind("<Destroy>", self._untrace, add="+")
        self._refresh()

    def _untrace(self, event):
        if event.widget is self:
            try:
                self.var.trace_remove("write", self._trace)
            except tk.TclError:
                pass

    def _refresh(self):
        current = self.var.get()
        for value, chip in self.chips.items():
            chip.set_selected(value == current)

    def pick(self, value: str) -> None:
        if time.monotonic() < self._ready_at:
            return
        self.var.set(value)
        if self.on_pick is not None:
            self.on_pick(value)

    def is_selected(self, value: str) -> bool:
        return value in self.chips and self.var.get() == value


class RoundedBox(tk.Frame):
    """A rounded card: put content in `.inner`."""

    def __init__(self, master, palette: Palette, radius: int = 8, fill: str | None = None,
                 bg: str | None = None, pad: int = 14):
        self.palette, self.border = palette, palette.border
        self.fill = fill or palette.surface
        bg = bg or palette.bg
        super().__init__(master, bg=bg)
        self.radius, self.pad = scaled(self, radius), scaled(self, pad)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, height=1)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=self.fill)
        self._item = self.canvas.create_window(self.pad, self.pad, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self._fit())
        self.canvas.bind("<Configure>", lambda e: self._fit())

    def _fit(self):
        w = max(self.canvas.winfo_width(), 2 * self.pad + 1)
        self.canvas.itemconfigure(self._item, width=w - 2 * self.pad)
        h = self.inner.winfo_reqheight() + 2 * self.pad
        if int(self.canvas["height"]) != h:
            self.canvas.configure(height=h)
        self._draw(w, h)

    def _draw(self, w, h):
        self.canvas.delete("shape")
        rounded_rect(self.canvas, 1, 1, w - 1, h - 1, self.radius, fill=self.fill, outline=self.border,
                     width=1, tags="shape")
        self.canvas.tag_lower("shape")

    def set_border(self, colour: str) -> None:
        self.border = colour
        self._fit()


class Dots(tk.Canvas):
    """Progress through the screens: one dot each, the current one filled and longer."""

    def __init__(self, master, count: int, index: int, palette: Palette, bg: str | None = None):
        self.count, self.index, self.palette = count, index, palette
        self.size, self.gap = scaled(master, 6), scaled(master, 6)
        width = max(1, count * (self.size + self.gap) + self.size * 2)
        super().__init__(master, width=width, height=self.size + 2, bg=bg or palette.bg,
                         highlightthickness=0, bd=0)
        self.set(index)

    def set(self, index: int) -> None:
        self.index = index
        self.delete("all")
        x, s = 1, self.size
        for i in range(self.count):
            w = s * 3 if i == index else s
            colour = self.palette.accent if i == index else self.palette.border
            rounded_rect(self, x, 1, x + w, 1 + s, s / 2, fill=colour, outline=colour)
            x += w + self.gap


class Spinner(tk.Canvas):
    """A turning arc. Runs only between start() and stop()."""

    def __init__(self, master, palette: Palette, size: int = 20, bg: str | None = None):
        self.palette, self.running, self._job, self._angle = palette, False, None, 0
        self.px = scaled(master, size)
        super().__init__(master, width=self.px, height=self.px, bg=bg or palette.surface,
                         highlightthickness=0, bd=0)
        self.bind("<Destroy>", lambda e: self.stop() if e.widget is self else None, add="+")
        self._draw()

    def _draw(self):
        self.delete("all")
        w = max(2, self.px // 8)
        self.create_arc(w, w, self.px - w, self.px - w, start=self._angle, extent=270, style="arc",
                        outline=self.palette.accent, width=w)

    def _tick(self):
        self._angle = (self._angle - 30) % 360
        self._draw()
        self._job = self.after(80, self._tick)

    def start(self) -> None:
        if not self.running:
            self.running = True
            self._job = self.after(80, self._tick)

    def stop(self) -> None:
        self.running = False
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None


class ScrollArea(tk.Frame):
    """A vertically scrolling area. The mouse wheel is bound only while the pointer is over it."""

    def __init__(self, master, palette: Palette, height: int, bg: str | None = None):
        bg = bg or palette.bg
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, height=scaled(self, height))
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self._bar_shown = False
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.inner.bind("<Configure>", lambda e: self._update())
        window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: (self.canvas.itemconfigure(window, width=e.width), self._update()))
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.bind("<Enter>", lambda e: self.bind_all("<MouseWheel>", self._wheel))
        self.bind("<Leave>", lambda e: self._unbind())
        self.bind("<Destroy>", lambda e: self._unbind() if e.widget is self else None, add="+")

    def _update(self):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        overflow = self.inner.winfo_reqheight() > int(self.canvas["height"])
        if overflow != self._bar_shown:
            self._bar_shown = overflow
            if overflow:
                self.bar.pack(side="right", fill="y", before=self.canvas)
            else:
                self.bar.pack_forget()

    def _unbind(self):
        try:
            self.unbind_all("<MouseWheel>")
        except tk.TclError:
            pass

    def _wheel(self, event):
        if self.winfo_exists():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")


class MicButton(tk.Canvas):
    """A round microphone button. States: idle, recording (warn colour), transcribing (quiet)."""

    def __init__(self, master, palette: Palette, command: Callable[[], None], size: int = 32,
                 bg: str | None = None):
        self.palette, self.state = palette, "idle"
        self.fill = palette.chip
        self.px = scaled(master, size)
        super().__init__(master, width=self.px, height=self.px, bg=bg or palette.surface,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Button-1>", lambda e: command())
        self.set_state("idle")

    def set_state(self, state: str) -> None:
        p = self.palette
        self.state = state
        self.fill = {"recording": p.warn, "transcribing": p.quiet}.get(state, p.chip)
        ink = p.chip_ink if state == "idle" else p.surface
        s = self.px
        self.delete("all")
        self.create_oval(1, 1, s - 1, s - 1, fill=self.fill, outline=self.fill)
        w = max(2, s // 14)
        # capsule, cradle and stand of a microphone
        rounded_rect(self, s * 0.41, s * 0.22, s * 0.59, s * 0.56, s * 0.09, fill=ink, outline=ink)
        self.create_arc(s * 0.32, s * 0.30, s * 0.68, s * 0.66, start=200, extent=140, style="arc",
                        outline=ink, width=w)
        self.create_line(s * 0.5, s * 0.66, s * 0.5, s * 0.76, fill=ink, width=w)
        self.create_line(s * 0.4, s * 0.77, s * 0.6, s * 0.77, fill=ink, width=w)
