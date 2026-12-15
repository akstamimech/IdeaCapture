"""Idea Capture: press a hotkey, type or speak a thought, and it lands in your Idea Vault.

Each thought is saved as one Markdown file with a details header (date, time, device,
input type and so on) in a dated folder tree inside your personal OneDrive:

    Idea Vault/
        thoughts/2026/12/2026-12-15_224233_drone-tag-with-light-trails.md
        audio/2026/12/2026-12-15_224233_drone-tag-with-light-trails.wav
"""
from __future__ import annotations

import ctypes
import gc
import json
import logging
import os
import platform
import queue
import re
import socket
import sys
import threading
import time
import unicodedata
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path

APP_NAME = "Idea Capture"
APP_VERSION = "0.2.0"
SCHEMA_VERSION = 1
APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "idea_capture.log"
INSTANCE_PORT = 48213
SAMPLE_RATE = 16000

DEFAULT_CONFIG = {
    # Leave empty to use "Idea Vault" inside your personal OneDrive.
    "vault_path": "",
    # Modifiers: ctrl, alt, shift, win. Keys: a letter, a digit, space or F1-F24.
    "hotkey": "ctrl+alt+i",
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
}

VAULT_README = """# Idea Vault

Every thought captured with Idea Capture lives here as one Markdown file.

## Folders

- `thoughts/YYYY/MM/` holds one `.md` file per thought, named
  `YYYY-MM-DD_HHMMSS_first-few-words.md`.
- `audio/YYYY/MM/` holds the original recording of a voice thought, with the same
  name as its thought file.
- `vault.json` records the schema version of this vault.

Folders are by date on purpose: themes are meant to emerge from the ideas themselves
(clustering, embeddings), not from filing decisions made at capture time.

## Thought file format

Each file starts with a YAML header between `---` lines, then the thought as plain text.

| Field | Meaning |
| --- | --- |
| id | Unique id of the thought |
| created | Local date and time with UTC offset (ISO 8601) |
| created_utc | The same moment in UTC |
| timezone | Local time zone name at capture |
| device | Name of the computer it was captured on |
| os | Operating system |
| source | `text` or `voice` |
| audio | Path of the recording, relative to the vault (voice only) |
| audio_seconds | Length of the recording (voice only) |
| transcriber | Speech-to-text model used (voice only) |
| language | Language detected in the recording (voice only) |
| edited_after_transcription | Whether the transcript was changed before saving (voice only) |
| raw_transcript | The unedited transcript, when it was edited (voice only) |
| tags | Free tags, empty at capture |
| app | App and version that wrote the file |
| schema | Version of this format |

The files open as-is in Obsidian and any text editor.
"""


# ---------------------------------------------------------------------------
# Config and vault location
# ---------------------------------------------------------------------------

def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            logging.exception("Could not read config.json, using defaults")
    else:
        try:
            CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        except OSError:
            logging.exception("Could not write default config.json")
    return cfg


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


def ensure_vault(root: Path) -> None:
    (root / "thoughts").mkdir(parents=True, exist_ok=True)
    (root / "audio").mkdir(exist_ok=True)
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(VAULT_README, encoding="utf-8")
    meta = root / "vault.json"
    if not meta.exists():
        meta.write_text(
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "created": datetime.now().astimezone().isoformat(timespec="seconds"),
                },
                indent=2,
            ),
            encoding="utf-8",
        )


# ---------------------------------------------------------------------------
# Writing thoughts
# ---------------------------------------------------------------------------

def slugify(text: str, max_words: int = 6, max_len: int = 48) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", ascii_text.lower())[:max_words]
    slug = "-".join(words)[:max_len].strip("-")
    return slug or "idea"


def yaml_value(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(json.dumps(str(v), ensure_ascii=False) for v in value) + "]"
    # A JSON string is also a valid YAML string, quotes and newlines escaped.
    return json.dumps(str(value), ensure_ascii=False)


def write_wav(path: Path, audio) -> None:
    import numpy as np

    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())


def save_thought(
    root: Path,
    text: str,
    *,
    source: str = "text",
    audio=None,
    transcript: str | None = None,
    language: str | None = None,
    model: str | None = None,
    keep_audio: bool = True,
    now: datetime | None = None,
) -> Path:
    now = now or datetime.now().astimezone()
    text = text.strip()
    rel_dir = Path(f"{now:%Y}") / f"{now:%m}"
    thought_dir = root / "thoughts" / rel_dir
    thought_dir.mkdir(parents=True, exist_ok=True)

    stem = f"{now:%Y-%m-%d_%H%M%S}_{slugify(text)}"
    path = thought_dir / f"{stem}.md"
    n = 2
    while path.exists():
        path = thought_dir / f"{stem}-{n}.md"
        n += 1

    fields: dict = {
        "id": str(uuid.uuid4()),
        "created": now.isoformat(timespec="seconds"),
        "created_utc": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timezone": now.tzname(),
        "device": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "source": source,
    }

    if source == "voice":
        audio_rel = None
        seconds = None
        if audio is not None:
            seconds = round(len(audio) / SAMPLE_RATE, 1)
            if keep_audio:
                audio_dir = root / "audio" / rel_dir
                audio_dir.mkdir(parents=True, exist_ok=True)
                audio_path = audio_dir / f"{path.stem}.wav"
                write_wav(audio_path, audio)
                audio_rel = audio_path.relative_to(root).as_posix()
        edited = transcript is not None and transcript.strip() != text
        fields.update(
            {
                "audio": audio_rel,
                "audio_seconds": seconds,
                "transcriber": f"faster-whisper {model}" if model else None,
                "language": language,
                "edited_after_transcription": edited,
            }
        )
        if edited:
            fields["raw_transcript"] = (transcript or "").strip()

    fields["tags"] = []
    fields["app"] = f"idea-capture {APP_VERSION}"
    fields["schema"] = SCHEMA_VERSION

    header = "".join(f"{key}: {yaml_value(value)}\n" for key, value in fields.items())
    content = f"---\n{header}---\n\n{text}\n"

    # Write to a temporary name first so OneDrive never syncs a half-written file.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)
    return path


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


