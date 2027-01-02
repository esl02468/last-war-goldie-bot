"""Last War goldie bot - control panel. Edits config.json (every other key is kept), starts/stops the bot, shows the log.
Run: python gui.py   (tkinter only, no extra packages)"""
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk

import farm
import stopctl
from tkinter import font as tkfont
from tkinter import messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, "config.json")
STOP = os.path.join(HERE, "STOP")
LOG = os.path.join(HERE, "bot.log")
NOFLAGS = 0x08000000 if os.name == "nt" else 0


def _bot_python():
    """pythonw so Start / Farm does not open a black console. F12 still works."""
    for cand in (
        os.path.join(HERE, "venv", "Scripts", "pythonw.exe"),
        sys.executable[:-10] + "pythonw.exe" if sys.executable.lower().endswith("python.exe") else "",
        sys.executable,
    ):
        if cand and os.path.exists(cand):
            return cand
    return sys.executable


def _pid_alive(pid):
    """Cheap liveness check (no PowerShell): True while the process still runs."""
    if os.name != "nt":
        return True
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return True


# Dark palette
BG = "#13151a"
PANEL = "#1b1e26"
CARD = "#232733"
EDGE = "#2e3342"
FG = "#e6e8ee"
MUTED = "#8b91a3"
ACCENT = "#5b8cff"
GOOD = "#35c28a"
WARN = "#e2a33a"
STOPC = "#e2574c"
ACCENT2 = "#7a5bff"

