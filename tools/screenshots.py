"""Screenshots of every window and check-in screen, in light and dark, at 100% and 150%.

    xvfb-run -a -s "-screen 0 1366x900x24" python tools/screenshots.py OUTDIR
    xvfb-run -a -s "-screen 0 1366x900x24" python tools/screenshots.py OUTDIR popup light 100

The first form does every check-in screen; the second the capture popup and Preparing box
(one app per process). Uses the sample plans from the tests. Fails on a blank picture.
"""
import queue
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import tkinter as tk  # noqa: E402

from PIL import ImageGrab  # noqa: E402

import theme  # noqa: E402

BASE_SCALING = None  # the display's own scaling, read from the first window


def grab(widget, root, path: Path) -> None:
    for _ in range(10):
        root.update()
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    image = ImageGrab.grab(bbox=(x, y, x + widget.winfo_width(), y + widget.winfo_height()))
    if len(image.getcolors(1 << 20) or [0, 0]) < 2:
        raise SystemExit(f"blank screenshot: {path.name}")
    image.save(path)


def checkin_screens(out: Path, mode: str, scale: str) -> int:
    from checkin_window import CheckinWindow
    from test_checkin_window import full_daily, full_weekly

    global BASE_SCALING
    count = 0
    for kind, plan in (("daily", full_daily()), ("weekly", full_weekly())):
        root = tk.Tk()
        root.withdraw()
        # Tk keeps the scaling per display, so it carries over between windows: always set it.
        if BASE_SCALING is None:
            BASE_SCALING = float(root.tk.call("tk", "scaling"))
        root.tk.call("tk", "scaling", 2.0 if scale == "150" else BASE_SCALING)
        w = CheckinWindow(root, plan, forced=True, can_snooze=True, on_done=lambda a: True,
                          on_snooze=lambda: None, make_step=lambda t, i: t)
        w.geometry("+0+0")
        for i, name in enumerate(w.screens):
            notes = range(len(plan.cards)) if name == "cards" else [None]
            for n in notes:
                w.index = i
                if n is not None:
                    w.card_index = n
                w._show()
                suffix = f"-note{n + 1}" if n is not None else ""
                grab(w, root, out / f"{mode}-{scale}-{kind}-{name}{suffix}.png")
                count += 1
        root.destroy()
    return count


def popup_screens(out: Path, mode: str, scale: str) -> int:
    import idea_capture as ic

    tmp = Path(tempfile.mkdtemp())
    ic.APP_DIR = tmp
    cfg = dict(ic.DEFAULT_CONFIG, vault_path=str(tmp / "Idea Vault"), tray_icon=False, anthropic_api_key="k")
    app = ic.CaptureApp(cfg, queue.Queue())
    if scale == "150":
        app.root.tk.call("tk", "scaling", 2.0)
    ic.CaptureApp._prepare_worker = lambda self, *a: None
    app.root.deiconify()
    app.root.geometry("+0+0")
    grab(app.root, app.root, out / f"{mode}-{scale}-popup.png")
    app.text.insert("1.0", "Ask about the drone tag pilot next week")
    app.toggle_private()
    app.set_mic("recording")
    grab(app.root, app.root, out / f"{mode}-{scale}-popup-personal.png")
    app.root.withdraw()
    app.start_checkin("daily", forced=False)
    app.preparing.geometry("+0+0")
    grab(app.preparing, app.root, out / f"{mode}-{scale}-preparing.png")
    app._close_preparing()
    return 3


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    if sys.argv[2:3] == ["popup"]:
        mode, scale = sys.argv[3], sys.argv[4]
        theme.detect_dark = lambda: mode == "dark"
        print(f"{popup_screens(out, mode, scale)} popup screenshots in {out}")
        return
    total = 0
    for mode in ("light", "dark"):
        theme.detect_dark = lambda mode=mode: mode == "dark"
        for scale in ("100", "150"):
            total += checkin_screens(out, mode, scale)
    print(f"{total} check-in screenshots in {out}")


if __name__ == "__main__":
    main()
