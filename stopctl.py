"""Hard-stop and process helpers for Goldie.

Press F12 at any time (even while the game has focus) to stop instantly.
That writes a STOP file, blocks further mouse input, and kills the bot/runner
process tree. It never kills the control panel, the game, or other apps, and
it never auto-restarts after a user stop.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STOP = os.path.join(HERE, "STOP")
RESUME = os.path.join(HERE, "RESUME")
LAST_STOP = os.path.join(HERE, "LAST_STOP")
CREATE_NO_WINDOW = 0x08000000
_MARKERS = ("runner.py", "bot.py")

_flag = threading.Event()
_reason = ["STOP file present"]
_hook_ref = []  # keep ctypes callback and hook handle alive
_hook_lock = threading.Lock()


class StopRequested(Exception):
    """Raised when the user has asked the bot to stop (F12, Stop, STOP file)."""


def set_home(path):
    """Point STOP/RESUME paths at a folder (used by tests)."""
    global HERE, STOP, RESUME, LAST_STOP
    HERE = os.path.abspath(path)
    STOP = os.path.join(HERE, "STOP")
    RESUME = os.path.join(HERE, "RESUME")
    LAST_STOP = os.path.join(HERE, "LAST_STOP")


def reason():
    return _reason[0]


def should_stop():
    return _flag.is_set() or os.path.exists(STOP)


def request_stop(why="STOP file present"):
    """Set the in-process flag and write the STOP file. Does not kill processes."""
    _reason[0] = why
    _flag.set()
    try:
        open(STOP, "w").close()
    except OSError:
        pass
    try:
        with open(LAST_STOP, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def clear_stop():
    """Clear a previous stop. Only call this on an explicit user start."""
    _flag.clear()
    _reason[0] = "STOP file present"
    for p in (STOP, RESUME):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def recently_stopped(seconds=8):
    try:
        age = time.time() - os.path.getmtime(LAST_STOP)
    except OSError:
        return False
    return 0 <= age < seconds


def check():
    if should_stop():
        raise StopRequested(_reason[0] if _flag.is_set() else "STOP file present")


def _process_lines():
    """(pid, command_line, executable_path) for processes whose command line we can read."""
    if os.name != "nt":
        return []
    cmd = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.CommandLine } | "
        "ForEach-Object { $_.ProcessId.ToString() + [char]9 + $_.ExecutablePath + [char]9 + $_.CommandLine }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", cmd],
            text=True, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue
        try:
            rows.append((int(parts[0]), parts[2], parts[1] or ""))
        except ValueError:
            continue
    return rows


def is_our_bot(cmdline, exe="", here=None):
    """True for this folder's runner.py / bot.py, never for gui.py, farm.py, or other apps."""
    cl = (cmdline or "").replace("/", "\\").lower()
    ex = (exe or "").replace("/", "\\").lower()
    root = (here or HERE).replace("/", "\\").lower()
    venv = os.path.join(here or HERE, "venv", "Scripts").replace("/", "\\").lower()
    if "farm.py" in cl or "gui.py" in cl:
        return False
    if not any(m in cl for m in _MARKERS):
        return False
    if root in cl or venv in cl or "goldiebot" in cl:
        return True
    if root in ex or venv in ex:
        return True
    if cl.lstrip().startswith("venv\\scripts\\python") or "--until-empty" in cl:
        return True
    return False


def is_our_launcher(cmdline, exe="", here=None):
    """The run_gold_zombies.cmd / run_until_empty.cmd console, so a restart can close it."""
    cl = (cmdline or "").replace("/", "\\").lower()
    root = (here or HERE).replace("/", "\\").lower()
    if "run_gold_zombies.cmd" in cl or "run_until_empty.cmd" in cl:
        if root in cl or "goldiebot" in cl:
            return True
    return False


def farming_pids():
    return [pid for pid, cl, ex in _process_lines() if is_our_bot(cl, ex)]


def launcher_pids():
    return [pid for pid, cl, ex in _process_lines() if is_our_launcher(cl, ex)]


def kill_bot_processes():
    """Kill runner.py / bot.py trees (and this folder's run_*.cmd consoles).

    Never kills gui.py, farm.py, LastWar, NinjaTrader, or other apps.
    Returns the PIDs we tried to kill.
    """
    me = os.getpid()
    pids = []
    for pid in farming_pids() + launcher_pids():
        if pid not in pids:
            pids.append(pid)
    others = [p for p in pids if p != me]
    for pid in others:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True, creationflags=CREATE_NO_WINDOW,
                )
            except Exception:
                pass
        else:
            try:
                os.kill(pid, 15)
            except OSError:
                pass
    return pids


def hard_stop(why="F12", timeout=20):
    """Write STOP, block input, and kill the bot process tree. Returns True if nothing is left running."""
    request_stop(why)
    kill_bot_processes()
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not farming_pids():
            return True
        time.sleep(0.3)
        kill_bot_processes()
    return not farming_pids()


def _f12_async():
    try:
        hard_stop("F12")
    except Exception:
        request_stop("F12")
    # If this process is the bot or runner, exit so no further input is sent.
    try:
        cl = " ".join(sys.argv).replace("/", "\\").lower()
        if "bot.py" in cl or "runner.py" in cl:
            os._exit(0)
    except Exception:
        pass


def install_hotkey():
    """Listen for F12 globally. Safe to call more than once. No-op if the hook cannot be set."""
    if os.name != "nt":
        return False
    with _hook_lock:
        if _hook_ref:
            return True
        try:
            import ctypes
            import ctypes.wintypes as wt
        except Exception:
            return False

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wt.DWORD),
                ("scanCode", wt.DWORD),
                ("flags", wt.DWORD),
                ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        WH_KEYBOARD_LL = 13
        WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
        VK_F12 = 0x7B
        user32 = ctypes.windll.user32
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wt.WPARAM, wt.LPARAM)

        @HOOKPROC
        def _ll_hook(nCode, wParam, lParam):
            try:
                if nCode >= 0 and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    if info.vkCode == VK_F12:
                        threading.Thread(target=_f12_async, daemon=True).start()
                        return 1
            except Exception:
                pass
            return user32.CallNextHookEx(_hook_ref[1] if len(_hook_ref) > 1 else None, nCode, wParam, lParam)

        def _loop():
            hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, _ll_hook, ctypes.windll.kernel32.GetModuleHandleW(None), 0)
            if not hook:
                return
            _hook_ref.append(hook)
            msg = wt.MSG()
            while not _flag.is_set():
                while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
                time.sleep(0.02)
            try:
                user32.UnhookWindowsHookEx(hook)
            except Exception:
                pass

        _hook_ref.append(_ll_hook)  # prevent GC of the callback
        t = threading.Thread(target=_loop, name="goldie-f12", daemon=True)
        t.start()
        return True
