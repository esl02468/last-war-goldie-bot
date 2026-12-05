"""One-button Farm Goldie control.

Double-click the "Farm Goldie" desktop shortcut (or run: python farm.py --toggle --gui):

- If the bot is not running: place the Last War window, dismiss leftover popups,
  and farm until free stamina (and free items) are used up. Never spends gems.
- If it is already running: stop it cleanly with the STOP file.

The control-panel "Farm until empty" button calls the same functions.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

import stopctl

HERE = os.path.dirname(os.path.abspath(__file__))
STOP = os.path.join(HERE, "STOP")
CFG = os.path.join(HERE, "config.json")
EXAMPLE = os.path.join(HERE, "config.example.json")
STATS = os.path.join(HERE, "stats.json")
LOG = os.path.join(HERE, "bot.log")
ICON = os.path.join(HERE, "assets", "farm.ico")
CREATE_NO_WINDOW = 0x08000000
__version__ = "3.3.0"

# Command lines that mean a Goldie bot/runner from this folder is alive.
_MARKERS = ("runner.py", "bot.py")


def load_cfg():
    cfg = {}
    for p in (EXAMPLE, CFG):
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    cfg.update(json.load(f))
            except Exception:
                pass
    cfg["allow_gem_spend"] = False
    return cfg


def _venv_python():
    exe = os.path.join(HERE, "venv", "Scripts", "python.exe")
    return exe if os.path.exists(exe) else sys.executable


def _venv_pythonw():
    exe = os.path.join(HERE, "venv", "Scripts", "pythonw.exe")
    return exe if os.path.exists(exe) else _venv_python()


def _process_lines():
    """(pid, command_line, executable_path) for processes whose command line we can read."""
    cmd = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.CommandLine } | "
        "ForEach-Object { $_.ProcessId.ToString() + [char]9 + $_.ExecutablePath + [char]9 + $_.CommandLine }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", cmd],
            text=True, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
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


def _is_our_bot(cmdline, exe=""):
    cl = (cmdline or "").replace("/", "\\").lower()
    ex = (exe or "").replace("/", "\\").lower()
    here = HERE.replace("/", "\\").lower()
    venv = os.path.join(HERE, "venv", "Scripts").replace("/", "\\").lower()
    if "farm.py" in cl or "gui.py" in cl:
        return False
    if not any(m in cl for m in _MARKERS):
        return False
    if here in cl or venv in cl or "goldiebot" in cl:
        return True
    if here in ex or venv in ex:
        return True
    # Relative launch from this folder: "venv\Scripts\python.exe  runner.py --until-empty"
    if cl.lstrip().startswith("venv\\scripts\\python") or "--until-empty" in cl:
        return True
    return False


def farming_pids():
    return [pid for pid, cl, ex in _process_lines() if _is_our_bot(cl, ex)]


def is_running():
    return bool(farming_pids())


def tail_lines(path, n=30, nbytes=8192):
    """Last n lines of a text file, reading only the end (bot.log grows without limit)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - nbytes))
            data = f.read()
    except OSError:
        return []
    return data.decode("utf-8", errors="replace").splitlines()[-n:]


def is_paused(running=None):
    """True when the latest log says the bot is waiting because the mouse moved.
    Pass running=... when you already know it (is_running() starts PowerShell, which is slow)."""
    if running is None:
        running = is_running()
    if not running or not os.path.exists(LOG):
        return False
    lines = tail_lines(LOG, 30)
    paused_at = None
    resumed_at = None
    for i, line in enumerate(lines):
        if "You moved the mouse - pausing" in line:
            paused_at = i
        if "Mouse left alone - continuing" in line or "Stopped:" in line:
            resumed_at = i
    return paused_at is not None and (resumed_at is None or resumed_at < paused_at)


def live_stats(running=None, paused=None):
    """Dict with attacks, stamina_now, state, last, running, paused."""
    if running is None:
        running = is_running()
    if paused is None:
        paused = is_paused(running=running)
    d = {
        "attacks": 0,
        "stamina_now": None,
        "state": "",
        "last": "",
        "running": running,
        "paused": paused,
    }
    try:
        with open(STATS, encoding="utf-8") as f:
            s = json.load(f)
        d["attacks"] = int(s.get("attacks") or 0)
        d["stamina_now"] = s.get("stamina_now")
        d["state"] = s.get("state") or ""
        d["last"] = s.get("last") or ""
    except Exception:
        pass
    return d


def stop_farm(timeout=25):
    """Hard-stop: write STOP, block input, and kill the bot/runner process tree. Returns True if it stopped."""
    return stopctl.hard_stop("Stop button", timeout=timeout)


