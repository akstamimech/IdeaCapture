"""The hand-drawn controls. Needs a display (xvfb-run on Linux)."""
import os

import pytest

tk = pytest.importorskip("tkinter")
if os.name != "nt" and not os.environ.get("DISPLAY"):
    pytest.skip("no display", allow_module_level=True)

from theme import LIGHT  # noqa: E402
from widgets import ChipRow, Dots, RoundedBox, ScrollArea, Spinner  # noqa: E402

OPTIONS = [("a", "Apple"), ("b", "Banana"), ("c", "Cherry")]


@pytest.fixture
def root():
    from conftest import new_tk
    r = new_tk()
    r.geometry("+0+0")
    yield r
    r.destroy()


def row(root, value="", on_pick=None, options=OPTIONS, width=520):
    var = tk.StringVar(root, value)
    r = ChipRow(root, var, options, LIGHT, on_pick=on_pick, width=width)
    r.pack()
    root.update()
    return var, r


def test_chip_click_sets_var_and_calls_on_pick(root):
    picked = []
    var, r = row(root, on_pick=picked.append)
    r.pick("b")
    assert var.get() == "b" and picked == ["b"]
    assert r.is_selected("b") and not r.is_selected("a")


def test_setting_var_updates_look_without_on_pick(root):
    picked = []
    var, r = row(root, on_pick=picked.append)
    var.set("a")
    assert r.is_selected("a") and picked == []
    assert r.chips["a"].selected and not r.chips["b"].selected


def test_empty_var_selects_nothing(root):
    var, r = row(root)
    assert not any(c.selected for c in r.chips.values())
    var.set("nonsense")
    assert not any(c.selected for c in r.chips.values())


def test_chips_wrap_to_width(root):
    long = [(str(i), f"A fairly long choice no {i}") for i in range(4)]
    _, narrow = row(root, options=long, width=300)
    assert len({c.winfo_y() + c.master.winfo_y() for c in narrow.chips.values()}) >= 2
    _, wide = row(root, options=long, width=2000)
    assert len({c.winfo_y() + c.master.winfo_y() for c in wide.chips.values()}) == 1


def test_keyboard_picks(root):
    var, r = row(root)
    root.deiconify()
    r.chips["a"].focus_force()
    root.update()
    r.chips["a"].event_generate("<Right>")
    root.update()
    root.focus_get().event_generate("<space>")
    root.update()
    assert var.get() == "b"


def test_rounded_box_holds_content_and_border(root):
    box = RoundedBox(root, LIGHT)
    box.pack(fill="x")
    tk.Label(box.inner, text="hello").pack()
    root.update()
    assert box.winfo_height() > box.inner.winfo_reqheight()
    box.set_border("#ff0000")
    assert box.border == "#ff0000"


def test_dots(root):
    d = Dots(root, 5, 2, LIGHT)
    d.pack()
    assert (d.count, d.index) == (5, 2)
    d.set(4)
    assert d.index == 4


def test_spinner_runs_only_when_started(root):
    s = Spinner(root, LIGHT)
    s.pack()
    assert not s.running and s._job is None
    s.start()
    assert s.running and s._job is not None
    s.stop()
    assert not s.running and s._job is None


def test_scroll_area_wheel_binding_does_not_pile_up(root):
    for _ in range(5):
        a = ScrollArea(root, LIGHT, 200)
        a.pack()
        root.update()
        a.event_generate("<Enter>")
        a.destroy()
    assert root.bind_all("<MouseWheel>") == ""


def test_scrollbar_only_when_content_overflows(root):
    a = ScrollArea(root, LIGHT, 200)
    a.pack()
    tk.Label(a.inner, text="short").pack()
    root.update()
    assert not a.bar.winfo_ismapped()
    for i in range(30):
        tk.Label(a.inner, text=f"line {i}").pack()
    root.update()
    assert a.bar.winfo_ismapped()
