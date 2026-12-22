"""Idea Capture: press a hotkey, type or speak a thought, and it lands in your Idea Vault.

Each thought is saved as one Markdown file with a details header (date, time, device,
input type and so on) in a dated folder tree inside your personal OneDrive:

    Idea Vault/
        thoughts/2026/12/2026-12-15_224233_drone-tag-with-light-trails.md
        audio/2026/12/2026-12-15_224233_drone-tag-with-light-trails.wav

It also runs the daily check-in and weekly review (see checkin_flow and checkin_window).
"""
from __future__ import annotations

import ctypes
import gc
import json
import logging
import os
import queue
import re
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from vault import APP_VERSION, SAMPLE_RATE, ensure_vault, save_thought  # noqa: F401

GUARD_NOTICES: list[str] = []  # settings changes put on hold at the last load_config

APP_NAME = "Idea Capture"
APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "idea_capture.log"
INSTANCE_PORT = 48213
PREP_TIMEOUT_MS = 180_000  # give up on preparing a check-in after 3 minutes

DEFAULT_CONFIG = {
    # Leave empty to use "Idea Vault" inside your personal OneDrive.
    "vault_path": "",
    # Modifiers: ctrl, alt, shift, win. Keys: a letter, a digit, space or F1-F24.
    # Avoid ctrl+alt: on many keyboard layouts it is AltGr and gets swallowed.
    "hotkey": "win+alt+i",
    # tiny, base, small, medium, large-v3. Bigger is more accurate but slower.
    "whisper_model": "small",
    # Empty means detect the language automatically, or set e.g. "en" or "nl".
    "whisper_language": "",
    # Keep the original voice recording next to the thought.
    "keep_audio": True,
    # The voice model loads only when you first record, and is freed after this many
    # idle minutes so the app stays small in the background. 0 keeps it loaded.
    "unload_voice_model_after_minutes": 10,
    # Show an icon in the system tray (bottom right) while the app is running.
    "tray_icon": True,
    # Check-ins: daily on these days at this time, weekly review on weekly_day instead.
    "checkin_time": "18:00",
    "checkin_days": ["mon", "tue", "wed", "thu", "fri"],
    "weekly_day": "sun",
    # Opens a check-in at any time.
    "checkin_hotkey": "win+alt+c",
    # Paste your Anthropic API key here. Stays on this PC; never written to the vault.
    "anthropic_api_key": "",
    "daily_model": "claude-haiku-5-5",
    "weekly_model": "claude-sonnet-5-5",
    # Reads your open notes once per daily check-in (brief, urgency, cards).
    "read_model": "claude-sonnet-5-5",
    # How alike two ideas must be (0 to 1) to count as the same idea coming back.
    "echo_threshold": 0.75,
}

# ---------------------------------------------------------------------------
# Config and vault location
# ---------------------------------------------------------------------------

def load_config() -> dict:
    """Defaults overlaid with config.json; settings added in newer versions are written
    into the file (keeping every value already there) so they can be found and edited."""
    cfg = dict(DEFAULT_CONFIG)
    user: dict | None = {}
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg.update(user)
        except (OSError, ValueError):
            logging.exception("Could not read config.json, using defaults")
            user = None  # unreadable: leave the file alone
    if user is not None and any(k not in user for k in DEFAULT_CONFIG):
        try:
            CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        except OSError:
            logging.exception("Could not write config.json")
    # Changes that weaken the check-in are held (see PRINCIPLES.md and guard.py).
    from guard import Guard

    try:
        effective, notices = Guard(CONFIG_PATH.with_name("guard.json")).check(cfg, datetime.now().date())
    except Exception:
        logging.exception("Settings guard failed; using settings as written")
        effective, notices = cfg, []
    GUARD_NOTICES[:] = notices
    for notice in notices:
        logging.info("Held: %s", notice)
    return effective


def write_config_value(key: str, value) -> None:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        data[key] = value
        CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except (OSError, ValueError):
        logging.exception("Could not update %s in config.json", key)