def start_farm(log=None, dismiss=True):
    """Place the game, dismiss popups, and start runner.py --until-empty.

    Returns None on success, or an error string.
    """
    if is_running():
        return "already running"
    if stopctl.recently_stopped(8):
        return "Just stopped. Click Farm until empty again if you really want to start."
    if not os.path.exists(CFG) and os.path.exists(EXAMPLE):
        import shutil
        shutil.copyfile(EXAMPLE, CFG)
    cfg = load_cfg()
    import place
    hwnd, info = place.prepare_game(cfg, log=log, dismiss=dismiss)
    if hwnd is None:
        return info
    stopctl.clear_stop()
    py = _venv_pythonw()
    runner = os.path.join(HERE, "runner.py")
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    subprocess.Popen([py, runner, "--until-empty"], cwd=HERE, creationflags=flags)
    for _ in range(15):
        time.sleep(0.2)
        if is_running():
            return None
    return "Started the runner, but the bot process did not appear. Check bot.log."


def toggle(log=None):
    """Stop if running, otherwise start. Returns ('started'|'stopped'|'error', detail)."""
    if is_running():
        ok = stop_farm()
        return (
            ("stopped", "Stopped.")
            if ok
            else ("error", "Told it to stop, but it is still running. Try again, or move the mouse to the top-left corner.")
        )
    err = start_farm(log=log)
    if err:
        return "error", err
    return "started", "Farming until free stamina is used up."


def gui_open():
    title = "Goldie Bot - control"
    sys.path.insert(0, HERE)
    import winio
    hwnd, found = winio.find_window(title)
    if hwnd:
        winio.focus(hwnd)
        return True
    return False


def ensure_gui():
    if gui_open():
        return
    pyw = _venv_pythonw()
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    subprocess.Popen([pyw, os.path.join(HERE, "gui.py")], cwd=HERE, creationflags=flags)


def _desktop_dir():
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(os.environ.get("USERPROFILE", home), "Desktop"),
        os.path.join(home, "Desktop"),
        os.path.join(os.environ.get("USERPROFILE", home), "OneDrive", "Desktop"),
    ]
    for p in candidates:
        if os.path.isdir(p):
            return p
    return candidates[0]


def install_shortcut(dest=None):
    """Create a Farm Goldie desktop shortcut with the farm icon. Returns the .lnk path."""
    desktop = dest or os.path.join(_desktop_dir(), "Farm Goldie.lnk")
    pyw = _venv_pythonw()
    ico = ICON if os.path.exists(ICON) else pyw

    def _ps_lit(s):
        # PowerShell single-quoted strings treat backslashes literally, so a Python
        # %r path (C:\\GoldieBot) would be stored as C:\\GoldieBot. Quote ourselves.
        return "'" + str(s).replace("'", "''") + "'"

    ps = (
        "$s = New-Object -ComObject WScript.Shell\n"
        "$l = $s.CreateShortcut(%s)\n"
        "$l.TargetPath = %s\n"
        "$l.Arguments = 'farm.py --toggle --gui'\n"
        "$l.WorkingDirectory = %s\n"
        "$l.IconLocation = %s\n"
        "$l.Description = 'Start or stop Goldie farming. Places the Last War window, uses free stamina only, never spends gems.'\n"
        "$l.Save()\n"
    ) % (_ps_lit(desktop), _ps_lit(pyw), _ps_lit(HERE), _ps_lit(ico))
    subprocess.check_call(
        ["powershell", "-NoProfile", "-Command", ps],
        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    return desktop


def main(argv=None):
    p = argparse.ArgumentParser(description="One-button Goldie farm control")
    p.add_argument("--toggle", action="store_true", help="Start farming, or stop if already running (default)")
    p.add_argument("--start", action="store_true", help="Start only")
    p.add_argument("--stop", action="store_true", help="Stop only")
    p.add_argument("--status", action="store_true", help="Print running/paused and live stats")
    p.add_argument("--gui", action="store_true", help="Open the control panel so you can see status")
    p.add_argument("--install-shortcut", action="store_true", help="Create the Farm Goldie desktop shortcut")
    p.add_argument("--version", action="store_true")
    args = p.parse_args(argv)

    def log(msg):
        line = time.strftime("%H:%M:%S ") + "[farm] " + msg
        print(line, flush=True)
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    if args.version:
        print(__version__)
        return 0
    if args.install_shortcut:
        path = install_shortcut()
        print("Shortcut created: " + path)
        return 0
    if args.status:
        s = live_stats()
        state = "paused" if s["paused"] else ("running" if s["running"] else "stopped")
        stam = s["stamina_now"] if s["stamina_now"] is not None else "?"
        print(("%s  attacks %s  stamina %s  %s  %s" % (state, s["attacks"], stam, s["state"], s["last"])).strip())
        return 0

    if args.stop:
        if not is_running():
            print("Not running.")
            code, detail = "stopped", "Not running."
        else:
            ok = stop_farm()
            code, detail = ("stopped", "Stopped.") if ok else ("error", "Still running.")
            print(detail)
    elif args.start:
        err = start_farm(log=log)
        if err:
            print(err)
            code, detail = "error", err
        else:
            print("Farming until free stamina is used up.")
            code, detail = "started", "started"
    else:
        code, detail = toggle(log=log)
        print(detail)

    if args.gui:
        ensure_gui()
    return 0 if code != "error" else 1


if __name__ == "__main__":
    sys.exit(main())
