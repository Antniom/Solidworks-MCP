"""
Popups of the Simulation solver, which runs in its own process (star.exe) and leaves the SolidWorks main
window enabled. The popup here is a real MessageBox in a grandchild process, below a fake enabled frame.
"""

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("Win32 only", allow_module_level=True)

from solidworks_mcp.core.com_worker import STAWorker, SolidWorksModalBlockedException
from solidworks_mcp.utils import dialog_manager as dm

TEXT = ("Excessive displacements detected. \nCommon reasons: \n- Unstable study setup \n- Large deflections \n"
        "Click 'No' to finish solving.")
TITLE = "Simulation popup test"
# parent (cwanalysisproc.exe) -> child (star.exe) -> MessageBox without an owner; exit code = button ID
CHILD = f"import ctypes, sys; sys.exit(ctypes.windll.user32.MessageBoxW(None, {TEXT!r}, {TITLE!r}, int(sys.argv[1])))"
PARENT = f"import subprocess, sys; sys.exit(subprocess.run([sys.executable, '-c', {CHILD!r}, sys.argv[1]]).returncode)"
MB_OK, MB_YESNOCANCEL = 0, 3


@pytest.fixture(autouse=True)
def this_process_is_solidworks(monkeypatch):
    monkeypatch.setattr(dm, "get_sldworks_pids", lambda: [os.getpid()])
    monkeypatch.setattr(dm, "_process_image_path", lambda pid: r"C:\SOLIDWORKS\Simulation\star.exe")
    # An enabled main window: what SolidWorks has during a solve.
    monkeypatch.setattr(dm, "get_main_solidworks_hwnd", lambda target_pid=None: dm.user32.GetDesktopWindow())


class SolverPopup:
    def __init__(self, kind=MB_YESNOCANCEL):
        self.kind = kind

    def __enter__(self):
        self.proc = subprocess.Popen([sys.executable, "-c", PARENT, str(self.kind)])
        return self

    def wait_shown(self):
        deadline = time.time() + 15
        while time.time() < deadline:
            dlg = dm.find_blocking_modal_dialog()
            if dlg:
                return dlg
            time.sleep(0.1)
        raise AssertionError("popup not detected")

    def __exit__(self, *exc):
        if self.proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)


def test_popup_of_the_solver_process_is_found_with_text_and_buttons():
    with SolverPopup() as popup:
        dlg = popup.wait_shown()
        assert dm.list_active_dialogs() == [], "the old check needs a disabled main window"
        assert dlg["title"] == TITLE and dlg["pid"] != os.getpid()
        text = dm.describe_dialog(dlg)
        assert "Excessive displacements detected" in text
        assert len([b for b in dlg["buttons"] if b["id"] in (2, 6, 7)]) == 3


@pytest.mark.parametrize("action, button_id", [("No", 7), ("Yes", 6), ("Cancel", 2)])
def test_dismiss_presses_the_button_that_was_asked_for(action, button_id):
    with SolverPopup() as popup:
        dlg = popup.wait_shown()
        res = dm.dismiss_dialog(dlg["hwnd"], action=action)
        assert res["success"], res
        assert popup.proc.wait(10) == button_id


def test_program_that_is_not_part_of_solidworks_is_ignored(monkeypatch):
    monkeypatch.setattr(dm, "_process_image_path", lambda pid: r"C:\Program Files\Microsoft Office\WINWORD.EXE")
    with SolverPopup():
        time.sleep(2.0)
        assert dm.find_blocking_modal_dialog() is None


def test_text_in_an_edit_box_is_part_of_the_description():
    # The real popup (SW 2025): the question is in an edit box, the label is only a help article.
    dlg = {"title": "Simulation", "messages": ["See Knowledge Base article QA00000118617"],
           "edits": [{"text": "Excessive displacements detected. \r\nCommon reasons: ...", "visible": True}],
           "buttons": [{"text": "Yes", "visible": True}, {"text": "No", "visible": True},
                       {"text": "Cancel", "visible": True}, {"text": "Button1", "visible": False}]}
    assert dm.describe_dialog(dlg) == (
        "Simulation: Excessive displacements detected. Common reasons: ... See Knowledge Base article "
        "QA00000118617 [buttons: Yes, No, Cancel]")


def test_dismiss_skips_a_hidden_button_with_the_same_caption(monkeypatch):
    # "Solver failed. Do you want to restart?" (SW 2025) has a hidden Yes before the visible one.
    real = dm.inspect_child_controls

    def with_hidden_yes(hwnd):
        controls = real(hwnd)
        if controls["buttons"]:
            controls["buttons"].insert(0, {"hwnd": 0, "id": 1163, "text": "Yes", "visible": False, "enabled": True})
        return controls

    monkeypatch.setattr(dm, "inspect_child_controls", with_hidden_yes)
    with SolverPopup() as popup:
        res = dm.dismiss_dialog(popup.wait_shown()["hwnd"], action="Yes")
        assert res["success"] and res["button"]["visible"], res
        assert popup.proc.wait(10) == 6


