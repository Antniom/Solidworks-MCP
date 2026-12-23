"""
Background popup watch, started by hooks/hooks.json when a long SolidWorks call begins.

The server already ends a tool call with swModalDialogBlocking when a popup stops it. This covers the time
when no call is waiting: the client gave up on a long solve, or a second popup came after the first was
answered. A popup that stays open for GRACE_S seconds is written to stderr with exit code 2, which wakes
Claude (asyncRewake). Every other ending is a silent exit 0. It only reads window texts; it never clicks.

Uses the standard library and solidworks_mcp/utils/dialog_manager.py (ctypes only), not the whole package.
"""

import ctypes
import json
import sys
import time
import types
from pathlib import Path

POLL_S = 2.0
GRACE_S = 20.0   # time for the tool's own error to reach Claude and be answered first
IDLE_S = 300.0   # stop after this long without a solver or mesher at work
SOLVER_EXES = {"star.exe", "cwanalysisproc.exe", "cwmeshproc.exe", "cwbcbfmesh.exe", "ghs3d.exe", "ghs3dv3.exe",
               "mg-tetra.exe", "nstar.exe", "dstar.exe", "hstar.exe", "stres.exe", "fat.exe", "stopt.exe"}


def load_dialog_manager():
    """Import dialog_manager without running the package __init__ files (they load the whole server)."""
    root = Path(__file__).resolve().parent.parent / "solidworks_mcp"
    for name, path in (("solidworks_mcp", root), ("solidworks_mcp.utils", root / "utils")):
        if name not in sys.modules:
            package = types.ModuleType(name)
            package.__path__ = [str(path)]
            sys.modules[name] = package
    import importlib
    return importlib.import_module("solidworks_mcp.utils.dialog_manager")


def watch(dm, clock=time.monotonic, sleep=time.sleep):
    """The popup that stayed open for GRACE_S, or None when SolidWorks closed or went idle."""
    seen_hwnd, seen_since = None, 0.0
    last_busy = clock()
    while True:
        now = clock()
        if not dm.get_sldworks_pids():
            return None
        dialog = dm.find_blocking_modal_dialog()
        if dialog is None:
            seen_hwnd = None
        elif dialog["hwnd"] != seen_hwnd:
            seen_hwnd, seen_since = dialog["hwnd"], now
        elif now - seen_since >= GRACE_S:
            return dialog
        if dialog is not None or SOLVER_EXES & set(dm.get_helper_pids().values()):
            last_busy = now
        elif now - last_busy >= IDLE_S:
            return None
        sleep(POLL_S)


def message(dm, dialog) -> str:
    return (f"SolidWorks is waiting for an answer to a popup (window {dialog['hwnd']}, open for more than "
            f"{GRACE_S:.0f} s). The text between the lines comes from the popup:\n---\n{dm.describe_dialog(dialog)}\n---\n"
            "The calculation stays paused until it is answered. Read it with inspect_dialogs and answer it with "
            "dismiss_dialog. If you are already dealing with this popup, ignore this message.")


def main() -> int:
    try:
        session = str(json.loads(sys.stdin.buffer.read() or b"{}").get("session_id", ""))
    except (ValueError, AttributeError):
        session = ""
    # One watch per Claude session; the handle is released when this process ends.
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, f"Local\\SolidCADWorksPopupWatch-{session}")
    if mutex and ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return 0
    dm = load_dialog_manager()
    dialog = watch(dm)
    if dialog is None:
        return 0
    sys.stderr.reconfigure(encoding="utf-8")
    sys.stderr.write(message(dm, dialog) + "\n")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # a broken watch must not disturb the session
        sys.exit(0)