# key, label, kind, default, extra, help.  kinds: int / float / bool / choice / time
FIELDS = {
    "Run": [
        ("max_attacks", "Stop after this many attacks", "int", 100000, (1, 100000), "Hard cap for one run."),
        ("stop_at", "Stop at clock time (HH:MM, blank = never)", "time", "", None, "Next occurrence of that time. Use it so the bot never runs into something you do at a set hour."),
        ("break_every", "Take a break every N attacks (0 = never)", "int", 0, (0, 1000), "Short pauses make a long session look less like a loop."),
        ("break_minutes", "Break length (minutes)", "int", 0, (0, 120), "Randomised +-20 %."),
    ],
    "Finding": [
        ("find_rank", "Which Goldie to hit first", "choice", "cluster", ("cluster", "nearest"), "cluster = the biggest group of Goldies first. nearest = the one closest to the middle of the screen."),
        ("find_fallback_search", "If none are seen, use the in-game Search", "bool", True, None, "Keeps the bot going when the map view finds nothing."),
        ("find_use_vlm", "Ask the local vision model when pictures find nothing", "bool", False, None, "Needs Ollama with qwen2.5vl:7b and about 9 GB free RAM. Slow, but can spot Goldies the pictures miss."),
        ("find_threshold", "How strict the Goldie picture match is", "float", 0.72, (0.4, 0.99), "Lower finds more Goldies but may mark things that aren't. Use the 'Look now' button to check."),
        ("find_min_gold", "How much gold colour must be around a match", "float", 0.03, (0.0, 0.5), "Real Goldies have gold coins and crowns. 0 turns this check off."),
    ],
    "Stamina": [
        ("stamina_refill", "Refill stamina with FREE items from your bag", "bool", True, None, "Free claims and the 10/50 stamina items you already own. When none are left the bot waits for stamina to grow back."),
        ("allow_gem_spend", "Spend gems / diamonds / money (locked OFF)", "locked", False, None, "Can't be turned on. The bot never presses Buy or anything that costs gems."),
        ("stop_when_out_of_stamina", "Stop when stamina AND free items are used up (instead of waiting)", "bool", False, None, "On: the bot stops cleanly once nothing free is left. Off: it waits and keeps going as stamina grows back."),
        ("stamina_poll_minutes", "When out of stamina, look again every (minutes)", "int", 5, (1, 60), ""),
        ("stamina_floor", "Stamina to LEAVE in the bar (0 = use it all)", "int", 0, (0, 120), "The bot stops before an attack (10 each) would take stamina below this. Keep some for events or your own play."),
        ("refill_below", "Refill with items when stamina is below", "int", 20, (0, 120), "Ignored while the floor is above it - the floor wins and the bot stops instead."),
        ("fill_to", "Refill up to", "int", 110, (10, 120), "Target level when using items."),
        ("reserve_50", "Keep this many 50-stamina items", "int", 0, (0, 999), "The bot never spends the last N. 0 uses the 50-stamina items you own."),
        ("max_refills", "Max item refills per run", "int", 300, (0, 9999), "Safety cap. The bot never buys with diamonds."),
    ],
    "Event chests": [
        ("collect_event_chests", "Collect Arms Race and VS chests", "bool", False, None, "Off by default. When on, claims ready Arms Race and VS chests only while march queues are busy, so Goldie farming stays first. Never buys, never spends gems."),
        ("collect_arms_race_chests", "Include Arms Race chests", "bool", True, None, "Used only when chest collection is on."),
        ("collect_vs_chests", "Include VS chests", "bool", True, None, "Used only when chest collection is on."),
        ("chest_collect_when_queues_busy", "Collect only while marches are busy", "bool", True, None, "Keeps chest collection from interrupting attacks."),
        ("chest_schedule_enabled", "Use server time and Arms Race schedule", "bool", True, None, "Used only when chest collection is on. Server time is UTC-2. Off uses the older fixed interval."),
        ("chest_before_slot_end_minutes", "Minutes before each Arms Race slot ends", "int", 15, (1, 240), "Start checking more often this many minutes before a 4-hour slot ends."),
        ("chest_before_reset_minutes", "Minutes before daily reset", "int", 30, (1, 240), "Start checking more often this many minutes before daily server reset."),
        ("alliance_help", "Help alliance members", "bool", False, None, "Taps Help or Help All when that button is visible. Off by default."),
        ("alliance_tech_donate", "Donate to alliance tech", "bool", False, None, "Donates only on the Alliance Tech screen, and never with gems or diamonds. Off by default."),
        ("claim_daily_rewards", "Claim daily rewards", "bool", False, None, "Claims daily rewards only when that screen is open. Off by default."),
        ("claim_idle_rewards", "Claim idle rewards", "bool", False, None, "Claims idle rewards only when that label is visible. Off by default."),
        ("claim_mail_rewards", "Claim mail rewards", "bool", False, None, "Claims mail rewards only when Mail is visible. Off by default."),
        ("claim_alliance_gifts", "Claim alliance gifts", "bool", False, None, "Claims alliance gifts only when that label is visible. Off by default."),
        ("chores_when_queues_busy", "Do chores only while marches are busy", "bool", True, None, "Keeps chores from interrupting Goldie attacks."),
        ("adapt_to_window_size", "Work at the current window size", "bool", True, None, "On: keep the game window size, including large and fullscreen, and scale matching to it. Off: force the old 1326 x 831 window."),
    ],
    "Human-like": [
        ("mouse_mode", "Mouse movement", "choice", "human", ("human", "jump"), "human = curved, eased, wobbly path. jump = pointer placed on the target at once (fastest, most robotic)."),
        ("mouse_speed", "Mouse speed (1 = normal)", "float", 1.0, (0.3, 3.0), "Higher = quicker hand."),
        ("click_jitter", "Click scatter (pixels)", "int", 3, (0, 12), "Each click lands up to this far from the exact centre."),
        ("pause_variance", "Random pause stretch (0-1)", "float", 0.0, (0.0, 2.0), "Every wait is lengthened by a random share up to this (0.5 = up to +50 %)."),
    ],
    "Recovery": [
        ("max_heals", "Reconnect / self-heal attempts in a row", "int", 3, (0, 20), "When the game is stuck on a popup, lost its connection or left the map, the healer tries to get back. After this many failures in a row the bot stops."),
        ("no_progress_heal", "Heal if no attack for (seconds)", "int", 1200, (60, 7200), "Watchdog for a silent stall."),
        ("max_fails", "Max missed clicks before heal", "int", 8, (1, 50), ""),
        ("max_squad_wait", "Max wait for a free squad (seconds)", "int", 600, (10, 7200), ""),
        ("heal_vlm", "Let the local vision model help the healer", "bool", True, None, "Uses Ollama; needs free RAM."),
        ("heal_vlm_min_ram_gb", "...only when this much RAM is free (GB)", "int", 9, (1, 64), ""),
    ],
    "Matching": [
        ("threshold", "Button match threshold", "float", 0.8, (0.5, 0.99), "Lower = finds more, risks wrong clicks."),
        ("zombie_threshold", "Zombie match threshold", "float", 0.85, (0.5, 0.99), ""),
        ("idle_threshold", "Idle-squad match threshold", "float", 0.7, (0.5, 0.99), ""),
        ("window_title", "Game window title contains", "str", "Last War", None, "Change if the game window is named differently."),
    ],
}

