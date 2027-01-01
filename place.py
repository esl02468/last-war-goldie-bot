"""Place and raise the Last War window, and dismiss leftover map popups safely.

Used by farm.py (the one-click button), the control panel, and the bot itself
so a chat window or a resized game cannot break screen detection again.
"""
from __future__ import annotations

import ctypes
import os
import time
import ctypes.wintypes as wt

import cv2
import numpy as np

import winio

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_POS = (80, 80)
DEFAULT_SIZE = (1326, 831)
# Empty-map taps as fractions of the client. Kept off the HUD and typical profile cards.
SAFE_TAPS = ((0.226, 0.421), (0.151, 0.505))
# Centre-to-centre gap between Confirm and Cancel on the game's quit prompt (1326-wide window).
CANCEL_LEFT_OF_CONFIRM = 166


def wanted(cfg):
    pos = cfg.get("client_pos") or list(DEFAULT_POS)
    size = cfg.get("client_size") or list(DEFAULT_SIZE)
    return (int(pos[0]), int(pos[1])), (int(size[0]), int(size[1]))


def client_matches(hwnd, pos, size, tol=6):
    r = winio.client_rect(hwnd)
    return (
        abs(r[0] - pos[0]) <= tol
        and abs(r[1] - pos[1]) <= tol
        and abs((r[2] - r[0]) - size[0]) <= tol
        and abs((r[3] - r[1]) - size[1]) <= tol
    )


def _owned(hwnd, x, y):
    hw = winio.user32.WindowFromPoint(wt.POINT(int(x), int(y)))
    return winio.user32.GetAncestor(hw, 2) == hwnd


