import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TZ = timezone(timedelta(hours=1))


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 12, 15, 18, 5, tzinfo=TZ)


@pytest.fixture
def vault(tmp_path) -> Path:
    from vault import ensure_vault  # imported here so collection works before vault.py exists

    root = tmp_path / "Idea Vault"
    ensure_vault(root)
    return root


def new_tk():
    """tk.Tk(), retried: on some Windows PCs Tk intermittently fails to read its own startup
    files ("Can't find a usable init.tcl", "invalid command name tcl_findLibrary") when many
    roots are created. Only creating the root is retried; every assertion fails as usual."""
    import time
    import tkinter as tk

    for attempt in range(3):
        try:
            return tk.Tk()
        except tk.TclError as exc:
            if attempt == 2:
                raise
            time.sleep(0.5)


def retrying_tk_class():
    """A tkinter.Tk subclass whose creation retries like new_tk(), for code that calls tk.Tk()
    itself (the whole app). Patch it in with monkeypatch.setattr(tkinter, "Tk", ...)."""
    import time
    import tkinter as tk

    class RetryTk(tk.Tk):
        def __init__(self, *args, **kwargs):
            for attempt in range(3):
                try:
                    super().__init__(*args, **kwargs)
                    return
                except tk.TclError:
                    if attempt == 2:
                        raise
                    time.sleep(0.5)

    return RetryTk