MODES = {"Auto: look on screen, then Search (best)": "auto", "Look on screen only (+Search if none)": "find",
         "Nearest Goldie first": "nearest", "In-game Search only": "search", "Old zoom-out scan": "ring"}

PRESETS = {
    "Careful": {"mouse_mode": "human", "mouse_speed": 0.8, "click_jitter": 5, "pause_variance": 0.6, "break_every": 25, "break_minutes": 3, "stamina_floor": 30},
    "Normal": {"mouse_mode": "human", "mouse_speed": 1.0, "click_jitter": 3, "pause_variance": 0.2, "break_every": 0, "break_minutes": 0, "stamina_floor": 0},
    "Fast": {"mouse_mode": "jump", "mouse_speed": 1.0, "click_jitter": 1, "pause_variance": 0.0, "break_every": 0, "break_minutes": 0, "stamina_floor": 0},
}


def load():
    """config.example.json is the base, config.json (your settings) goes on top."""
    cfg = {}
    for p in (os.path.join(HERE, "config.example.json"), CFG):
        try:
            with open(p, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


class Pill(tk.Label):
    """A flat, rounded-ish clickable button drawn with a Label (so we fully control colours)."""
    def __init__(self, master, text, command, fg=FG, bg=CARD, hover=EDGE, pad=(16, 8), bold=False):
        self._bg, self._hover = bg, hover
        f = tkfont.Font(family="Segoe UI", size=10, weight="bold" if bold else "normal")
        super().__init__(master, text=text, fg=fg, bg=bg, font=f,
                         padx=pad[0], pady=pad[1], cursor="hand2")
        self.command = command
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self.config(bg=self._hover))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg))

    def _click(self, _):
        if self.command:
            self.command()

    def recolor(self, bg, hover):
        self._bg, self._hover = bg, hover
        self.config(bg=bg)

    def set_text(self, text):
        self.config(text=text)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Goldie Bot - control")
        self.geometry("820x720")
        self.minsize(720, 620)
        self.configure(bg=BG)
        self.proc = None
        self.vars = {}
        self.cfg = load()
        try:  # sit beside the game window, not on top of it (the bot keeps raising the game, which hid the panel)
            cp = self.cfg.get("client_pos") or [80, 80]
            cs = self.cfg.get("client_size") or [1326, 831]
            px, py_ = int(cp[0] + cs[0] + 40), int(cp[1])
            if px + 820 <= self.winfo_screenwidth() and py_ + 720 <= self.winfo_screenheight():
                self.geometry(f"820x720+{px}+{py_}")
        except Exception:
            pass

        self._init_style()
        self._build_header()
        self._build_farmbar()
        self._build_tabs()
        self._build_runbar()
        self._build_stats()
        self._build_log()
        try:
            stopctl.install_hotkey()
        except Exception:
            pass
        # Nothing slow may run on the Tk thread (the panel froze when it launched PowerShell every tick).
        # A background thread keeps `snap` fresh; the UI only reads it. Button actions run in threads and
        # hand results back through a queue that the UI thread drains every 100 ms.
        self._q = queue.Queue()
        self._busy = False
        self._hold = (None, 0.0)  # (running?, until): show the clicked state at once, before the poller catches up
        self._closing = False
        self._last_log = None
        self.snap = {"running": False, "paused": False, "stats": {}, "log": "",
                     "live": {"attacks": 0, "stamina_now": None, "state": "", "last": "", "running": False, "paused": False}}
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        threading.Thread(target=self._poll_loop, name="goldie-poll", daemon=True).start()
        self.after(100, self._pump)
        self.after(300, self.tick)

    def _on_close(self):
        self._closing = True
        self.destroy()

    # ---- background work (never blocks the Tk thread) -------------------
    def _poll_loop(self):
        known, full_at = [], 0.0
        while not self._closing:
            try:
                now = time.time()
                if known and now - full_at < 20 and all(_pid_alive(p) for p in known):
                    pids = known  # still the same bot processes: no need to list every process again
                else:
                    pids = farm.farming_pids()
                    full_at = now
                known = list(pids)
                running = bool(pids)
                paused = farm.is_paused(running=True) if running else False
                live = farm.live_stats(running=running, paused=paused)
                try:
                    with open(os.path.join(HERE, "stats.json"), encoding="utf-8") as f:
                        stats = json.load(f)
                except Exception:
                    stats = {}
                lines = farm.tail_lines(LOG, 10)
                self.snap = {"running": running, "paused": paused, "live": live, "stats": stats,
                             "log": "\n".join(lines) + ("\n" if lines else "")}
            except Exception:
                pass
            time.sleep(2.0)

    def _note(self, msg):
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + msg + "\n")
        except OSError:
            pass

    def _bg(self, work, done=None):
        """Run work() in a thread; call done(result) on the UI thread afterwards."""
        def run():
            try:
                res = work()
            except Exception as e:  # noqa: BLE001
                res = e
            if done:
                self._q.put(lambda: done(res))
        threading.Thread(target=run, daemon=True).start()

    def _pump(self):
        try:
            while True:
                self._q.get_nowait()()
        except queue.Empty:
            pass
        except Exception:
            pass
        self.after(100, self._pump)

    def _is_running(self):
        hold, until = self._hold
        if hold is not None and time.time() < until:
            return hold
        return bool(self.snap["running"]) or bool(self.proc and self.proc.poll() is None)

    # ---- styling -------------------------------------------------------
    def _init_style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        base = ("Segoe UI", 10)
        s.configure(".", background=PANEL, foreground=FG, fieldbackground=CARD,
                    bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE, font=base)
        s.configure("TFrame", background=PANEL)
        s.configure("Card.TFrame", background=PANEL)
        s.configure("TLabel", background=PANEL, foreground=FG)
        s.configure("Hint.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        # Notebook
        s.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(8, 6, 8, 0))
        s.configure("TNotebook.Tab", background=BG, foreground=MUTED,
                    padding=(16, 8), borderwidth=0, font=("Segoe UI", 10))
        s.map("TNotebook.Tab",
              background=[("selected", PANEL)],
              foreground=[("selected", FG)])
        # Inputs
        s.configure("TCombobox", fieldbackground=CARD, background=CARD, foreground=FG,
                    arrowcolor=FG, bordercolor=EDGE, selectbackground=CARD, selectforeground=FG)
        s.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", FG)])
        s.configure("TSpinbox", fieldbackground=CARD, background=CARD, foreground=FG,
                    arrowcolor=FG, bordercolor=EDGE, insertcolor=FG)
        s.configure("TEntry", fieldbackground=CARD, foreground=FG, bordercolor=EDGE, insertcolor=FG)
        s.configure("TCheckbutton", background=PANEL, foreground=FG)
        s.map("TCheckbutton", background=[("active", PANEL)])

    # ---- header --------------------------------------------------------
    def _build_header(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=18, pady=(16, 6))
        tk.Label(head, text="\u2694  Last War  \u00b7  Gold Zombie Bot", bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 15, "bold")).pack(side="left")
        tk.Label(head, text="v" + farm.__version__ + "  \u00b7  local  \u00b7  free", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 0), pady=(6, 0))

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=18, pady=(0, 8))
        tk.Label(bar, text="PRESETS", bg=BG, fg=MUTED,
                 font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 10))
        for name in PRESETS:
            Pill(bar, name, command=lambda n=name: self.preset(n)).pack(side="left", padx=3)
        tk.Label(bar, text="MODE", bg=BG, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(22, 8))
        cur = self.cfg.get("mode", "find")
        self.mode_var = tk.StringVar(value=next((k for k, v in MODES.items() if v == cur), list(MODES)[0]))
        ttk.Combobox(bar, textvariable=self.mode_var, values=list(MODES), state="readonly", width=36).pack(side="left")
        self.savebtn = Pill(bar, "Save settings", command=self.save,
                            fg="#ffffff", bg=ACCENT2, hover="#8e73ff", bold=True)
        self.savebtn.pack(side="right")

    # ---- one-button farm -----------------------------------------------
    def _build_farmbar(self):
        """The obvious control: one big Farm until empty / Stop farming toggle plus a live status line."""
        wrap = tk.Frame(self, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
        wrap.pack(fill="x", padx=18, pady=(4, 12))
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="x", padx=12, pady=10)
        self.farm_btn = Pill(
            inner, "Farm until empty", command=self.toggle_farm,
            fg="#2a1a00", bg="#e0b13a", hover="#f0c75a", pad=(28, 14), bold=True,
        )
        self.farm_btn.pack(side="left")
        info = tk.Frame(inner, bg=CARD)
        info.pack(side="left", fill="x", expand=True, padx=(14, 4))
        row = tk.Frame(info, bg=CARD)
        row.pack(anchor="w")
        self.dot = tk.Label(row, text="\u25cf", bg=CARD, fg=STOPC, font=("Segoe UI", 12))
        self.dot.pack(side="left")
        self.status = tk.Label(
            row, text="Stopped  \u2014  one click places the game window and starts farming",
            bg=CARD, fg=MUTED, font=("Segoe UI", 10),
        )
        self.status.pack(side="left", padx=(4, 0))
        self.liveline = tk.Label(
            info, text="Attacks 0   |   stamina \u2014   |   never spends gems",
            bg=CARD, fg=FG, font=("Segoe UI", 10), anchor="w", justify="left",
        )
        self.liveline.pack(anchor="w", pady=(4, 0))
        tk.Label(
            info, text="Press F12 to stop instantly. The bot will not take the mouse back after a stop.",
            bg=CARD, fg=MUTED, font=("Segoe UI", 8), anchor="w",
        ).pack(anchor="w")

    # ---- tabs ----------------------------------------------------------
    def _build_tabs(self):
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=18, pady=(0, 6))
        for tab, fields in FIELDS.items():
            outer = tk.Frame(nb, bg=PANEL)
            nb.add(outer, text=tab)
            fr = tk.Frame(outer, bg=PANEL)
            fr.pack(fill="both", expand=True, padx=16, pady=14)
            fr.columnconfigure(0, weight=1)
            for r, (key, label, kind, default, extra, hint) in enumerate(fields):
                card = tk.Frame(fr, bg=CARD, highlightbackground=EDGE, highlightthickness=1)
                card.grid(row=r, column=0, sticky="ew", pady=5)
                card.columnconfigure(0, weight=1)
                tk.Label(card, text=label, bg=CARD, fg=FG, anchor="w",
                         font=("Segoe UI", 10)).grid(row=0, column=0, sticky="w", padx=12, pady=(9, 0))
                v = self.make_var(key, kind, default)
                self.vars[key] = (v, kind)
                if kind == "locked":
                    w = ttk.Checkbutton(card, variable=v, state="disabled")
                elif kind == "bool":
                    w = ttk.Checkbutton(card, variable=v)
                    w.configure(style="TCheckbutton")
                elif kind == "choice":
                    w = ttk.Combobox(card, textvariable=v, values=extra, state="readonly", width=12)
                elif kind in ("int", "float"):
                    w = ttk.Spinbox(card, textvariable=v, from_=extra[0], to=extra[1],
                                    increment=(1 if kind == "int" else 0.1), width=10)
                else:
                    w = ttk.Entry(card, textvariable=v, width=16)
                w.grid(row=0, column=1, rowspan=2, sticky="e", padx=12, pady=9)
                if hint:
                    tk.Label(card, text=hint, bg=CARD, fg=MUTED, anchor="w", justify="left",
                             wraplength=560, font=("Segoe UI", 9)).grid(
                        row=1, column=0, sticky="w", padx=12, pady=(0, 9))
                else:
                    tk.Frame(card, bg=CARD, height=6).grid(row=1, column=0)

    # ---- run bar -------------------------------------------------------
    def _build_runbar(self):
        run = tk.Frame(self, bg=BG)
        run.pack(fill="x", padx=18, pady=(2, 8))
        tk.Label(run, text="OTHER", bg=BG, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 8))
        Pill(run, "Start (keep waiting for stamina)", command=lambda: self.start(False)).pack(side="left", padx=3)
        Pill(run, "Test (no clicks)", command=lambda: self.start(True)).pack(side="left", padx=3)
        Pill(run, "Stop", command=self.stop,
             fg="#ffffff", bg=STOPC, hover="#ec6a60").pack(side="left", padx=3)

        tools = tk.Frame(self, bg=BG)
        tools.pack(fill="x", padx=18, pady=(0, 8))
        Pill(tools, "1  Capture buttons (guided)", command=self.capture, fg="#ffffff", bg=ACCENT, hover="#7aa2ff", bold=True).pack(side="left", padx=3)
        Pill(tools, "2  Look now (no clicks)", command=self.look_now).pack(side="left", padx=3)
        Pill(tools, "Test on a screenshot...", command=self.test_screenshot).pack(side="left", padx=3)

    # ---- log -----------------------------------------------------------
    def _build_stats(self):
        self.statsl = tk.Label(self, text="", bg=BG, fg=FG, anchor="w", justify="left", font=("Segoe UI", 10))
        self.statsl.pack(fill="x", padx=20, pady=(0, 6))

    def _build_log(self):
        wrap = tk.Frame(self, bg=EDGE)
        wrap.pack(fill="x", padx=18, pady=(0, 16))
        self.logbox = tk.Text(wrap, height=10, bd=0, bg="#0e1016", fg="#b7f5d8",
                              insertbackground=FG, font=("Cascadia Mono", 9),
                              state="disabled", padx=10, pady=8, wrap="none")
        self.logbox.pack(fill="x", padx=1, pady=1)

    # ---- data ----------------------------------------------------------
    def make_var(self, key, kind, default):
        val = self.cfg.get(key, default)
        if val is None:
            val = ""
        if kind == "locked":
            return tk.BooleanVar(value=False)
        if kind == "bool":
            return tk.BooleanVar(value=bool(val))
        if kind == "int":
            return tk.StringVar(value=str(int(val)))
        if kind == "float":
            return tk.StringVar(value=str(float(val)))
        return tk.StringVar(value=str(val))

    def preset(self, name):
        for k, val in PRESETS[name].items():
            if k in self.vars:
                v, kind = self.vars[k]
                v.set(str(val))
        self.set_status(f"Preset '{name}' loaded - press Save", WARN)

    def collect(self):
        out = {}
        for key, (v, kind) in self.vars.items():
            raw = v.get()
            if kind == "locked":
                out[key] = False
            elif kind == "bool":
                out[key] = bool(raw)
            elif kind == "int":
                out[key] = int(float(raw))
            elif kind == "float":
                out[key] = float(raw)
            elif kind == "time":
                raw = raw.strip()
                if raw:
                    hh, mm = raw.split(":")
                    assert 0 <= int(hh) < 24 and 0 <= int(mm) < 60
                out[key] = raw or None
            else:
                out[key] = raw
        out["mode"] = MODES.get(self.mode_var.get(), "auto")
        return out

    def save(self):
        try:
            new = self.collect()
        except Exception as e:
            messagebox.showerror("Check the values", f"A value is not valid: {e}\n(times are HH:MM, numbers are plain numbers)")
            return False
        cfg = load()
        cfg.update(new)
        tmp = CFG + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, CFG)
        self.set_status("Saved", GOOD)
        return True

    def toggle_farm(self):
        """One-button Farm until empty / Stop farming. Places the game window first (in a thread)."""
        if self._busy:
            return
        if self._is_running():
            return self.stop()
        if not self.save():
            return
        self._busy = True
        self._hold = (True, time.time() + 12)
        self.set_status("Starting...", WARN)
        self._sync_farm()

        def work():
            return farm.start_farm(log=lambda m: self._q.put(lambda m=m: self.set_status(m, WARN)))

        def done(err):
            self._busy = False
            if isinstance(err, Exception):
                err = f"{type(err).__name__}: {err}"
            if err:
                self._hold = (None, 0.0)
                self.set_status(err, STOPC)
                messagebox.showerror("Can't start farming", err)
            else:
                self.set_status("Farming until free stamina is used up", GOOD)
            self._sync_farm()

        self._bg(work, done)

    def _sync_farm(self):
        running = self._is_running()
        paused = bool(self.snap["paused"]) and running and self._hold[0] is None
        if paused:
            self.farm_btn.set_text("Stop farming")
            self.farm_btn.recolor(STOPC, "#ec6a60")
            self.farm_btn.config(fg="#ffffff")
            self.set_status("Paused  \u2014  you moved the mouse; it continues after 20 seconds still", WARN)
        elif running:
            self.farm_btn.set_text("Stop farming")
            self.farm_btn.recolor(STOPC, "#ec6a60")
            self.farm_btn.config(fg="#ffffff")
            if self.status.cget("text").startswith(("Stopped", "Paused", "Stop sent")):
                self.set_status("Farming", GOOD)
        else:
            if self.status.cget("text").startswith(("Farming", "Running", "Paused")):
                self.set_status("Stopped (F12 or Stop also work anytime)", MUTED)
            self.farm_btn.set_text("Farm until empty")
            self.farm_btn.recolor("#e0b13a", "#f0c75a")
            self.farm_btn.config(fg="#2a1a00")

    def start(self, dry):
        if self._is_running():
            return messagebox.showinfo("Running", "The bot is already running. Click Stop first.")
        if not self.save():
            return
        if stopctl.recently_stopped(8):
            return messagebox.showinfo("Just stopped", "It just stopped. Click Start again if you really want to run it.")
        stopctl.clear_stop()
        args = [_bot_python(), os.path.join(HERE, "bot.py"), "--dry"] if dry else [_bot_python(), os.path.join(HERE, "runner.py")]
        self.proc = subprocess.Popen(args, cwd=HERE, creationflags=NOFLAGS)  # returns at once
        self._hold = (True, time.time() + 12)
        self.set_status("Running (test)" if dry else "Running", WARN if dry else GOOD)
        self._sync_farm()

    def _run_tool(self, args, new_console=False):
        flags = 0x10 if (new_console and os.name == "nt") else NOFLAGS  # CREATE_NEW_CONSOLE
        return subprocess.Popen([sys.executable] + args, cwd=HERE, creationflags=flags)

    def capture(self):
        """Guided, plain-words capture of the game's buttons (setup_wizard.py opens in its own window)."""
        if not self.save():
            return
        self._run_tool([os.path.join(HERE, "setup_wizard.py")], new_console=True)
        self.set_status("Capture helper opened - follow the steps in its window", WARN)

    def look_now(self):
        """Take one picture of the game window and mark the Goldies on it. Nothing is clicked."""
        if not self.save():
            return
        out = os.path.join(HERE, "shots", "look_now")
        p = self._run_tool([os.path.join(HERE, "finder.py"), "--live", "--out", out])
        self.set_status("Looking at the game window...", WARN)
        self.after(1500, lambda: self._after_look(p, out))

    def _after_look(self, p, out):
        if p.poll() is None:
            return self.after(1000, lambda: self._after_look(p, out))
        img = os.path.join(out, "live_found.png")
        if p.returncode == 0 and os.path.exists(img):
            self.set_status("Marked picture opened (green = the one it would hit)", GOOD)
            os.startfile(img) if os.name == "nt" else None
        else:
            self.set_status("Couldn't see the game window - open Last War first", STOPC)

    def test_screenshot(self):
        from tkinter import filedialog
        paths = filedialog.askopenfilenames(title="Pick screenshot(s) of the map", filetypes=[("Images", "*.png *.jpg *.jpeg")])
        if not paths:
            return
        out = os.path.join(HERE, "shots", "look_now")
        p = self._run_tool([os.path.join(HERE, "finder.py"), "--out", out] + list(paths))
        self.set_status("Checking screenshot(s)...", WARN)
        names = [os.path.splitext(os.path.basename(x))[0] + "_found.png" for x in paths]

        def done():
            if p.poll() is None:
                return self.after(800, done)
            for n in names:
                f = os.path.join(out, n)
                if os.path.exists(f) and os.name == "nt":
                    os.startfile(f)
            self.set_status("Marked pictures opened", GOOD)
        self.after(800, done)

    def stop(self):
        """Stop at once: the STOP file is written right here (the bot sees it before its next click), then the
        process tree is killed in a thread so the panel never waits on taskkill."""
        stopctl.request_stop("Stop button")
        self._note("[gui] Stop clicked")
        t_click = time.time()
        self.proc = None
        self._hold = (False, time.time() + 10)
        self.set_status("Stopping...", WARN)
        self._sync_farm()

        def work():
            return stopctl.hard_stop("Stop button", timeout=20)

        def done(ok):
            self._hold = (False, time.time() + 3)
            self._note(f"[gui] Stop finished in {time.time() - t_click:.1f}s (everything stopped: {ok is True})")
            if ok is True:
                self.set_status("Stopped (F12 or Stop also work anytime)", MUTED)
            else:
                self.set_status("Stop sent, but something is still running - press F12 or Stop again", WARN)
            self._sync_farm()

        self._bg(work, done)

    def set_status(self, text, color):
        self.status.config(text=text, fg=color)
        self.dot.config(fg=color)

    def show_stats(self):
        s = dict(self.snap["live"])
        d = self.snap["stats"]
        hold, until = self._hold
        if hold is not None and time.time() < until:
            s["running"], s["paused"] = hold, False
        ms = d.get("march_seconds") or []
        avg = f"{sum(ms) / len(ms):.0f}s" if ms else "-"
        st = d.get("stamina_now") if d.get("stamina_now") is not None else s.get("stamina_now")
        stam = st if st is not None else "\u2014"
        attacks = d.get("attacks", s.get("attacks", 0))
        if s["paused"]:
            mode = "Paused"
        elif s["running"]:
            mode = "Farming"
        else:
            mode = "Stopped"
        self.liveline.config(
            text=f"{mode}   |   attacks {attacks}   |   stamina {stam}   |   never spends gems"
            + (f"   |   {d.get('state', '')}" if d.get("state") else "")
        )
        self.statsl.config(text=(f"Attacks {attacks}   |   {d.get('attacks_per_min', 0)} per min   |   "
                                 f"stamina used {d.get('stamina_used', 0)}   |   now {stam}   |   "
                                 f"free refills {d.get('refills', 0)}   |   avg march {avg}   |   {d.get('minutes', 0)} min\n"
                                 f"Now: {d.get('state', '')}   {d.get('last', '')}"))

    def tick(self):
        """Runs on the Tk thread: only reads the snapshot the poller thread keeps fresh - no process or file waits."""
        try:
            self.show_stats()
            self._sync_farm()
        except Exception:
            pass
        if self.proc and self.proc.poll() is not None:
            if not self.snap["running"]:
                self.set_status(f"Stopped (exit {self.proc.returncode})", MUTED)
            self.proc = None
        try:
            text = self.snap["log"]
            if text != self._last_log:
                self._last_log = text
                self.logbox.config(state="normal")
                self.logbox.delete("1.0", "end")
                self.logbox.insert("end", text)
                self.logbox.see("end")
                self.logbox.config(state="disabled")
        except Exception:
            pass
        self.after(1000, self.tick)


if __name__ == "__main__":
    App().mainloop()
