import os
import sys

import pytest

import theme
from theme import DARK, LIGHT, apply_theme, detect_dark, font


def _lum(hex_colour):
    def channel(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def ratio(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("p", [LIGHT, DARK], ids=["light", "dark"])
def test_palettes_have_readable_contrast(p):
    assert ratio(p.ink, p.bg) >= 7
    assert ratio(p.ink, p.surface) >= 7
    assert ratio(p.quiet, p.surface) >= 4.5
    assert ratio(p.accent_ink, p.accent) >= 4.5
    assert ratio(p.warn, p.surface) >= 4.5
    assert ratio(p.personal, p.surface) >= 4.5
    assert ratio(p.chip_ink, p.chip) >= 4.5


def test_detect_dark_falls_back_to_light(monkeypatch):
    darkdetect = pytest.importorskip("darkdetect")
    monkeypatch.setattr(darkdetect, "isDark", lambda: None)
    assert detect_dark() is False
    monkeypatch.setattr(darkdetect, "isDark", lambda: (_ for _ in ()).throw(OSError("registry")))
    assert detect_dark() is False
    monkeypatch.setattr(darkdetect, "isDark", lambda: True)
    assert detect_dark() is True
    monkeypatch.setitem(sys.modules, "darkdetect", None)
    assert detect_dark() is False


def test_detect_dark_without_the_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "darkdetect", None)
    assert detect_dark() is False


def test_font_roles():
    assert font("title")[1:] == (15, "bold")
    assert font("body")[1:] == (11,)
    assert font("small")[1:] == (9,)
    with pytest.raises(KeyError):
        font("huge")


tk = pytest.importorskip("tkinter")
needs_display = pytest.mark.skipif(os.name != "nt" and not os.environ.get("DISPLAY"), reason="no display")


@pytest.fixture
def root():
    from conftest import new_tk
    r = new_tk()
    r.withdraw()
    yield r
    r.destroy()


@needs_display
def test_apply_theme_without_sv_ttk(root, monkeypatch):
    monkeypatch.setitem(sys.modules, "sv_ttk", None)
    assert apply_theme(root, dark=True) is DARK
    assert root.cget("background") == DARK.bg


@needs_display
def test_apply_theme_uses_detection(root, monkeypatch):
    monkeypatch.setattr(theme, "detect_dark", lambda: True)
    assert apply_theme(root) is DARK
    monkeypatch.setattr(theme, "detect_dark", lambda: False)
    assert apply_theme(root) is LIGHT


@needs_display
def test_apply_theme_on_a_toplevel_themes_ttk(root):
    pytest.importorskip("sv_ttk")
    from tkinter import ttk
    win = tk.Toplevel(root)
    apply_theme(win, dark=True)
    assert ttk.Style(root).theme_use() == "sun-valley-dark"
    assert win.cget("background") == DARK.bg
    apply_theme(win, dark=False)
    assert ttk.Style(root).theme_use() == "sun-valley-light"
