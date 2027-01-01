"""Keeps the Goldie bot going without you (the control panel's Start button uses this).

- Restarts bot.py after a crash or a stuck screen, with growing pauses (30 s, 1, 2, 5, 10 min).
  A run that sent attacks resets the pauses. Gives up after 12 runs in a row with no attack.
- If the game is closed, or the bot reports it froze, (re)starts it from its shortcut, at most 3 times per session.
- Ends on: F12 (instant hard stop), Stop button / STOP file, mouse in the top-left corner, Ctrl+C, max attacks reached, stop_at time.
  After a user stop the runner does not restart and does not delete the STOP file.
"""
import glob
import json
import os
import subprocess
import sys
import time

import stopctl

HERE = os.path.dirname(os.path.abspath(__file__))


def child_python():
    """Prefer pythonw so the bot has no console window. F12 still works."""
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        if os.path.exists(w):
            return w
    return exe

STOP = os.path.join(HERE, "STOP")
LOG = os.path.join(HERE, "bot.log")
STATS = os.path.join(HERE, "stats.json")
RESTART = os.path.join(HERE, "RESTART_GAME")
USER_ENDS = ("STOP file", "top-left corner", "Ctrl+C", "stop_at", "done", "another device", "out of stamina", "F12", "Stop button")


def note(msg):
    line = time.strftime("%H:%M:%S ") + "[runner] " + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def cfg():
    out = {}
    for n in ("config.example.json", "config.json"):
        p = os.path.join(HERE, n)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                out.update(json.load(f))
    return out


def game_up(title):
    sys.path.insert(0, HERE)
    import winio
    return bool(winio.find_window(title)[0])


def shortcut(c):
    if c.get("game_shortcut") and os.path.exists(c["game_shortcut"]):
        return c["game_shortcut"]
    pats = [os.path.expandvars(r"%USERPROFILE%\Desktop\Last War*.lnk"), os.path.expandvars(r"%PUBLIC%\Desktop\Last War*.lnk"),
            os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\**\Last War*.lnk"),
            os.path.expandvars(r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs\**\Last War*.lnk")]
    for p in pats:
        hits = glob.glob(p, recursive=True)
        if hits:
            return hits[0]
    return None


def sleep_unless_stop(sec):
    end = time.time() + sec
    while time.time() < end:
        if os.path.exists(STOP):
            return False
        time.sleep(1)
    return True


def main():
    stopctl.install_hotkey()
    if stopctl.should_stop():
        note("STOP file present - not starting. Press Farm / run_gold_zombies.cmd when you want it to run again.")
        note("Runner finished")
        return
    c = cfg()
    title = c.get("window_title", "Last War")
    relaunches, empty, delays = 0, 0, [30, 60, 120, 300, 600]
    while not stopctl.should_stop():
        if os.path.exists(RESTART):
            os.remove(RESTART)
            note("Game froze - closing it so it can be restarted")
            subprocess.run(["taskkill", "/IM", c.get("game_process", "LastWar.exe"), "/F"], capture_output=True)
            time.sleep(10)
        if not game_up(title):
            lnk = shortcut(c)
            if not lnk:
                note("Game is closed and I can't (re)start it - stopping. Set game_shortcut in config.json.")
                break
            if relaunches >= c.get("max_game_restarts", 3):
                note(f"Game restarted {relaunches} times without an attack - waiting 10 min, then trying again (not giving up)")
                if not sleep_unless_stop(600):
                    break
                relaunches = 0
            relaunches += 1
            note(f"Game is not running - starting it ({relaunches}/{c.get('max_game_restarts', 3)})")
            os.startfile(lnk)
            for _ in range(36):
                if game_up(title) or not sleep_unless_stop(5):
                    break
            if not game_up(title):
                note("Game window did not appear")
                continue
            if not sleep_unless_stop(60):  # let it finish loading
                break
        rc = subprocess.call([child_python(), os.path.join(HERE, "bot.py")] + sys.argv[1:], cwd=HERE)
        try:
            subprocess.call([child_python(), os.path.join(HERE, "learn.py")], cwd=HERE)
        except Exception as e:
            note(f"Learning review failed: {e}")
        try:
            st = json.load(open(STATS, encoding="utf-8"))
        except Exception:
            st = {}
        reason, sent = st.get("exit_reason", f"exit code {rc}"), st.get("attacks", 0)
        if stopctl.should_stop() or any(u in reason for u in USER_ENDS):
            note(f"Bot ended: {reason}")
            break
        empty = 0 if sent > 0 else empty + 1
        if sent > 0:
            relaunches = 0
        if empty >= 12:
            note("12 runs in a row without an attack - waiting 10 min, then trying again (stamina may be out; not giving up)")
            if not sleep_unless_stop(600):
                break
            empty = 6
        wait = delays[min(empty, len(delays) - 1)] if empty else 15
        note(f"Bot stopped ({reason}, {sent} attack(s)) - restarting in {wait}s")
        if not sleep_unless_stop(wait):
            break
    note("Runner finished")


if __name__ == "__main__":
    main()
