"""Colours, fonts and light/dark mode for every window.

Windows 11 neutrals with one accent. Light or dark is read from Windows once per window
(`detect_dark`, which tests replace). `sv-ttk` themes the few ttk widgets when installed; the
app looks right without it too, because the PC only gets it when install.bat runs again.
tkinter is imported only inside functions, so this module loads where Tk doesn't.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str          # window background
    surface: str     # cards and boxes
    border: str
    ink: str         # main text
    quiet: str       # secondary text
    accent: str      # main action, selected chip
    accent_ink: str  # text on accent
    chip: str        # unselected chip
    chip_ink: str
    warn: str        # soon/critical, recording, errors
    personal: str    # personal mode


LIGHT = Palette("light", bg="#f3f3f3", surface="#ffffff", border="#e0e0e0", ink="#1a1a1a",
                quiet="#5f5f5f", accent="#005fb8", accent_ink="#ffffff", chip="#ececec",
                chip_ink="#1a1a1a", warn="#b3261e", personal="#6b3fd4")
DARK = Palette("dark", bg="#202020", surface="#2b2b2b", border="#3d3d3d", ink="#f3f3f3",
               quiet="#b4b4b4", accent="#60cdff", accent_ink="#00293f", chip="#3a3a3a",
               chip_ink="#f3f3f3", warn="#ff9a8a", personal="#c3a6ff")

_SIZES = {"title": (15, "bold"), "heading": (11, "bold"), "body": (11,), "small": (9,)}
_family = "Segoe UI"
_PREFERRED = "Segoe UI Variable Text"


def font(role: str) -> tuple:
    return (_family,) + _SIZES[role]


def detect_dark() -> bool:
    """Windows' app mode. Light when it can't be read."""
    try:
        import darkdetect
        return darkdetect.isDark() is True
    except Exception:
        return False


def apply_theme(root, dark: bool | None = None) -> "Palette":
    global _family
    if dark is None:
        dark = detect_dark()
    palette = DARK if dark else LIGHT
    try:
        import tkinter.font as tkfont
        if _PREFERRED in tkfont.families(root):
            _family = _PREFERRED
    except Exception:
        pass
    try:
        import sv_ttk
        main = root._root()  # sv-ttk wants the Tk instance; the ttk theme is shared by all windows
        if sv_ttk.get_theme(main) != palette.name:
            sv_ttk.set_theme(palette.name, main)
    except Exception as e:  # missing package or an old Tk: own palette only
        logging.debug("sv-ttk not used: %s", type(e).__name__)
    root.configure(background=palette.bg)
    return palette
