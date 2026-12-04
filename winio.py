"""Windows-only helpers: find the game window, grab it, click/drag with SendInput. No extra packages."""
import ctypes
import ctypes.wintypes as wt
import math
import random
import time

from PIL import ImageGrab
import numpy as np

user32 = ctypes.windll.user32
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # physical pixels everywhere
except Exception:
    user32.SetProcessDPIAware()

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000
KEYEVENTF_KEYUP = 0x0002


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


STOP_CHECK = [None]  # optional callback: raise to abort input immediately


def set_stop_check(fn):
    STOP_CHECK[0] = fn


class InputStopped(Exception):
    pass


# Nest count while the bot is moving/clicking, so a mid-path cursor is not treated as "you grabbed the mouse".
MOVING = [0]
LAST_MOVE_AT = [0.0]


def _before_input():
    fn = STOP_CHECK[0]
    if fn:
        fn()


def _send_mouse(flags, x=0, y=0):
    _before_input()
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    ax = int((x - vx) * 65535 / max(vw - 1, 1))
    ay = int((y - vy) * 65535 / max(vh - 1, 1))
    inp = INPUT(type=INPUT_MOUSE)
    inp.u.mi = MOUSEINPUT(ax, ay, 0, flags | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | MOUSEEVENTF_MOVE, 0, None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    LAST_SET[0] = (int(round(x)), int(round(y)))


def _ease(t):  # smooth start and stop
    return t * t * (3 - 2 * t)


def _path(x0, y0, x1, y1, dur):
    """Curved, eased, slightly wobbly path like a hand on a mouse."""
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist < 2:
        return
    bend = dist * random.uniform(0.08, 0.22) * random.choice((-1, 1))
    nx, ny = -(y1 - y0) / dist, (x1 - x0) / dist  # perpendicular
    cx = x0 + (x1 - x0) * random.uniform(0.3, 0.6) + nx * bend
    cy = y0 + (y1 - y0) * random.uniform(0.3, 0.6) + ny * bend
    steps = max(12, int(dur * 120))
    for i in range(1, steps + 1):
        t = _ease(i / steps)
        bx = (1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t * t * x1
        by = (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t * t * y1
        if i < steps:
            bx += random.uniform(-0.6, 0.6)
            by += random.uniform(-0.6, 0.6)
        _send_mouse(0, int(round(bx)), int(round(by)))
        time.sleep(dur / steps * random.uniform(0.8, 1.2))


MODE = {"mouse": "human", "speed": 1.0, "jitter": 3}  # set from config.json by bot.py (mouse_mode human|jump, mouse_speed, click_jitter)


def configure(cfg):
    MODE["mouse"] = cfg.get("mouse_mode", "human")
    MODE["speed"] = max(0.3, float(cfg.get("mouse_speed", 1.0)))
    MODE["jitter"] = int(cfg.get("click_jitter", 3))


LAST_SET = [None]  # where the bot last put the pointer (to notice when you grab the mouse)


def _sync_last():
    """Record where the pointer actually is after we moved it (SendInput can be a few pixels off)."""
    pos = cursor_pos()
    if pos:
        LAST_SET[0] = (int(pos[0]), int(pos[1]))
    LAST_MOVE_AT[0] = time.time()


def _move_begin():
    MOVING[0] += 1


def _move_end():
    _sync_last()
    MOVING[0] = max(0, MOVING[0] - 1)


def moving():
    return MOVING[0] > 0


def move(x, y, dur=None):
    _before_input()
    _move_begin()
    try:
        if MODE["mouse"] == "jump":  # no path at all: the pointer is placed on the target
            _send_mouse(0, x, y)
            return
        x0, y0 = cursor_pos() or (x, y)
        if dur is None:
            dur = min(0.3, 0.1 + math.hypot(x - x0, y - y0) / 5000) * random.uniform(0.85, 1.15)
        _path(x0, y0, x, y, dur / MODE["speed"])
        _send_mouse(0, x, y)
    finally:
        LAST_SET[0] = (int(x), int(y))
        _move_end()


TARGET = None  # game hwnd; when set, never press the mouse on any other window (e.g. trading/RDP windows)


class NotGameWindow(Exception):
    pass


def owns(x, y):
    if TARGET is None:
        return True
    hw = user32.WindowFromPoint(wt.POINT(int(x), int(y)))
    return user32.GetAncestor(hw, 2) == TARGET  # GA_ROOT


def _guard(x, y):
    """Only press the mouse on the game. If something covers it (toast, other app), bring the game back
    to the front and wait up to ~20 s; if it is still covered, give up (caller stops the bot)."""
    if TARGET is not None:  # never the title bar / window X (that opens the game's quit prompt)
        l, t, r, b = client_rect(TARGET)
        if not (l + 2 <= x < r - 2 and t + 2 <= y < b - 2):
            raise NotGameWindow(f"({x},{y}) is outside the game's client area - not clicking")
    for _ in range(10):
        _before_input()
        if owns(x, y):
            return
        if TARGET is not None:
            focus(TARGET)
        for _w in range(20):
            _before_input()
            time.sleep(0.1)
    raise NotGameWindow(f"({x},{y}) is covered by another window - not clicking")


def click(x, y, hold=None, jitter=None):
    _before_input()
    _move_begin()
    jitter = MODE["jitter"] if jitter is None else min(jitter, MODE["jitter"])
    x += random.randint(-jitter, jitter)
    y += random.randint(-jitter, jitter)
    _guard(x, y)
    move(x, y)
    time.sleep(random.uniform(0.04, 0.09))  # settle before pressing
    try:
        _send_mouse(MOUSEEVENTF_LEFTDOWN, x, y)
        time.sleep(hold if hold is not None else random.uniform(0.05, 0.12))
        _send_mouse(MOUSEEVENTF_LEFTUP, x, y)
    finally:
        LAST_SET[0] = (int(x), int(y))
        _move_end()


def drag(x1, y1, x2, y2, dur=None):
    _before_input()
    _move_begin()
    try:
        _guard(x1, y1)
        _guard(x2, y2)
        move(x1, y1)
        time.sleep(random.uniform(0.08, 0.15))
        _send_mouse(MOUSEEVENTF_LEFTDOWN, x1, y1)
        time.sleep(random.uniform(0.2, 0.3))  # press-and-hold so the game registers a map drag, not a tap
        _path(x1, y1, x2, y2, dur or random.uniform(0.8, 1.1))
        _send_mouse(0, x2, y2)
        time.sleep(random.uniform(0.15, 0.25))  # hold still before release so the map doesn't fling
        _send_mouse(MOUSEEVENTF_LEFTUP, x2, y2)
        LAST_SET[0] = (int(x2), int(y2))
    finally:
        _move_end()


def press_escape():
    """Escape, only while the game is the front window. On the plain map Escape opens the quit prompt,
    so the bot only uses it on popups and then checks for (and cancels) that prompt."""
    if TARGET is not None and user32.GetForegroundWindow() != TARGET:
        return False
    _press_escape_DISABLED()
    return True


def is_hung(hwnd):
    return bool(user32.IsHungAppWindow(hwnd))


def _press_escape_DISABLED():  # raw key; use press_escape()
    for flags in (0, KEYEVENTF_KEYUP):
        inp = INPUT(type=1)
        inp.u.ki = KEYBDINPUT(0x1B, 0, flags, 0, None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.03)


def cursor_pos():
    p = wt.POINT()
    if not user32.GetCursorPos(ctypes.byref(p)):
        return None  # call failed (e.g. desktop switch / RDP) - unknown, not (0,0)
    return p.x, p.y


def find_window(title_part):
    """Return (hwnd, title) of the first visible window whose title contains title_part (case-insensitive)."""
    found = []
    want = title_part.lower()

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if want in buf.value.lower():
                    found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else (None, None)


def client_rect(hwnd):
    """Client-area rect in screen coords: (left, top, right, bottom)."""
    r = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    p = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y, p.x + r.right, p.y + r.bottom


def focus(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # Windows refuses SetForegroundWindow from a background process; a tapped Alt key lifts that lock,
    # and a topmost on/off toggle lifts the game above any window covering it (e.g. Chrome / Claude app).
    user32.keybd_event(0x12, 0, 0, 0)
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.BringWindowToTop(hwnd)
    user32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0013)  # HWND_TOPMOST, NOMOVE|NOSIZE|NOACTIVATE
    user32.SetWindowPos(hwnd, wt.HWND(-2), 0, 0, 0, 0, 0x0013)  # HWND_NOTOPMOST (stays on top of the pile)
    time.sleep(0.3)


def grab(rect):
    """BGR numpy image of the given screen rect."""
    img = ImageGrab.grab(bbox=rect, all_screens=True)
    return np.array(img)[:, :, ::-1].copy()


MOUSEEVENTF_WHEEL = 0x0800


def wheel(x, y, notches):
    """Scroll at (x, y). Negative notches = scroll down (zoom out in most games)."""
    _before_input()
    _guard(x, y)
    move(x, y)
    time.sleep(random.uniform(0.08, 0.15))
    step = -1 if notches < 0 else 1
    for _ in range(abs(notches)):
        inp = INPUT(type=INPUT_MOUSE)
        inp.u.mi = MOUSEINPUT(0, 0, ctypes.c_ulong(120 * step).value, MOUSEEVENTF_WHEEL, 0, None)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(random.uniform(0.12, 0.22))