def hud_covered(hwnd):
    """True if a landmark HUD point (Events, Base, Heroes, or centre) is under another window."""
    l, t, r, b = winio.client_rect(hwnd)
    pts = ((r - 50, t + 96), (r - 50, b - 40), (l + 50, b - 40), ((l + r) // 2, (t + b) // 2))
    return any(not _owned(hwnd, x, y) for x, y in pts)


def place_game(hwnd, pos, size):
    """Restore, move and resize so the client is at pos with size, then raise it. Returns the client rect."""
    if winio.user32.IsIconic(hwnd):
        winio.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        time.sleep(0.35)
    wr = wt.RECT()
    winio.user32.GetWindowRect(hwnd, ctypes.byref(wr))
    cr = winio.client_rect(hwnd)
    pad_l, pad_t = cr[0] - wr.left, cr[1] - wr.top
    pad_r, pad_b = wr.right - cr[2], wr.bottom - cr[3]
    winio.user32.SetWindowPos(
        hwnd, 0,
        pos[0] - pad_l, pos[1] - pad_t,
        size[0] + pad_l + pad_r, size[1] + pad_t + pad_b,
        0x0040,  # SWP_SHOWWINDOW
    )
    time.sleep(0.4)
    winio.focus(hwnd)
    return winio.client_rect(hwnd)


REFERENCE_WIDTH = 1326


def window_scale(hwnd, reference_width=REFERENCE_WIDTH):
    """UI scale versus the 1326-wide window the templates were captured on."""
    r = winio.client_rect(hwnd)
    width = r[2] - r[0]
    if width <= 0 or reference_width <= 0:
        return 1.0
    return width / float(reference_width)


def scaled_scales(scales, factor):
    """Stretch the configured match scales for the current window size."""
    out = []
    for s in scales:
        for m in (0.92, 1.0, 1.08):
            v = round(float(s) * float(factor) * m, 3)
            if 0.35 <= v <= 3.5 and v not in out:
                out.append(v)
    return out or [round(float(factor), 3)]


def ensure_placed(hwnd, cfg, log=None):
    """Raise the game. Resize it only when adapt_to_window_size is off.

    With adapt_to_window_size on (default), keep the current size, including
    large windows and fullscreen, and match templates to that size.
    Returns True when something was changed.
    """
    pos, size = wanted(cfg)
    adapt = cfg.get("adapt_to_window_size", True)
    iconic = bool(winio.user32.IsIconic(hwnd))
    if adapt:
        geometry_off = iconic
    else:
        geometry_off = iconic or not client_matches(hwnd, pos, size)
    covered = (not geometry_off) and hud_covered(hwnd)
    buried = winio.user32.GetForegroundWindow() != hwnd
    if not (geometry_off or covered or buried):
        return False
    if geometry_off and adapt and iconic:
        winio.user32.ShowWindow(hwnd, 9)  # SW_RESTORE, keep the size it had
        time.sleep(0.35)
        winio.focus(hwnd)
        if log:
            log("Restored the game window and kept its current size")
    elif geometry_off:
        place_game(hwnd, pos, size)
        if log:
            log(f"Placed game window at {list(pos)} size {list(size)}")
    else:
        winio.focus(hwnd)
        if log:
            log("Brought the game window to the front")
    return True


def _load_templates(prefix):
    out = []
    td = os.path.join(HERE, "templates")
    if not os.path.isdir(td):
        return out
    for fn in sorted(os.listdir(td)):
        if fn.startswith(prefix) and fn.lower().endswith(".png"):
            im = cv2.imread(os.path.join(td, fn))
            if im is not None:
                out.append((fn, im))
    return out


def _best(im, tpls):
    if im is None or not tpls:
        return None
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im
    best = None
    factor = gray.shape[1] / float(REFERENCE_WIDTH) if gray.shape[1] else 1.0
    scales = scaled_scales([1.0], factor)
    for name, tg in tpls:
        g0 = cv2.cvtColor(tg, cv2.COLOR_BGR2GRAY) if tg.ndim == 3 else tg
        for s in scales:
            g = cv2.resize(g0, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
            if g.shape[0] >= gray.shape[0] or g.shape[1] >= gray.shape[1] or g.shape[0] < 8 or g.shape[1] < 8:
                continue
            r = cv2.matchTemplate(gray, g, cv2.TM_CCOEFF_NORMED)
            _, maxv, _, maxl = cv2.minMaxLoc(r)
            hit = (float(maxv), maxl[0] + g.shape[1] // 2, maxl[1] + g.shape[0] // 2, name)
            if best is None or hit[0] > best[0]:
                best = hit
    return best


def is_map(im, cfg):
    th = float(cfg.get("threshold", 0.8))
    ev = _best(im, _load_templates("events_icon"))
    if ev and ev[0] >= th:
        return True
    mp = _best(im, _load_templates("map_"))
    return bool(mp and mp[0] >= th)


def _cancel_quit_if_open(hwnd, cfg, im, rect, log=None):
    """If the red Confirm on the quit prompt is showing, click Cancel to its left. Never clicks Confirm."""
    th = float(cfg.get("threshold", 0.8))
    hit = _best(im, _load_templates("confirm_red"))
    if not hit or hit[0] < th:
        return im, False
    cx, cy = hit[1], hit[2]
    factor = (rect[2] - rect[0]) / float(REFERENCE_WIDTH) if rect[2] > rect[0] else 1.0
    cancel_x = cx - int(round(CANCEL_LEFT_OF_CONFIRM * factor))
    l, t, r, b = rect
    sx, sy = l + cancel_x, t + cy
    if not (l + 8 <= sx < r - 8 and t + 8 <= sy < b - 8):
        if log:
            log("Quit prompt is open but Cancel is not in a safe spot - not clicking")
        return im, False
    if log:
        log("Quit prompt is open - clicking Cancel")
    winio.TARGET = hwnd
    winio.click(sx, sy, jitter=1)
    time.sleep(1.0)
    rect = winio.client_rect(hwnd)
    return winio.grab(rect), True


def dismiss_popups(hwnd, cfg, log=None, taps=2):
    """Close a leftover player profile or tile selection with safe empty-map taps.

    If the game's quit prompt is showing, clicks Cancel only (never Confirm / Set Off / Buy).
    Returns True when the map HUD is visible afterwards.
    """
    winio.TARGET = hwnd
    winio.focus(hwnd)
    time.sleep(0.2)
    rect = winio.client_rect(hwnd)
    im = winio.grab(rect)
    im, _ = _cancel_quit_if_open(hwnd, cfg, im, rect, log=log)
    if is_map(im, cfg):
        return True
    for fx, fy in SAFE_TAPS[:taps]:
        rect = winio.client_rect(hwnd)
        x = rect[0] + int((rect[2] - rect[0]) * fx)
        y = rect[1] + int((rect[3] - rect[1]) * fy)
        if not _owned(hwnd, x, y):
            winio.focus(hwnd)
            time.sleep(0.2)
            if not _owned(hwnd, x, y):
                continue
        if log:
            log("Dismissing a leftover popup (safe empty-map tap)")
        winio.click(x, y, jitter=1)
        time.sleep(1.1)
        rect = winio.client_rect(hwnd)
        im = winio.grab(rect)
        im, _ = _cancel_quit_if_open(hwnd, cfg, im, rect, log=log)
        if is_map(im, cfg):
            return True
    return is_map(im, cfg)


def prepare_game(cfg, log=None, dismiss=True):
    """Find, place, raise the game, and optionally dismiss leftover popups.

    Returns (hwnd, title) or (None, error string).
    """
    title_part = cfg.get("window_title") or "Last War"
    hwnd, title = winio.find_window(title_part)
    if not hwnd:
        return None, f"Last War is not open (no window containing '{title_part}'). Open the game first."
    ensure_placed(hwnd, cfg, log=log)
    if dismiss:
        if dismiss_popups(hwnd, cfg, log=log) and log:
            log("Game is on the world map")
        elif log:
            log("Could not confirm the world-map HUD yet - the bot will keep trying")
    return hwnd, title