def _prompts_with(monkeypatch, buttons):
    """list_unlocked_prompts for one helper dialog that has these (caption, id) buttons."""
    monkeypatch.setattr(dm, "inspect_child_controls", lambda hwnd: {"messages": ["x"], "edits": [], "buttons": [
        {"hwnd": 1, "id": i, "text": t, "visible": True, "enabled": True} for t, i in buttons]})
    with SolverPopup():
        deadline = time.time() + 5
        found = []
        while time.time() < deadline and not found:
            found = dm.list_unlocked_prompts()
            time.sleep(0.1)
        return found


def test_solver_progress_window_is_not_a_popup(monkeypatch):
    # The buttons of the real solver window (SW 2025, read from a running solve).
    solver = [("Pause", 1001), ("Cancel", 1002), ("More>>", 1003), ("Study", 1032), ("Solver", 1033),
              ("Convergence Plot", 1015), ("Solver Parameter", 1016), ("Less<<", 1019), ("", 1038)]
    assert _prompts_with(monkeypatch, solver) == []


def test_waiting_call_returns_the_popup_and_reports_the_end_later():
    worker = STAWorker("popup-test")
    done = threading.Event()

    def solve():
        done.wait(20)
        return {"success": True, "message": "solved"}, None, None, 1

    async def run():
        return await worker.run_async(solve, tool_name="mesh_and_run_simulation", timeout=30, watchdog_timeout=0.5)

    try:
        with SolverPopup() as popup:
            with pytest.raises(SolidWorksModalBlockedException) as err:
                asyncio.run(run())
            assert "Excessive displacements" in str(err.value) and "buttons:" in str(err.value)
            assert worker.paused_call_report()["waiting_call"]["tool"] == "mesh_and_run_simulation"
            dm.dismiss_dialog(err.value.dialog_info["hwnd"], action="No")
            assert popup.proc.wait(10) == 7
        done.set()
        deadline = time.time() + 5
        while time.time() < deadline and "finished_call" not in worker.paused_call_report():
            time.sleep(0.05)
        call = worker.paused_call_report()["finished_call"]
        assert call["success"] is True and call["message"] == "solved"
    finally:
        done.set()
        worker.stop()


# --- the background watch started by the hook -------------------------------------------------------

def _watch_module():
    spec = importlib.util.spec_from_file_location("popup_watch", "scripts/popup_watch.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeDm:
    describe_dialog = staticmethod(dm.describe_dialog)

    def __init__(self, dialog=lambda t: None, solving=lambda t: True, running=lambda t: True):
        self.t, self._dialog, self._solving, self._running = 0.0, dialog, solving, running

    def get_sldworks_pids(self):
        return [1] if self._running(self.t) else []

    def get_helper_pids(self):
        return {2: "star.exe"} if self._solving(self.t) else {3: "sldprocmon.exe"}

    def find_blocking_modal_dialog(self):
        return self._dialog(self.t)

    def sleep(self, s):
        self.t += s


def _watch(fake):
    mod = _watch_module()
    return mod, mod.watch(fake, clock=lambda: fake.t, sleep=fake.sleep)


def test_watch_reports_a_popup_that_stays_open():
    popup = {"hwnd": 5, "title": "Simulation", "messages": ["Excessive displacements detected."],
             "buttons": [{"text": "&Yes"}, {"text": "&No"}, {"text": "Cancel"}]}
    fake = FakeDm(dialog=lambda t: popup if t >= 100 else None)
    mod, found = _watch(fake)
    assert found is popup and 100 + mod.GRACE_S <= fake.t <= 100 + mod.GRACE_S + 3 * mod.POLL_S
    text = mod.message(fake, found)
    assert "Excessive displacements" in text and "Yes, No, Cancel" in text


def test_watch_ignores_a_popup_that_was_answered_in_time():
    fake = FakeDm(dialog=lambda t: {"hwnd": 5} if 10 <= t < 20 else None, solving=lambda t: t < 30)
    mod, found = _watch(fake)
    assert found is None and fake.t >= mod.IDLE_S


def test_watch_ends_when_solidworks_closes():
    fake = FakeDm(running=lambda t: t < 10)
    _, found = _watch(fake)
    assert found is None and fake.t <= 12


def test_hook_file_and_launcher():
    hooks = json.loads(Path("hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    entry = hooks["PreToolUse"][0]
    handler = entry["hooks"][0]
    assert handler["asyncRewake"] is True and handler["command"] == "cmd"
    assert handler["args"][-1] == "${CLAUDE_PLUGIN_ROOT}/scripts/popup-watch.cmd"
    import re
    assert re.search(entry["matcher"], "mcp__plugin_solidcadworks_solidworks__mesh_and_run_simulation")
    assert not re.search(entry["matcher"], "mcp__plugin_solidcadworks_solidworks__inspect_model")
    script = Path("scripts/popup-watch.cmd").read_bytes()
    assert b"\r\n" in script and b"\n" not in script.replace(b"\r\n", b"")


def test_watch_loads_only_the_dialog_manager():
    code = ("import sys, runpy; m = runpy.run_path('scripts/popup_watch.py', run_name='x'); d = m['load_dialog_manager']();"
            "assert callable(d.find_blocking_modal_dialog); assert 'solidworks_mcp.server' not in sys.modules;"
            "assert 'pythoncom' not in sys.modules; print('ok')")
    out = subprocess.run([sys.executable, "-S", "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == "ok", out.stderr