def prepare_background_process() -> None:
    """pythonw has no console: sys.stdout/sys.stderr are None, and libraries that print
    (download progress bars) crash, or deadlock on their next try. Give them a sink."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"


def config_float(cfg: dict, key: str, default: float) -> float:
    try:
        return float(cfg.get(key, default))
    except (TypeError, ValueError):
        logging.warning("Invalid %s %r in config.json, using %s", key, cfg.get(key), default)
        return default


def resolve_vault(cfg: dict) -> tuple[Path, str]:
    """Return the vault folder and a note to show the user if something is off."""
    custom = (cfg.get("vault_path") or "").strip()
    if custom:
        return Path(os.path.expandvars(os.path.expanduser(custom))), ""
    # OneDriveConsumer is set by Windows for a personal (not work) OneDrive only.
    personal = os.environ.get("OneDriveConsumer")
    if personal and Path(personal).is_dir():
        return Path(personal) / "Idea Vault", ""
    return (
        Path.home() / "Idea Vault",
        "Personal OneDrive not found, saving on this PC. Set vault_path in config.json.",
    )


# ---------------------------------------------------------------------------
# Global hotkey (Windows RegisterHotKey: no keyboard hook, nothing else is read)
# ---------------------------------------------------------------------------

MODIFIERS = {"ctrl": 0x2, "control": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8}


def parse_hotkey(spec: str) -> tuple[int, int]:
    mods, vk = 0, None
    for part in spec.lower().replace(" ", "").split("+"):
        if part in MODIFIERS:
            mods |= MODIFIERS[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part == "space":
            vk = 0x20
        elif re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", part):
            vk = 0x6F + int(part[1:])
        else:
            raise ValueError(f"Unknown key in hotkey: {part!r}")
    if vk is None or mods == 0:
        raise ValueError("A hotkey needs at least one modifier and one key, e.g. ctrl+alt+i")
    return mods, vk


def hotkey_bindings(cfg: dict, show, checkin) -> tuple[list[tuple[int, int, object]], list[str]]:
    """(mods, vk, callback) for the capture and check-in hotkeys, plus messages for bad ones."""
    bindings, errors = [], []
    for key, callback in (("hotkey", show), ("checkin_hotkey", checkin)):
        try:
            mods, vk = parse_hotkey(str(cfg.get(key, "")))
            bindings.append((mods, vk, callback))
        except ValueError as exc:
            errors.append(f"{key} in config.json: {exc}")
    return bindings, errors


def hotkey_loop(bindings: list[tuple[int, int, object]], labels: list[str], on_error) -> None:
    import ctypes.wintypes

    user32 = ctypes.windll.user32
    mod_norepeat = 0x4000
    wm_hotkey = 0x0312
    callbacks = {}
    for n, ((mods, vk, callback), label) in enumerate(zip(bindings, labels), start=1):
        if user32.RegisterHotKey(None, n, mods | mod_norepeat, vk):
            callbacks[n] = callback
        else:
            on_error(f"{label} is taken by another app. Change it in config.json.")
    if not callbacks:
        return
    msg = ctypes.wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == wm_hotkey and msg.wParam in callbacks:
            callbacks[msg.wParam]()


def force_foreground(root) -> None:
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(root.winfo_id())
        user32.ShowWindow(hwnd, 5)
        user32.SetForegroundWindow(hwnd)
        if user32.GetForegroundWindow() != hwnd:
            # Windows sometimes refuses; a synthetic Alt tap lifts the restriction.
            user32.keybd_event(0x12, 0, 0, 0)
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(0x12, 0, 2, 0)
    except Exception:
        logging.exception("Could not bring the window to the front")


# ---------------------------------------------------------------------------
# Single instance: a second launch just opens the popup of the running one
# ---------------------------------------------------------------------------

def send_command(command: bytes) -> bool:
    """Send "show" or "quit" to the running copy. False if none is running."""
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=1) as conn:
            conn.sendall(command)
        return True
    except OSError:
        return False


def claim_single_instance(on_command):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        server.bind(("127.0.0.1", INSTANCE_PORT))
    except OSError:
        server.close()
        send_command(b"show")
        return None
    server.listen(2)

    def serve():
        while True:
            conn, _ = server.accept()
            with conn:
                command = conn.recv(16)
            if command in (b"show", b"quit"):
                on_command(command.decode())

    threading.Thread(target=serve, daemon=True).start()
    return server


# ---------------------------------------------------------------------------
# Voice: recording and local Whisper transcription
# ---------------------------------------------------------------------------

class Recorder:
    def __init__(self):
        self.stream = None
        self.chunks = []

    @property
    def active(self) -> bool:
        return self.stream is not None

    def start(self) -> None:
        import sounddevice as sd

        self.chunks = []
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=self._callback
        )
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        self.chunks.append(indata.copy())

    def stop(self):
        import numpy as np

        stream, self.stream = self.stream, None
        if stream is not None:
            stream.stop()
            stream.close()
        if not self.chunks:
            return np.zeros(0, dtype="float32")
        return np.concatenate(self.chunks)[:, 0]


class Transcriber:
    """Loads Whisper on demand and frees it when idle, so the app stays light."""

    def __init__(self, model_name: str, language: str):
        self.model_name = model_name
        self.language = language or None
        self.model = None
        self.error = None
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self.loading = False
        self.in_use = 0
        self.last_used = time.monotonic()

    def warm_up(self) -> None:
        """Start loading in the background if the model isn't loaded yet."""
        with self.lock:
            if self.model is not None or self.loading:
                return
            self.loading = True
            self.error = None
            self.ready.clear()
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            from faster_whisper import WhisperModel

            model = WhisperModel(self.model_name, device="cpu", compute_type="int8")
            logging.info("Whisper model %s loaded", self.model_name)
        except Exception as exc:
            model = None
            self.error = str(exc)
            logging.exception("Could not load the Whisper model")
        with self.lock:
            self.model = model
            self.loading = False
            self.last_used = time.monotonic()
        self.ready.set()

    def transcribe(self, audio) -> tuple[str, str]:
        with self.lock:
            self.in_use += 1
        try:
            self.warm_up()
            self.ready.wait()
            model = self.model
            if model is None:
                raise RuntimeError(self.error or "voice model unavailable")
            segments, info = model.transcribe(
                audio, language=self.language, vad_filter=True, beam_size=5
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
            return text, info.language
        finally:
            with self.lock:
                self.in_use -= 1
                self.last_used = time.monotonic()

    def unload_if_idle(self, idle_seconds: float) -> None:
        with self.lock:
            if (
                self.model is None
                or self.loading
                or self.in_use
                or time.monotonic() - self.last_used < idle_seconds
            ):
                return
            self.model = None
            self.ready.clear()
        gc.collect()
        logging.info("Whisper model unloaded after being idle")


# ---------------------------------------------------------------------------
# Tray icon: shows the app is running, and gives a way to open or quit it
# ---------------------------------------------------------------------------

def hotkey_label(spec: str) -> str:
    return "+".join(p.upper() if len(p) == 1 else p.capitalize() for p in spec.split("+"))


def start_tray(events: queue.Queue, hotkey: str, checkin_hotkey: str):
    try:
        import pystray
        from PIL import Image, ImageDraw
    except Exception:
        logging.exception("Tray icon unavailable")
        return None

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((10, 4, 54, 48), fill=(59, 91, 219, 255))   # bulb
    draw.rectangle((24, 46, 40, 58), fill=(59, 91, 219, 255))  # base
    draw.ellipse((20, 13, 31, 24), fill=(255, 255, 255, 210))  # glint

    menu = pystray.Menu(
        pystray.MenuItem(
            f"New idea ({hotkey_label(hotkey)})",
            lambda icon, item: events.put(("show", None)),
            default=True,
        ),
        pystray.MenuItem(
            f"Check in now ({hotkey_label(checkin_hotkey)})",
            lambda icon, item: events.put(("checkin_now", None)),
        ),
        pystray.MenuItem("Open vault folder", lambda icon, item: events.put(("open_vault", None))),
        pystray.MenuItem("Quit", lambda icon, item: events.put(("quit", None))),
    )
    icon = pystray.Icon("idea_capture", img, APP_NAME, menu)
    try:
        icon.run_detached()
    except Exception:
        logging.exception("Could not start the tray icon")
        return None
    return icon


# ---------------------------------------------------------------------------
# The popup
# ---------------------------------------------------------------------------

HINT = "Enter saves  ·  Ctrl+R voice  ·  Ctrl+P personal"


class CaptureApp:
    def __init__(self, cfg: dict, events: queue.Queue):
        import tkinter as tk

        self.tk = tk
        self.cfg = cfg
        self.events = events
        self.vault, vault_note = resolve_vault(cfg)
        ensure_vault(self.vault)
        logging.info("Vault: %s", self.vault)

        self.recorder = Recorder()
        self.transcriber = Transcriber(cfg["whisper_model"], cfg["whisper_language"])
        self.pending_voice = None
        self.transcribing = False
        self.private = False

        self.root = root = tk.Tk()
        root.title(APP_NAME)
        from theme import apply_theme, font
        from widgets import MicButton, RoundedBox, scaled

        self.palette = p = apply_theme(root)  # light or dark, read once at start
        self.mic_state = "idle"
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.protocol("WM_DELETE_WINDOW", self.hide)

        frame = tk.Frame(root, bg=p.bg, padx=scaled(root, 20), pady=scaled(root, 16))
        frame.pack(fill="both", expand=True)
        title_row = tk.Frame(frame, bg=p.bg)
        title_row.pack(fill="x")
        tk.Label(title_row, text="What's the idea?", bg=p.bg, fg=p.ink, font=font("title")).pack(side="left")
        self.private_label = tk.Label(title_row, text="", bg=p.bg, fg=p.personal, font=font("small") + ("bold",))
        self.private_label.pack(side="right")

        tk.Frame(frame, bg=p.bg, width=scaled(root, 520), height=0).pack()  # keeps a comfortable width
        self.text_box = RoundedBox(frame, p, bg=p.bg, pad=10)
        self.text_box.pack(fill="both", pady=(scaled(root, 10), scaled(root, 10)))
        self.text = tk.Text(
            self.text_box.inner, width=58, height=6, wrap="word", font=font("body"), undo=True,
            relief="flat", bd=0, padx=2, pady=2, bg=p.surface, fg=p.ink, insertbackground=p.ink,
            highlightthickness=0,
        )
        self.rec_btn = MicButton(self.text_box.inner, p, self.toggle_record)
        self.rec_btn.pack(side="right", anchor="n", padx=(scaled(root, 8), 0))  # packed first so it keeps its room
        self.text.pack(side="left", fill="both", expand=True)

        row = tk.Frame(frame, bg=p.bg)
        row.pack(fill="x")
        self.status = tk.Label(row, text=HINT, bg=p.bg, fg=p.ink, font=font("small"), anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        self.save_btn = tk.Button(row, text="Save", command=self.save, relief="flat", bd=0,
                                  bg=p.accent, fg=p.accent_ink, activebackground=p.accent,
                                  activeforeground=p.accent_ink, font=font("body"), cursor="hand2",
                                  padx=scaled(root, 18), pady=scaled(root, 5), highlightthickness=0)
        self.save_btn.pack(side="right")

        where = vault_note or f"Saving to {self.vault}"
        tk.Label(frame, text=where, bg=p.bg, fg=p.quiet, font=font("small"), anchor="w").pack(
            fill="x", pady=(scaled(root, 8), 0)
        )
        self.text.bind("<<Modified>>", self._typing, add="+")

        self.text.bind("<Return>", self.save)
        self.text.bind("<Shift-Return>", lambda e: None)  # falls through to a new line
        self.text.bind("<Control-r>", self.toggle_record)
        self.text.bind("<Control-R>", self.toggle_record)
        self.text.bind("<Control-Shift-Q>", lambda e: self.quit())
        self.text.bind("<Control-p>", self.toggle_private)
        self.text.bind("<Control-P>", self.toggle_private)
        root.bind("<Escape>", lambda e: self.hide())

        self.tray = (start_tray(events, cfg["hotkey"], cfg["checkin_hotkey"])
                     if cfg.get("tray_icon", True) else None)

        from scheduler import RetryGate, Snooze, schedule_from_config

        self.schedule = schedule_from_config(cfg)
        self.snooze = Snooze()
        self.retry = RetryGate()
        self.prep_token = 0  # identifies the preparation in flight; a cancelled one is ignored
        from guard import Guard

        self.guard = Guard(CONFIG_PATH.with_name("guard.json"))
        self.publish_settings()
        self.checkin_window = None
        self.checkin_kind = None       # kind and date of the open check-in window
        self.checkin_date = None
        self.checkin_existed = False   # a record already existed when it opened (reopened)
        self.copies_reported = set()   # days whose record conflict copies were explained
        self.preparing = None  # the "Preparing…" window while a check-in is being prepared

        root.withdraw()
        root.after(100, self.poll)
        root.after(60_000, self.idle_check)
        root.after(5_000, self.tick)  # soon after start, so a missed check-in opens at login
        if GUARD_NOTICES:
            notice = " ".join(GUARD_NOTICES)
            root.after(1_500, lambda: (self.show(), self.set_status(notice)))

    # -- event pump: other threads only talk to Tk through the queue --------
    def poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "quit":
                    self.quit()
                    return  # the window is gone, stop polling
                if kind == "show":
                    self.show()
                elif kind == "open_vault":
                    if sys.platform == "win32":
                        os.startfile(self.vault)
                elif kind == "checkin_now":
                    self.checkin_now()
                elif kind == "checkin_ready":
                    self.on_checkin_ready(*payload)
                elif kind == "checkin_failed":
                    self.on_checkin_failed(*payload)
                elif kind == "transcribed":
                    self.on_transcribed(payload)
                elif kind == "status":
                    self.transcribing = False
                    self.set_mic("idle")
                    self.set_status(payload)
                elif kind == "error":
                    self.show()
                    self.set_status(payload, error=True)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def idle_check(self):
        minutes = float(self.cfg.get("unload_voice_model_after_minutes") or 0)
        if minutes > 0:
            self.transcriber.unload_if_idle(minutes * 60)
        self.root.after(60_000, self.idle_check)

    def set_status(self, message: str, error: bool = False):
        p = self.palette
        self.status.config(text=message, fg=p.warn if error else (p.ink if message == HINT else p.quiet))
        if message == HINT:
            self._typing()

    def _typing(self, event=None):
        """The hint steps back once there's something in the box."""
        if event is not None:
            self.text.edit_modified(False)  # re-arm <<Modified>> for the next change
        if self.status.cget("text") == HINT:
            empty = not self.text.get("1.0", "end").strip()
            self.status.config(fg=self.palette.ink if empty else self.palette.quiet)

    def set_mic(self, state: str) -> None:
        self.mic_state = state
        self.rec_btn.set_state(state)

    def toggle_private(self, event=None):
        self.private = not self.private
        p = self.palette
        self.private_label.config(text="Personal · not shared with Claude" if self.private else "")
        self.text_box.set_border(p.personal if self.private else p.border)
        return "break"

    # -- check-ins ------------------------------------------------------------
    def publish_settings(self):
        """Share the check-in settings with the phone through the vault (never the API key)."""
        try:
            from app_files import write_settings
            write_settings(self.vault, self.cfg)
        except Exception:
            logging.exception("Could not share check-in settings with the phone")

    def _close_if_done_elsewhere(self, now):
        """A check-in answered on the phone closes the laptop's window. Only a real record does it."""
        from checkins import is_done

        window = self.checkin_window
        if window is None or self.checkin_existed or not window.winfo_exists():
            return
        if is_done(self.vault, self.checkin_kind, self.checkin_date):
            logging.info("The %s check-in was answered on the phone; closing the window", self.checkin_kind)
            window.destroy()
            self.checkin_window = None
            self.show()
            self.set_status("Done on your phone today.")

    def _handle_record_copies(self, today):
        """OneDrive conflict copies of the last week's records (daily and weekly): keep the one in
        place, move the copies to .app/conflicts/, and say so once when the phone's was kept."""
        from datetime import timedelta
        from checkins import WEEKLY_DIR, WEEKLY_NAME, conflict_copies, load_daily

        copies = []
        for back in range(7):
            copies += conflict_copies(self.vault, today - timedelta(days=back))
        weekly_dir = self.vault / WEEKLY_DIR
        if weekly_dir.exists():
            copies += [p for p in weekly_dir.glob("*.md") if not WEEKLY_NAME.match(p.name)]
        if not copies:
            return
        rec = load_daily(self.vault, today)
        for path in copies:
            dest = self.vault / ".app" / "conflicts" / path.relative_to(self.vault)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, dest)
        logging.info("Moved %d conflict copies of today's check-in record", len(copies))
        if rec is not None and rec.device == "phone" and today not in self.copies_reported:
            self.copies_reported.add(today)
            self.show()
            self.set_status("Two check-ins were saved today; the one from your phone was kept.")

    def tick(self):
        """Every 30 s: open a due check-in, forced, unless one is open or snoozed."""
        try:
            from checkins import is_done
            from scheduler import due_kind

            now = datetime.now().astimezone()
            self._close_if_done_elsewhere(now)
            self._handle_record_copies(now.date())
            if self.checkin_window is None and self.preparing is None and not self.snooze.is_snoozed(now):
                kind = due_kind(now, self.schedule, lambda k, d: is_done(self.vault, k, d))
                if kind and not self.retry.blocked(kind, now):
                    self.start_checkin(kind, forced=True)
        except Exception:
            logging.exception("Check-in tick failed")
        self.root.after(30_000, self.tick)

    def checkin_now(self):
        if self.checkin_window is not None and self.checkin_window.winfo_exists():
            self.checkin_window.lift()
            force_foreground(self.checkin_window)
            return
        if self.preparing is not None:
            return
        today = datetime.now().astimezone().date()
        kind = "weekly" if today.weekday() == self.schedule.weekly_day else "daily"
        self.start_checkin(kind, forced=False)

    def start_checkin(self, kind: str, forced: bool):
        tk = self.tk
        from theme import apply_theme, font
        from widgets import Spinner, scaled

        win = tk.Toplevel(self.root)
        win.title("Check-in")
        p = apply_theme(win)
        win.attributes("-topmost", True)
        # A forced check-in can't be dismissed; an on-demand one can be cancelled while it prepares.
        win.protocol("WM_DELETE_WINDOW", (lambda: None) if forced else self._cancel_preparing)
        has_key = bool((self.cfg.get("anthropic_api_key") or "").strip() or os.environ.get("ANTHROPIC_API_KEY"))
        text = "Reading your notes…" if kind == "daily" and has_key else "Preparing your check-in…"
        row = tk.Frame(win, bg=p.bg, padx=scaled(win, 28), pady=scaled(win, 22))
        row.pack()
        self.preparing_spinner = Spinner(row, p, bg=p.bg)
        self.preparing_spinner.pack(side="left", padx=(0, scaled(win, 12)))
        self.preparing_spinner.start()
        self.preparing_label = tk.Label(row, text=text, bg=p.bg, fg=p.ink, font=font("body"))
        self.preparing_label.pack(side="left")
        if not forced:
            tk.Button(win, text="Cancel", command=self._cancel_preparing, relief="flat", bd=0, bg=p.chip,
                      fg=p.chip_ink, activebackground=p.chip, activeforeground=p.chip_ink, font=font("body"),
                      padx=scaled(win, 16), pady=scaled(win, 4), highlightthickness=0,
                      cursor="hand2").pack(pady=(0, scaled(win, 16)))
        win.update_idletasks()
        x = (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2
        win.geometry(f"+{x}+{win.winfo_screenheight() // 3}")
        self.preparing = win
        self.prep_token += 1
        token = self.prep_token
        threading.Thread(target=self._prepare_worker, args=(kind, forced, token), daemon=True).start()
        self.root.after(PREP_TIMEOUT_MS, lambda: self._prepare_timed_out(kind, token))

    def _prepare_timed_out(self, kind: str, token: int):
        if token == self.prep_token and self.preparing is not None:
            logging.error("Preparing the %s check-in took too long; giving up for now", kind)
            self.prep_token += 1  # ignore the stuck preparation if it ever finishes
            self.retry.fail(kind, datetime.now().astimezone())
            self._close_preparing()
            self.show()
            self.set_status("Preparing the check-in took too long. Will try again in an hour.", error=True)

    def _cancel_preparing(self):
        self.prep_token += 1  # the result of the cancelled preparation will be ignored
        self._close_preparing()

    def _prepare_worker(self, kind: str, forced: bool, token: int):
        try:
            from advisor import Advisor
            from app_files import publish_echo_index
            from checkin_flow import needs_held_changes, prepare_daily, prepare_weekly
            from echoes import EchoIndex, FastEmbedder, SafeIndex
            from vault import fold_conflict_copies

            cfg = self.cfg
            key = (cfg.get("anthropic_api_key") or "").strip() or os.environ.get("ANTHROPIC_API_KEY")
            advisor = Advisor(key, cfg.get("daily_model", "claude-haiku-5-5"),
                              cfg.get("weekly_model", "claude-sonnet-5-5"),
                              read_model=cfg.get("read_model", "claude-sonnet-5-5"))
            index = SafeIndex(EchoIndex(APP_DIR / "echo_index.npz", FastEmbedder(cache_dir=APP_DIR / "models")))
            threshold = config_float(cfg, "echo_threshold", 0.75)
            today = datetime.now().astimezone().date()
            fold_conflict_copies(self.vault)
            prepare = prepare_weekly if kind == "weekly" else prepare_daily
            plan = prepare(self.vault, today, index, advisor, threshold)
            held = [(p.key, self.guard.describe_pending(p), p.requested_on.isoformat()) for p in self.guard.pending()]
            if kind == "weekly":
                plan.held_changes = held
            elif held:
                week = needs_held_changes(self.vault, today)  # last review was on the phone
                if week:
                    plan.held_changes, plan.held_week = held, week
            try:
                publish_echo_index(self.vault, APP_DIR / "echo_index.npz")
            except OSError:
                logging.exception("Could not share the echo index with the phone")
            del index  # frees the embedding model; it isn't needed while answering
            gc.collect()
            self.events.put(("checkin_ready", (kind, forced, plan, advisor, token)))
        except Exception as exc:
            logging.exception("Could not prepare the check-in")
            self.events.put(("checkin_failed", (kind, token, f"Could not prepare the check-in: {exc}")))

    def _close_preparing(self):
        if self.preparing is not None:
            spinner = getattr(self, "preparing_spinner", None)
            if spinner is not None:
                spinner.stop()
            try:
                self.preparing.destroy()
            except Exception:
                pass
            self.preparing = None

    def on_checkin_failed(self, kind: str, token: int, message: str):
        # Wait an hour before the scheduler tries this check-in again, instead of every 30 s.
        self.retry.fail(kind, datetime.now().astimezone())
        if token != self.prep_token:
            return  # cancelled
        self._close_preparing()
        self.show()
        self.set_status(message + " Will try again in an hour.", error=True)

    def on_checkin_ready(self, kind: str, forced: bool, plan, advisor, token: int):
        from checkin_flow import apply_daily, apply_weekly, concrete_step
        from checkin_window import CheckinWindow

        if token != self.prep_token or self.preparing is None:
            return  # cancelled while preparing
        self._close_preparing()
        today = plan.for_date
        apply = apply_weekly if kind == "weekly" else apply_daily

        def on_done(answers):
            from checkins import is_done
            if not self.checkin_existed and is_done(self.vault, kind, today):
                # The phone's answer arrived since this window opened: never overwrite it.
                logging.info("The %s check-in was answered on the phone first; not saving the laptop's", kind)
                self.show()
                self.set_status("Done on your phone today. Your answers here weren't saved.")
                return True
            try:
                apply(self.vault, plan, answers, datetime.now().astimezone())
                if kind == "weekly":
                    self.apply_change_decisions(answers.changes, plan.for_date)
                elif plan.held_changes:
                    self.apply_change_decisions(answers.changes, self._review_date(plan.held_week, today))
                return True
            except Exception:
                logging.exception("Could not save the check-in")
                return False  # the window stays open with the answers in it

        def on_snooze():
            self.snooze.snooze(kind, datetime.now().astimezone())

        window = CheckinWindow(
            self.root, plan, forced=forced, can_snooze=forced and self.snooze.can_snooze(kind, today),
            on_done=on_done, on_snooze=on_snooze,
            make_step=lambda text, thought_id: concrete_step(advisor, self.vault, text, thought_id),
        )
        window.bind("<Destroy>", lambda e: self._checkin_closed(e, window), add="+")
        from checkins import is_done
        self.checkin_kind, self.checkin_date = kind, today
        self.checkin_existed = is_done(self.vault, kind, today)
        self.checkin_window = window
        force_foreground(window)

    def _review_date(self, week, fallback):
        """The date of that week's review (done on the phone), which held-change answers count for."""
        from checkins import load_weekly
        rec = load_weekly(self.vault, week) if week else None
        return rec.for_date if rec is not None else fallback

    def apply_change_decisions(self, decisions: dict, today) -> None:
        from scheduler import schedule_from_config

        for key, decision in decisions.items():
            if decision not in ("confirm", "drop"):
                continue
            result = self.guard.decide(key, decision, today)
            if result == "applied":
                self.cfg[key] = self.guard.accepted(key)
                logging.info("Applied held change to %s after the cooling-off", key)
            elif result == "dropped":
                write_config_value(key, self.guard.accepted(key))  # put the setting back
                self.cfg[key] = self.guard.accepted(key)
        self.schedule = schedule_from_config(self.cfg)
        self.publish_settings()

    def _checkin_closed(self, event, window):
        if event.widget is window:
            self.checkin_window = None

    def show(self):
        root = self.root
        if root.state() != "normal":
            root.update_idletasks()
            w, h = root.winfo_reqwidth(), root.winfo_reqheight()
            x = (root.winfo_screenwidth() - w) // 2
            y = max(40, root.winfo_screenheight() // 3 - h // 2)
            root.geometry(f"+{x}+{y}")
            root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        root.focus_force()
        self.text.focus_set()
        force_foreground(root)

    def hide(self):
        if self.recorder.active:
            self.recorder.stop()  # an unfinished recording is discarded
            self.set_mic("idle")
        self.set_status(HINT)
        self.root.withdraw()  # the typed draft stays for next time

    def quit(self):
        logging.info("Quitting")
        if self.recorder.active:
            self.recorder.stop()
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                logging.exception("Could not remove the tray icon")
        self.root.destroy()

    # -- voice ----------------------------------------------------------------
    def toggle_record(self, event=None):
        if self.transcribing:
            self.set_status("Still transcribing the last recording…")
            return "break"
        if self.recorder.active:
            audio = self.recorder.stop()
            self.set_mic("idle")
            if len(audio) < SAMPLE_RATE * 0.3:
                self.set_status("Too short, nothing recorded")
                return "break"
            self.transcribing = True
            self.set_mic("transcribing")
            loading = not self.transcriber.ready.is_set()
            self.set_status("Loading voice model, then transcribing…" if loading else "Transcribing…")
            threading.Thread(target=self._transcribe_worker, args=(audio,), daemon=True).start()
        else:
            # Start loading the voice model while you talk, so it's ready when you stop.
            self.transcriber.warm_up()
            try:
                self.recorder.start()
            except Exception as exc:
                logging.exception("Microphone error")
                self.set_status(f"Microphone error: {exc}", error=True)
                return "break"
            self.set_mic("recording")
            self.set_status("Listening… press Ctrl+R to stop")
        return "break"

    def _transcribe_worker(self, audio):
        try:
            text, language = self.transcriber.transcribe(audio)
            self.events.put(("transcribed", {"audio": audio, "text": text, "language": language}))
        except Exception as exc:
            logging.exception("Transcription failed")
            self.events.put(("status", f"Transcription failed: {exc}"))

    def on_transcribed(self, result):
        import numpy as np

        self.transcribing = False
        self.set_mic("idle")
        if not result["text"]:
            self.set_status("Didn't catch any words, try again")
            return
        current = self.text.get("1.0", "end").strip()
        self.text.insert("end", (" " if current else "") + result["text"])
        if self.pending_voice:
            pv = self.pending_voice
            pv["audio"] = np.concatenate([pv["audio"], result["audio"]])
            pv["transcript"] = f"{pv['transcript']} {result['text']}".strip()
        else:
            self.pending_voice = {
                "audio": result["audio"],
                "transcript": (current + " " + result["text"]).strip(),
                "language": result["language"],
            }
        self.set_status("Check the text, then Enter to save")
        self.text.focus_set()

    # -- saving ---------------------------------------------------------------
    def save(self, event=None):
        text = self.text.get("1.0", "end").strip()
        if self.recorder.active:
            self.set_status("Stop the recording first (Ctrl+R)")
            return "break"
        if self.transcribing:
            self.set_status("Still transcribing…")
            return "break"
        if not text:
            self.set_status("Nothing to save yet")
            return "break"
        pv = self.pending_voice
        try:
            path = save_thought(
                self.vault,
                text,
                source="voice" if pv else "text",
                private=self.private,
                audio=pv["audio"] if pv else None,
                transcript=pv["transcript"] if pv else None,
                language=pv["language"] if pv else None,
                model=self.cfg["whisper_model"] if pv else None,
                keep_audio=bool(self.cfg.get("keep_audio", True)),
            )
        except Exception as exc:
            if self.private:
                logging.error("Could not save a personal thought: %s", type(exc).__name__)
            else:
                logging.exception("Could not save the thought")
            self.set_status(f"Could not save: {exc}", error=True)
            return "break"
        if self.private:
            logging.info("Saved a personal thought")  # never its name: file names start with its words
        else:
            logging.info("Saved %s", path)
        self.text.delete("1.0", "end")
        self.pending_voice = None
        if self.private:
            self.toggle_private()  # personal is per thought; the next one starts shared
        self.set_status("Saved ✓")
        self.root.after(500, self.hide)
        return "break"


def main() -> None:
    logging.basicConfig(
        filename=LOG_PATH, level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8",
    )
    prepare_background_process()
    if "--quit" in sys.argv:
        send_command(b"quit")  # stop a running copy, e.g. before reinstalling
        return

    events: queue.Queue = queue.Queue()
    if claim_single_instance(lambda command: events.put((command, None))) is None:
        return  # already running: the running copy opens its popup

    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-DPI screens
        except Exception:
            pass

    cfg = load_config()
    app = CaptureApp(cfg, events)

    bindings, errors = hotkey_bindings(
        cfg, show=lambda: events.put(("show", None)), checkin=lambda: events.put(("checkin_now", None))
    )
    for message in errors:
        events.put(("error", message))

    if sys.platform == "win32" and bindings:
        labels = []
        for key in ("hotkey", "checkin_hotkey"):  # same order and filter as hotkey_bindings
            try:
                parse_hotkey(str(cfg.get(key, "")))
                labels.append(hotkey_label(str(cfg[key])))
            except ValueError:
                pass
        threading.Thread(
            target=hotkey_loop,
            args=(bindings, labels, lambda message: events.put(("error", message))),
            daemon=True,
        ).start()

    if "--show" in sys.argv:
        events.put(("show", None))
    app.root.mainloop()


if __name__ == "__main__":
    main()