def hotkey_loop(mods: int, vk: int, on_press, on_error) -> None:
    import ctypes.wintypes

    user32 = ctypes.windll.user32
    mod_norepeat = 0x4000
    wm_hotkey = 0x0312
    if not user32.RegisterHotKey(None, 1, mods | mod_norepeat, vk):
        on_error("That hotkey is taken by another app. Change it in config.json.")
        return
    msg = ctypes.wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == wm_hotkey:
            on_press()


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


def start_tray(events: queue.Queue, hotkey: str):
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

BG = "#f7f7f5"
INK = "#1f1f1f"
QUIET = "#6b6b6b"
ACCENT = "#3b5bdb"
HINT = "Enter save  ·  Shift+Enter new line  ·  Ctrl+R voice  ·  Esc hide"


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

        self.root = root = tk.Tk()
        root.title(APP_NAME)
        root.configure(bg=BG)
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.protocol("WM_DELETE_WINDOW", self.hide)

        frame = tk.Frame(root, bg=BG, padx=18, pady=14)
        frame.pack(fill="both", expand=True)
        tk.Label(
            frame, text="What's the idea?", bg=BG, fg=INK, font=("Segoe UI", 12, "bold")
        ).pack(anchor="w")

        self.text = tk.Text(
            frame, width=62, height=6, wrap="word", font=("Segoe UI", 11), undo=True,
            relief="flat", padx=10, pady=8, bg="white", fg=INK, insertbackground=INK,
            highlightthickness=1, highlightbackground="#d9d9d6", highlightcolor=ACCENT,
        )
        self.text.pack(fill="both", pady=(8, 10))

        row = tk.Frame(frame, bg=BG)
        row.pack(fill="x")
        self.status = tk.Label(row, text=HINT, bg=BG, fg=QUIET, font=("Segoe UI", 9), anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        self.save_btn = tk.Button(row, text="Save", width=8, command=self.save, relief="flat",
                                  bg=ACCENT, fg="white", activebackground="#304cbb",
                                  activeforeground="white", font=("Segoe UI", 10))
        self.save_btn.pack(side="right")
        self.rec_btn = tk.Button(row, text="Record", width=8, command=self.toggle_record,
                                 relief="flat", bg="#e9e9e6", fg=INK, font=("Segoe UI", 10))
        self.rec_btn.pack(side="right", padx=(0, 8))

        where = vault_note or f"Saving to {self.vault}"
        tk.Label(frame, text=where, bg=BG, fg=QUIET, font=("Segoe UI", 8), anchor="w").pack(
            fill="x", pady=(8, 0)
        )

        self.text.bind("<Return>", self.save)
        self.text.bind("<Shift-Return>", lambda e: None)  # falls through to a new line
        self.text.bind("<Control-r>", self.toggle_record)
        self.text.bind("<Control-R>", self.toggle_record)
        self.text.bind("<Control-Shift-Q>", lambda e: self.quit())
        root.bind("<Escape>", lambda e: self.hide())

        self.tray = start_tray(events, cfg["hotkey"]) if cfg.get("tray_icon", True) else None

        root.withdraw()
        root.after(100, self.poll)
        root.after(60_000, self.idle_check)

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
                elif kind == "transcribed":
                    self.on_transcribed(payload)
                elif kind == "status":
                    self.transcribing = False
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
        self.status.config(text=message, fg="#c92a2a" if error else QUIET)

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
            self.rec_btn.config(text="Record")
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
            self.rec_btn.config(text="Record")
            if len(audio) < SAMPLE_RATE * 0.3:
                self.set_status("Too short, nothing recorded")
                return "break"
            self.transcribing = True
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
            self.rec_btn.config(text="Stop")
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
                audio=pv["audio"] if pv else None,
                transcript=pv["transcript"] if pv else None,
                language=pv["language"] if pv else None,
                model=self.cfg["whisper_model"] if pv else None,
                keep_audio=bool(self.cfg.get("keep_audio", True)),
            )
        except Exception as exc:
            logging.exception("Could not save the thought")
            self.set_status(f"Could not save: {exc}", error=True)
            return "break"
        logging.info("Saved %s", path)
        self.text.delete("1.0", "end")
        self.pending_voice = None
        self.set_status("Saved ✓")
        self.root.after(500, self.hide)
        return "break"


def main() -> None:
    logging.basicConfig(
        filename=LOG_PATH, level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8",
    )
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

    try:
        mods, vk = parse_hotkey(cfg["hotkey"])
    except ValueError as exc:
        events.put(("error", f"{exc}. Using ctrl+alt+i."))
        mods, vk = parse_hotkey(DEFAULT_CONFIG["hotkey"])

    if sys.platform == "win32":
        threading.Thread(
            target=hotkey_loop,
            args=(mods, vk, lambda: events.put(("show", None)),
                  lambda message: events.put(("error", message))),
            daemon=True,
        ).start()

    if "--show" in sys.argv:
        events.put(("show", None))
    app.root.mainloop()


if __name__ == "__main__":
    main()
