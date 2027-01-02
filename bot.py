"""Last War gold-zombie bot. Local only: OpenCV template matching, optional local VLM (Ollama) fallback.

Stop it any time: press F12 (works even while the game has focus), click Stop, move the mouse
into the TOP-LEFT corner of the screen, create a file named STOP in the bot folder, or press Ctrl+C.
Moving the mouse yourself pauses the bot; it continues after you leave the mouse alone for a while.
A stop does not auto-restart and the bot will not take the mouse back after you stop it.

  python bot.py --dry      # look only: saves debug.png with what it sees, clicks nothing
  python bot.py            # run
"""
import argparse
import ctypes
import ctypes.wintypes
import base64
import json
import random
import os
import re
import sys
import time

import cv2
import numpy as np

import finder
import chores
import event_schedule
import place
import stopctl
import winio
from heal import Healer

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "templates")
STOP_FILE = os.path.join(HERE, "STOP")
LOG = os.path.join(HERE, "bot.log")


def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_cfg():
    """config.example.json supplies defaults; config.json (your settings) overrides them."""
    cfg = {}
    for name in ("config.example.json", "config.json"):
        p = os.path.join(HERE, name)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                cfg.update(json.load(f))
    return cfg


def load_templates(prefix):
    """All templates/<prefix>*.png as BGR arrays."""
    out = []
    if os.path.isdir(TPL):
        for n in sorted(os.listdir(TPL)):
            if n.lower().startswith(prefix.lower()) and n.lower().endswith(".png"):
                img = cv2.imread(os.path.join(TPL, n))
                if img is not None:
                    out.append((n, img))
    return out


def match(screen, templates, threshold, scales, max_hits=20):
    """Multi-scale template match. Returns [(score, cx, cy, w, h, name)] best first, overlaps removed."""
    hits = []
    if finder.image_empty(screen):
        return hits
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    for name, tpl in templates:
        tg = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
        for s in scales:
            t = cv2.resize(tg, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
            h, w = t.shape
            if h > gray.shape[0] or w > gray.shape[1] or h < 8 or w < 8:
                continue
            res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
            ys, xs = np.where(res >= threshold)
            for x, y in zip(xs, ys):
                hits.append((float(res[y, x]), x + w // 2, y + h // 2, w, h, name))
    hits.sort(key=lambda r: -r[0])
    kept = []
    for hit in hits:
        if all(abs(hit[1] - k[1]) > max(hit[3], k[3]) * 0.6 or abs(hit[2] - k[2]) > max(hit[4], k[4]) * 0.6 for k in kept):
            kept.append(hit)
            if len(kept) >= max_hits:
                break
    return kept


def vlm_find(screen, cfg):
    """Ask the local vision model (Ollama) where gold zombies are. Slow on CPU (~30-90 s). Returns [(cx, cy)]."""
    import requests
    h, w = screen.shape[:2]
    target_w = 1008
    k = target_w / w
    small = cv2.resize(screen, (target_w, int(h * k)))
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])
    prompt = (f"This is a {small.shape[1]}x{small.shape[0]} screenshot of a mobile strategy game world map. "
              "Find every GOLD / golden-colored zombie unit on the map (not UI icons, not buildings). "
              'Reply ONLY with JSON: [{"bbox_2d":[x1,y1,x2,y2]}] in pixel coordinates of this image, or [] if none.')
    try:
        r = requests.post(cfg.get("ollama_url", "http://127.0.0.1:11434") + "/api/chat", timeout=300, json={
            "model": cfg.get("vlm_model", "qwen2.5vl:7b"), "stream": False, "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(buf).decode()]}]})
        text = r.json()["message"]["content"]
    except Exception as e:
        log(f"VLM error: {e}")
        return []
    pts = []
    for m in re.finditer(r"\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]", text):
        x1, y1, x2, y2 = map(int, m.groups())
        cx, cy = (x1 + x2) / 2 / k, (y1 + y2) / 2 / k
        if 0 <= cx < w and 0 <= cy < h:
            pts.append((int(cx), int(cy)))
    log(f"VLM found {len(pts)}")
    return pts


class StopBot(Exception):
    pass


class Stats:
    """Live numbers for the control panel and for comparing strategies (stats.json)."""
    PATH = os.path.join(HERE, "stats.json")

    def __init__(self, mode):
        self.d = {"started": time.time(), "mode": mode, "attacks": 0, "stamina_used": 0, "refills": 0,
                  "stamina_items": 0, "waits": {}, "heals": 0, "strategies": {}, "march_seconds": [], "state": "starting",
                  "last": ""}
        self.save()

    LOG = os.path.join(HERE, "attacks.csv")

    def row(self, event, found="", strategy="", before=None, after=None, note=""):
        """One line per attack / search / refill / recovery in attacks.csv (opens in Excel)."""
        new = not os.path.exists(self.LOG)
        try:
            with open(self.LOG, "a", encoding="utf-8") as f:
                if new:
                    f.write("time,event,goldie_found,strategy,stamina_before,stamina_after,note\n")
                f.write(",".join(str(v) for v in (time.strftime("%Y-%m-%d %H:%M:%S"), event, found, strategy,
                                                    "" if before is None else before, "" if after is None else after,
                                                    str(note).replace(",", ";"))) + "\n")
        except OSError:
            pass

    def strat(self, name):
        return self.d["strategies"].setdefault(name, {"tries": 0, "found": 0, "attacks": 0, "fails": 0, "seconds": 0.0})

    def add(self, key, n=1):
        self.d[key] = self.d.get(key, 0) + n
        self.save()

    def wait(self, why, sec):
        self.d["waits"][why] = round(self.d["waits"].get(why, 0) + sec, 1)
        self.save()

    def state(self, st, last=None):
        self.d["state"] = st
        if last:
            self.d["last"] = last
        self.save()

    def save(self):
        d = dict(self.d)
        mins = max(1e-9, (time.time() - d["started"]) / 60)
        d["minutes"] = round(mins, 1)
        d["attacks_per_min"] = round(d["attacks"] / mins, 2)
        try:
            tmp = self.PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=1)
            os.replace(tmp, self.PATH)
        except OSError:
            pass


DEADLINE = [None]  # epoch seconds; set in main from cfg["stop_at"]


USER_PAUSE = [20]  # seconds without mouse movement before the bot continues after you grabbed the mouse (0 = off)


def _wait_for_user():
    """You moved the mouse while the bot runs: hold still until you leave it alone for USER_PAUSE seconds."""
    log(f"You moved the mouse - pausing. I continue after {USER_PAUSE[0]} s without mouse movement. "
        "Press F12 to stop instantly (top-left corner or Stop also work).")
    last, still = winio.cursor_pos(), time.time()
    while time.time() - still < USER_PAUSE[0]:
        time.sleep(0.5)
        c = winio.cursor_pos()
        if c and c[0] <= 2 and c[1] <= 2:
            raise StopBot(f"mouse in top-left corner {c}")
        if stopctl.should_stop() or os.path.exists(STOP_FILE):
            raise StopBot(stopctl.reason() if stopctl.should_stop() else "STOP file present")
        if c != last:
            last, still = c, time.time()
    winio.LAST_SET[0] = None
    log("Mouse left alone - continuing")


def check_stop(user_mouse=True):
    if stopctl.should_stop():
        raise StopBot(stopctl.reason() if stopctl._flag.is_set() else "STOP file present")
    if DEADLINE[0] and time.time() > DEADLINE[0]:
        raise StopBot("reached stop_at time")
    c = winio.cursor_pos()
    if c and c[0] <= 2 and c[1] <= 2:  # must stay parked in the corner ~3 s (a passing or glitched (0,0) doesn't count)
        for _ in range(8):
            time.sleep(0.4)
            c = winio.cursor_pos()
            if not (c and c[0] <= 2 and c[1] <= 2):
                log(f"  cursor touched the top-left corner briefly - not stopping (now at {c})")
                return
        raise StopBot(f"mouse in top-left corner {c}")
    if os.path.exists(STOP_FILE):
        raise StopBot("STOP file present")
    # During the bot's own mouse path the cursor is mid-move; that is not you grabbing the mouse.
    if (user_mouse and not winio.moving() and USER_PAUSE[0]
            and (time.time() - winio.LAST_MOVE_AT[0]) > 0.5):
        ls = winio.LAST_SET[0]
        if ls and c and abs(c[0] - ls[0]) + abs(c[1] - ls[1]) > 60:
            _wait_for_user()


PAUSE_VAR = [0.0]   # config "pause_variance" (0-1): every wait is stretched by a random 0..N share, so the rhythm is not metronomic


def sleep(sec):
    if sec < 30 and PAUSE_VAR[0] > 0:
        sec *= 1 + random.uniform(0, PAUSE_VAR[0])
    end = time.time() + sec
    while time.time() < end:
        check_stop()
        time.sleep(min(0.25, max(0, end - time.time())))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="detect only, save debug.png, no clicks")
    ap.add_argument("--vlm", action="store_true", help="use local vision model when templates find nothing")
    ap.add_argument("--until-empty", action="store_true", help="stop (instead of waiting) when stamina is used up and no free refills are left")
    ap.add_argument("--max", type=int, default=None, help="max attacks this run")
    ap.add_argument("--no-home", action="store_true", help="don't jump to base first")
    ap.add_argument("--find", action="store_true", help="Find Goldies mode: zoom out, spot the gold zombies on the map yourself, tap the best group (falls back to the in-game Search)")
    ap.add_argument("--strategy", choices=["auto", "find", "nearest", "search", "ring"], help="override the strategy from config.json")
    ap.add_argument("--search", action="store_true", help="only use the in-game Events > Zombie Invasion > Search")
    ap.add_argument("--ring", action="store_true", help="old method: zoom out around base instead of Events > Zombie Invasion > Search (no Search fallback)")
    ap.add_argument("--skip-center",action="store_true", help="don't attack the zombie in the middle of the screen")
    args = ap.parse_args()
    stopctl.install_hotkey()
    winio.set_stop_check(lambda: check_stop(user_mouse=False))
    cfg = load_cfg()
    mode = "ring" if args.ring else "find" if args.find else "search" if args.search else cfg.get("mode", "auto")
    if mode not in ("auto", "find", "nearest", "search", "ring"):
        mode = "auto"
    if args.strategy:
        mode = args.strategy
    if cfg.get("allow_gem_spend"):
        log("allow_gem_spend is locked OFF - the bot never spends gems/diamonds or money")
    cfg["allow_gem_spend"] = False
    USER_PAUSE[0] = int(cfg.get("pause_when_you_move_mouse", 20))
    stats = Stats(mode)
    import datetime
    if cfg.get("stop_at"):  # hard stop at a clock time (next occurrence), so it never runs into the trading day
        hh, mm = map(int, cfg["stop_at"].split(":"))
        now = datetime.datetime.now()
        dl = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if dl <= now:
            dl += datetime.timedelta(days=1)
        DEADLINE[0] = dl.timestamp()
        log(f"Will stop at {dl:%a %H:%M}")
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x1 | 0x2)  # keep PC + screen awake while running
    max_attacks = args.max if args.max is not None else cfg["max_attacks"]
    if args.until_empty:
        cfg["stop_when_out_of_stamina"] = True

    hwnd, title = winio.find_window(cfg["window_title"])
    if not hwnd:
        sys.exit(f"Game window containing '{cfg['window_title']}' not found. Open the game, or fix window_title in config.json.")
    log(f"Window: {title}")
    try:  # templates are tuned to this spot/size: put the window back if something moved or covered it
        place.ensure_placed(hwnd, cfg, log=log)
        place.dismiss_popups(hwnd, cfg, log=log)
    except Exception as e:
        log(f"Couldn't place the game window: {e}")
        winio.focus(hwnd)

    world_button = load_templates("world_button")

    def leave_base_interior(why=""):
        """The base interior has no Goldies and no Zombie Invasion search. WORLD goes to the world map."""
        if not world_button:
            return False
        rr, im = shot()
        hh = match(im, world_button, 0.8, [1.0], 1)
        if not hh:
            return False
        log("On the base interior - clicking WORLD to reach the world map" + (f" ({why})" if why else ""))
        winio.click(rr[0] + hh[0][1], rr[1] + hh[0][2])
        sleep(2.2)
        return True

    zombies = load_templates("gold_zombie")
    steps = [(s, load_templates(s)) for s in cfg["click_steps"]]
    stop_tpls = load_templates("stop_")  # e.g. stop_no_stamina.png -> bot ends when seen
    if not zombies and not args.vlm:
        sys.exit("No templates/gold_zombie*.png yet. Run capture.cmd first (or use --vlm).")
    for s, t in steps:
        if not t:
            sys.exit(f"Missing templates/{s}*.png. Run capture.cmd and save one named '{s}'.")

    scales = cfg["scales"]
    if cfg.get("adapt_to_window_size", True):
        factor = place.window_scale(hwnd)
        scales = place.scaled_scales(scales, factor)
        cfg["find_scales"] = place.scaled_scales(cfg.get("find_scales", scales), factor)
        log(f"Window scale {factor:.2f} versus 1326-wide capture - matching templates for this size")
    idle_list = load_templates("squad_idle")
    idle_tpl = idle_list[0][1] if idle_list else None
    unlikely = load_templates("unlikely")
    home = load_templates("home")
    if home and not args.no_home:
        r0 = winio.client_rect(hwnd)
        hits = match(winio.grab(r0), home, cfg["threshold"], [1.0], 1)
        if hits:
            log("Jumping to base")
            if not args.dry:
                winio.click(r0[0] + hits[0][1], r0[1] + hits[0][2])
            time.sleep(2.5)
        else:
            log("Home button not shown - assuming camera is already at base")
    attacks, misses, pan_i, fails, squad_waits = 0, 0, 0, 0, 0
    at_base, base_skips, bad_base, last_find = [False], [], [], [None]  # camera on the base view? / Goldies attacked, in base-view coordinates
    skip = []  # screen positions of zombies already attacked / unreachable (shifted whenever the camera moves)
    pans = cfg["pan_pattern"]
    zth = cfg.get("zombie_threshold", cfg["threshold"])

    if args.skip_center:  # the zombie in the middle was just attacked by hand
        r0 = winio.client_rect(hwnd)
        mt = cfg["after_march_target"]
        skip.append((-1, -999, -999, time.time()))

    def in_ui(x, y, W, H):
        return any(a * W <= x <= c * W and b * H <= y <= e * H for a, b, c, e in cfg["ignore_rects"])

    far = load_templates("goldie_far")
    base_far = load_templates("base_far")
    backs = load_templates("back") + load_templates("close")
    winio.configure(cfg)
    PAUSE_VAR[0] = float(cfg.get("pause_variance", 0))
    winio.TARGET = hwnd  # never press the mouse on any other window

    def shot():
        rr = winio.client_rect(hwnd)
        im = winio.grab(rr)
        for _ in range(3):
            if not finder.image_empty(im):
                return rr, im
            time.sleep(0.3)
            rr = winio.client_rect(hwnd)
            im = winio.grab(rr)
        if not ctypes.windll.user32.IsWindow(hwnd):
            raise StopBot("game window closed - the runner will start Last War again")
        raise RuntimeError("empty screenshot")

    def back_out():
        """Close a popup/march screen WITHOUT Escape (Escape on the map = quit-game prompt)."""
        rr, im = shot()
        hits = match(im, backs, cfg["threshold"], scales, 1) if backs else []
        if hits:
            winio.click(rr[0] + hits[0][1], rr[1] + hits[0][2])
            sleep(1)
            return True
        log("  no back/close button seen - self-healing")
        return heal("no back/close button")

    def go_base_zoomed_out():
        rr, im = shot()
        for tpl in (base_far, home):
            hits = match(im, tpl, cfg["threshold"], [1.0], 1) if tpl else []
            if hits:
                winio.click(rr[0] + hits[0][1], rr[1] + hits[0][2])
                sleep(2.5)
                break
        rr = winio.client_rect(hwnd)
        W, H = rr[2] - rr[0], rr[3] - rr[1]
        winio.wheel(rr[0] + int(W * 0.45), rr[1] + int(H * 0.45), -cfg.get("zoom_out_notches", 10))
        sleep(1.5)

    def idle_squads():
        """Screen points of idle (zZ) squad tabs, left to right. Positions vary with zoom, so scan the squad bar."""
        rr, im = shot()
        Hs, Ws = im.shape[:2]
        y0, x0 = int(0.78 * Hs), int(0.15 * Ws)
        bar = im[y0:int(0.98 * Hs), x0:int(0.85 * Ws)]
        hits = sorted(match(bar, idle_list, cfg["idle_threshold"], [0.9, 1.0, 1.1], 4), key=lambda h: h[1])
        dx, dy = cfg["squad_tab_click_offset"]
        return [(rr[0] + x0 + h[1] + int(dx * Ws), rr[1] + y0 + h[2] + int(dy * Hs)) for h in hits]

    _ocr = []

    def power_check(im):
        """OCR the march popup: (squad power, zombie power) from the 'X  VS  Y' row, or None."""
        import re
        if not _ocr:
            from rapidocr_onnxruntime import RapidOCR
            _ocr.append(RapidOCR())
        Hh, Ww = im.shape[:2]
        res, _ = _ocr[0](im[int(0.3 * Hh):int(0.8 * Hh), int(0.2 * Ww):int(0.8 * Ww)])
        vals = []
        for box, txt, _c in res or []:
            m = re.match(r"^(\d+(?:[.,]\d+)?)\s*([KMB])$", txt.strip().upper())
            if m:
                v = float(m.group(1).replace(",", ".")) * {"K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)]
                vals.append((sum(p[0] for p in box) / 4, sum(p[1] for p in box) / 4, v))
        for a in vals:
            for b in vals:
                if a[0] < b[0] - 80 and abs(a[1] - b[1]) < 15:
                    return a[2], b[2]
        return None

    def ocr_tokens(im, box=None):
        if not _ocr:
            from rapidocr_onnxruntime import RapidOCR
            _ocr.append(RapidOCR())
        x0, y0 = (box[0], box[1]) if box else (0, 0)
        sub = im[box[1]:box[3], box[0]:box[2]] if box else im
        res, _ = _ocr[0](sub)
        return [(x0 + sum(q[0] for q in b) / 4, y0 + sum(q[1] for q in b) / 4, t.strip()) for b, t, _c in res or []]

    close_x = load_templates("close_x")
    get_stam = load_templates("get_stamina")
    other_dev = load_templates("other_device")
    confirm_red = load_templates("confirm_red")
    refills = [0, 0]  # total this run, since last attack
    nothing_until = [0.0]  # the Regain Stamina dialog showed nothing usable: don't reopen it every attack until then

    stam = [None]  # last read stamina; each attack takes 10, so only re-read when it gets low

    stam_icon = load_templates("stamina_icon")

    def read_stamina(im):
        """(value, x, y) of the stamina number at the top left, or None.
        The number sits on a green bar that OCR likes to read as an extra '1' (37 -> 137), so it is read three
        ways (different crops / sizes, green masked out) and the most common answer wins (ties: the lowest).
        A single digit is too small for OCR: icon clearly there but no number -> 0 ('below 10'); the exact
        value is then read from the Regain Stamina dialog."""
        Hs, Ws = im.shape[:2]
        hh = match(im[:int(0.2 * Hs), :int(0.25 * Ws)], stam_icon, 0.7, [0.8, 0.9, 1.0, 1.1, 1.25], 1) if stam_icon else []
        if not hh:
            sb = (0, int(0.07 * Hs), int(0.1 * Ws), int(0.115 * Hs))
            nums = [t for t in ocr_tokens(im, sb) if re.fullmatch(r"\d{1,3}", t[2])]
            return (int(nums[0][2]), int(nums[0][0]), int(nums[0][1])) if nums else None
        sc0, cx, cy, w = hh[0][0], hh[0][1], hh[0][2], hh[0][3]
        votes = []
        for a, b, ph, k, mask in ((0.6, 4, 14, 1, False), (0.75, 3.4, 14, 2, True), (0.6, 3.2, 12, 3, True)):
            x0 = cx + int(w * a)
            c = im[max(0, cy - ph):cy + ph, x0:cx + int(w * b)].copy()
            if c.size == 0:
                continue
            if mask:
                B, G, R = [c[:, :, i].astype(int) for i in range(3)]
                c[(G - R > 40) & (G - B > 20)] = (40, 40, 40)
            if k > 1:
                c = cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
            c = cv2.copyMakeBorder(c, 10, 10, 10, 10, cv2.BORDER_REPLICATE)
            txt = "".join(t[2] for t in ocr_tokens(c)).replace(" ", "")
            if re.fullmatch(r"\d{1,3}", txt):
                votes.append(int(txt))
        tx, ty = cx + int(w * 1.8), cy
        if not votes:
            return (0, tx, ty) if sc0 >= 0.85 else None
        best = sorted(set(votes), key=lambda v: (-votes.count(v), v))[0]
        return best, tx, ty

    def wait_for_stamina(why):
        """Nothing free left (or refills off): wait and look again. Never buys anything."""
        mins = float(cfg.get("stamina_poll_minutes", 5))
        stats.row("out of stamina", "", "", stam[0], stam[0], why)
        if cfg.get("stop_when_out_of_stamina"):
            raise StopBot(f"out of stamina ({why}) - no free refills left, nothing bought")
        log(f"{why} - waiting {mins:g} min for stamina to grow back (never buys any)")
        stats.state("waiting for stamina", why)
        stats.wait("stamina", mins * 60)
        sleep(mins * 60)
        last_ok[0] = time.time()
        stam[0] = None
        return "waited"

    def ensure_stamina():
        """Normal map view: read stamina. Below refill_below: free claim / 10 / 50-stamina items from the bag
        (if stamina_refill is on), else wait for it to regrow. Never gems, never 'Buy'.
        Returns True (go on) or "waited"."""
        floor = cfg.get("stamina_floor", 0)  # stamina to LEAVE in the bar: stop before an attack would take it below this
        cost = int(cfg.get("attack_cost", 10))
        if stam[0] is not None and stam[0] >= max(cfg.get("refill_below", 20), floor) + cost:
            return True
        rr, im = shot()
        got = read_stamina(im)
        if not got:
            return True  # stamina number not visible (another screen) - check later
        st, sx, sy = got
        fixed = finder.correct_stamina_read(st, stam[0])
        if fixed != st:
            log(f"  stamina read {st} but expected about {stam[0]} - the green bar read as a '1': using {fixed}")
            st = fixed  # (attacks on a Goldie someone else already killed give the stamina back, so higher is OK)
        stam[0] = st
        stats.d["stamina_now"] = st
        log(f"  stamina {st}")
        if floor and st < floor + cost:
            return wait_for_stamina(f"stamina {st} is at the floor you set ({floor})")
        if st >= cfg.get("refill_below", 20):
            return True
        if not cfg.get("stamina_refill", True):
            return wait_for_stamina(f"stamina {st} and refills are off") if st < cost else True
        if time.time() < nothing_until[0] and st >= cost:
            return True  # looked a moment ago: nothing usable in the bag, enough to attack - don't spend ~8s on the dialog again
        log(f"Stamina {st} - refilling from free items")
        stats.state("refilling stamina")
        winio.click(rr[0] + sx, rr[1] + sy)
        if refill_from_dialog():
            return True
        return wait_for_stamina("no free stamina items left") if (stam[0] or 0) < cost else True

    def refill_from_dialog():
        """Regain Stamina dialog was just asked for: free claim, else 10 / 50 items. Never 'Buy' (diamonds)."""
        dlg = None
        for _ in range(25):  # wait until the Regain Stamina dialog is really open (fast picture check, no OCR)
            sleep(0.2)
            rr, im = shot()
            Hs, Ws = im.shape[:2]
            if match(im, close_x, cfg["threshold"], [1.0], 1):
                sleep(0.5)  # let the open animation finish, then read the settled dialog
                rr, im = shot()
                dlg = ocr_tokens(im, (int(0.3 * Ws), int(0.15 * Hs), int(0.8 * Ws), int(0.75 * Hs)))
                if not any(t[2].replace(" ", "").startswith(("10Stamina", "50Stamina")) for t in dlg):
                    dlg = None  # some other window with an X - don't touch it
                break
        if dlg is None:
            log("  stamina dialog didn't open - will retry later")
            return True
        def btn_for(dlg, im, name):
            row = [t for t in dlg if t[2].replace(" ", "").startswith(name.replace(" ", ""))]
            if not row:
                return None
            ry = row[0][1]
            same = [t for t in dlg if -20 < t[1] - ry < 80 and t[0] > row[0][0] + 150]
            if any("Buy" in t[2] for t in same):
                return None  # diamonds - never
            multi = [t for t in same if re.fullmatch(r"[xX×]\d+", t[2].replace(" ", ""))]
            if multi and name != "75 Stamina":  # the 'xN' button left of Use: uses just enough to fill the bar
                return int(multi[0][0]), int(multi[0][1])
            btn = [t for t in same if t[2] in ("Use", "Claim")]
            if btn:
                return int(btn[0][0]), int(btn[0][1])
            if name == "75 Stamina":
                return None  # free claim only when the word 'Claim' is really there (else it's a cooldown timer)
            # OCR often misreads 'Use' (e.g. 'asn'): accept the blue button in the button column instead
            bx, by = int(0.608 * Ws), int(ry + 0.025 * Hs)
            px = bx - int(0.025 * Ws)  # beside the white text, on the button colour
            patch = im[by - 5:by + 5, px - 5:px + 5].reshape(-1, 3).mean(0)  # BGR
            return (bx, by) if patch[0] > 150 and patch[0] > patch[2] + 60 else None

        def cur_stam(dlg):
            for t in dlg:
                m = re.match(r"(\d+)/(\d+)$", t[2].replace(" ", ""))
                if m and int(m.group(2)) >= 100:
                    return int(m.group(1))
            return None

        fill_to = cfg.get("fill_to", 110)
        before_refill = cur_stam(dlg)
        used = []
        for _ in range(14):  # fill the bar: free claim, then 50s, then 10s to top up
            cur = cur_stam(dlg)
            if cur is not None and cur >= fill_to:
                break
            room = 999 if cur is None else 120 - cur
            order = [n for n, v in (("75 Stamina", 75), ("50 Stamina", 50), ("10 Stamina", 10)) if v <= room]
            if cur is None and used:
                break  # can't read the bar - don't keep spending blind
            hit = None
            for name in order:
                if name == "50 Stamina":  # keep a reserve of 50-stamina items for you
                    r50 = [t for t in dlg if t[2].replace(" ", "").startswith("50Stamina")]
                    own = [t for t in dlg if r50 and 0 < t[1] - r50[0][1] < 80 and t[2].replace(" ", "").lower().startswith("owned")]
                    m = own and re.search(r"(\d+)", own[0][2])
                    if m and int(m.group(1)) <= cfg.get("reserve_50", 0):
                        log(f"  50-stamina items down to {m.group(1)} - keeping the reserve")
                        continue
                hit = btn_for(dlg, im, name)
                if hit:
                    break
            if not hit:
                break
            if any("buy" in t[2].lower() and abs(t[0] - hit[0]) < 90 and abs(t[1] - hit[1]) < 45 for t in dlg):
                log("  a 'Buy' (diamonds) button is right there - not clicking")
                break
            winio.click(rr[0] + hit[0], rr[1] + hit[1], jitter=2)
            used.append(name.split()[0])
            for _w in range(4):  # a 'received' animation can cover the bar for a moment
                sleep(0.8)
                rr, im = shot()
                dlg = ocr_tokens(im, (int(0.3 * Ws), int(0.15 * Hs), int(0.8 * Ws), int(0.75 * Hs)))
                if cur_stam(dlg) is not None:
                    break
        cur = cur_stam(dlg)
        hh = match(im, close_x, cfg["threshold"], [1.0], 1)
        if hh:
            winio.click(rr[0] + hh[0][1], rr[1] + hh[0][2])
            sleep(0.6)
        if not used:
            nothing_until[0] = time.time() + 600
            if cur is not None and cur >= 10:
                stam[0] = cur  # the dialog shows the real number (the HUD read can be off by 100): trust it from now on
                return True
            log("No free stamina items left above the reserve (won't use gems/diamonds).")
            stam[0] = cur if cur is not None else 0
            return False
        log(f"  used {'+'.join(used)} stamina items -> {cur}/120")
        stats.row("refill", "", "free items", before_refill, cur, "+".join(used) + " (no gems)")
        refills[0] += len(used)
        refills[1] += 1
        stats.add("refills")
        stats.add("stamina_items", len(used))
        stam[0] = cur
        if refills[1] > 2:
            log("Refilled 3 times without an attack - leaving remaining items alone and recovering (not stopping; stamina remains)")
            return (stam[0] or 0) >= int(cfg.get("attack_cost", 10))
        if refills[0] > cfg.get("max_refills", 300):
            log("Hit max_refills for this run - waiting for stamina to grow back instead of stopping")
            return wait_for_stamina("hit max_refills")
        return True

    inv_search = load_templates("inv_search")
    inv_tab = load_templates("tab_zombie_invasion")
    events_icon = load_templates("events_icon")
    back_arrow = load_templates("back_arrow")
    healer = Healer(shot=shot, click=lambda x, y: winio.click(x, y), match=match, ocr_tokens=lambda im: ocr_tokens(im),
                    log=log, good_tpls=[events_icon, inv_search, inv_tab, steps[0][1], steps[-1][1], get_stam],
                    close_tpls=[t for t in (close_x, backs, back_arrow) if t], cfg=cfg, sleep=sleep)
    heals = [0]  # failed self-heals in a row

    def heal(why):
        if other_dev and match(shot()[1], other_dev, cfg["threshold"], [1.0], 1):
            raise StopBot("account active on another device")  # main loop clicks Confirm on the next pass
        attempts = max(3, int(cfg.get("max_heals", 3)))
        delays = (5, 15, 30)
        for i in range(attempts):
            check_stop()
            label = why if i == 0 else f"{why} (retry {i + 1}/{attempts})"
            if healer.recover(label):
                heals[0] = 0
                return True
            heals[0] += 1
            wait = delays[min(i, len(delays) - 1)]
            log(f"  self-heal failed (try {i + 1}/{attempts}) - retry in {wait}s (stamina remains, not stopping)")
            sleep(wait)
        log(f"  self-heal failed {attempts} times - backing off 60s and continuing (will not stop while stamina remains)")
        sleep(60)
        heals[0] = 0
        return False

    def invasion_search():
        """Events > Zombie Invasion > Search: the game jumps to the nearest invading zombie and opens its popup."""
        th = cfg["threshold"]
        blank = 0
        for _ in range(30):
            check_stop()
            rr, im = shot()
            Wr, Hr = rr[2] - rr[0], rr[3] - rr[1]
            for tpl, wait in ((inv_search, 0.4), (inv_tab, 0.4), (events_icon, 0.6)):
                hh = match(im, tpl, th, [1.0], 1)
                if hh:
                    winio.click(rr[0] + hh[0][1], rr[1] + hh[0][2])
                    sleep(wait)
                    if tpl is inv_search:
                        sleep(0.6)
                        rr2, im2 = shot()
                        if not match(im2, inv_search, th, [1.0], 1):
                            return True  # jumped to a zombie
                        # still on Events: no zombies left in this wave -> read "next wave ... arrive in HH:MM:SS"
                        H2, W2 = im2.shape[:2]
                        txt = " ".join(t[2] for t in ocr_tokens(im2, (int(0.25 * W2), int(0.86 * H2), int(0.8 * W2), int(0.92 * H2))))
                        m = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", txt)
                        secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else 120
                        return min(max(secs + 20, 30), 1800)
                    break
            else:
                if match(im, back_arrow, th, [1.0], 1):  # Events open on another tab: scroll the tab bar
                    winio.drag(rr[0] + int(Wr * 0.65), rr[1] + int(Hr * 0.1), rr[0] + int(Wr * 0.35), rr[1] + int(Hr * 0.1))
                    sleep(0.6)
                else:
                    blank += 1  # screen still changing - look again
                    if blank > 10:
                        return False
                    time.sleep(0.3)
        return False

    def search_tap():
        """In-game Events > Zombie Invasion > Search, then tap the zombie it jumped to.
        Returns True (tapped), 'retry' (loop again) or 'stop'."""
        r_st = ensure_stamina()
        if r_st == "waited":
            return "waited"
        found_z = invasion_search()
        if not found_z:
            log("Couldn't reach Events > Zombie Invasion > Search")
            get_to_map("couldn't reach Events > Zombie Invasion > Search")
            # Goldies only: do not fall back to world-map Search, which attacks regular zombies.
            log("Zombie Invasion search unavailable - waiting to retry for Goldies, not attacking regular zombies")
            return "retry"
        if found_z is not True:  # seconds until the next wave
            log(f"No goldies left this wave - waiting {found_z // 60}m{found_z % 60:02d}s for the next wave")
            stats.wait("search wave", found_z)
            sleep(found_z)
            last_ok[0] = time.time()
            return "waited"
        log("Searched -> nearest Invading Zombie")
        try:  # keep the last 40 search views to tune "someone else is already marching there"
            _im = shot()[1]
            os.makedirs(os.path.join(HERE, "shots", "search"), exist_ok=True)
            _n = time.strftime("%H%M%S")
            cv2.imwrite(os.path.join(HERE, "shots", "search", f"s{_n}.jpg"), cv2.resize(_im, (1000, int(_im.shape[0] * 1000 / _im.shape[1]))), [cv2.IMWRITE_JPEG_QUALITY, 70])
        except Exception:
            pass
        sleep(0.8)
        if attack_tpls and match(shot()[1], attack_tpls, cfg["threshold"], scales, 1):
            return True  # current game UI: Search opens the Goldie's popup with Attack right away
        # older UI: Search lands on a reward preview; tap the centered zombie to open March/deploy
        rr2 = winio.client_rect(hwnd)
        Wr2, Hr2 = rr2[2] - rr2[0], rr2[3] - rr2[1]
        tx, ty = cfg.get("after_tap_target", [0.5, 0.655])
        winio.click(rr2[0] + int(Wr2 * tx), rr2[1] + int(Hr2 * ty))
        sleep(cfg["after_tap_wait"])
        return True

    map_search_tpl = load_templates("map_search")

    def world_zombie_search():
        """When Events has no Zombie Invasion tab, use the world-map Search > Zombies panel.
        That jumps to a normal zombie and opens its Attack popup. Does not spend gems."""
        if not map_search_tpl:
            return False
        leave_base_interior("before world-map zombie search")
        rr, im = shot()
        # Events left open hides the world-map search icon.
        if back_arrow and match(im, back_arrow, cfg["threshold"], scales, 1) and not match(im, map_search_tpl, 0.8, [1.0], 1):
            hh = match(im, back_arrow, cfg["threshold"], scales, 1)
            winio.click(rr[0] + hh[0][1], rr[1] + hh[0][2])
            sleep(1.1)
            rr, im = shot()
        hh = match(im, map_search_tpl, 0.8, [1.0], 1)
        if not hh:
            log("  world-map search icon not found")
            return False
        winio.click(rr[0] + hh[0][1], rr[1] + hh[0][2])
        sleep(1.4)
        rr, im = shot()
        toks = ocr_tokens(im)
        zombies = [t for t in toks if t[2].strip().lower() == "zombies"]
        if zombies:
            winio.click(rr[0] + int(zombies[0][0]), rr[1] + int(zombies[0][1]))
            sleep(0.8)
            rr, im = shot()
            toks = ocr_tokens(im)
        searches = [t for t in toks if t[2].strip().lower() == "search"]
        if not searches:
            log("  world-map Search button not found")
            return False
        btn = max(searches, key=lambda t: t[1])
        winio.click(rr[0] + int(btn[0]), rr[1] + int(btn[1]))
        sleep(2.2)
        rr, im = shot()
        if attack_tpls and match(im, attack_tpls, cfg["threshold"], scales, 1):
            log("World-map Search -> zombie popup with Attack")
            return True
        log("  world-map zombie search did not open Attack")
        return False

    attack_tpls = load_templates("attack")
    fsteps = ([("attack", attack_tpls)] if attack_tpls and not any(n == "attack" for n, _ in steps) else []) + steps
    find_near, find_far = zombies, far
    strategy_order = {"auto": cfg.get("strategy_order", ["find", "search", "ring"]), "find": ["find", "search"],
                      "nearest": ["nearest", "search"], "search": ["search"], "ring": ["ring"]}[mode]
    log(f"Strategy: {mode} -> {' then '.join(strategy_order)}")
    map_tpls = load_templates("map_") + events_icon
    queue_re = re.compile(r"March\s*Queues?\D*(\d)\s*/\s*(\d)", re.I)

    def classify(im):
        """Name the screen: map / popup / march / events / dialog / other_device / unknown."""
        th = cfg["threshold"]
        if other_dev and match(im, other_dev, th, [1.0], 1):
            return "other_device"
        if match(im, steps[-1][1], th, scales, 1) or (get_stam and match(im, get_stam, th, [1.0], 1)):
            return "march"
        if attack_tpls and match(im, attack_tpls, th, scales, 1):
            return "popup"
        if (inv_search and match(im, inv_search, th, [1.0], 1)) or (inv_tab and match(im, inv_tab, th, [1.0], 1)):
            return "events"
        if map_tpls and match(im, map_tpls, th, [1.0], 1):
            return "map"
        if (close_x and match(im, close_x, th, scales, 1)) or (back_arrow and match(im, back_arrow, th, scales, 1)):
            return "dialog"
        return "unknown"

    RECONNECT = re.compile(r"reconnect|retry|try again|network|connection|disconnected", re.I)

    def get_to_map(why):
        """From any screen back to the plain map: close/back buttons, reconnect, Escape (+ cancel the quit prompt),
        then the self-healer. True when the map is showing."""
        stats.state("recovering", why)
        stats.row("recover", "", "", stam[0], stam[0], why)
        reconnect_tries = 0
        for i in range(12):
            check_stop()
            # Re-place and raise the game before heal clicks, so a chat window on top
            # cannot hide the Events/Base HUD and make this look like an unknown screen.
            try:
                place.ensure_placed(hwnd, cfg, log=log if i == 0 else None)
            except Exception:
                pass
            rr, im = shot()
            st = classify(im)
            if st == "map":
                if i:
                    log(f"  back on the map after {i} step(s)")
                return True
            if st == "other_device":
                raise StopBot("account active on another device")
            if st == "unknown":
                # A profile or tile popup hides the HUD; a safe empty-map tap is better than Escape
                # (Escape on the plain map opens the quit prompt).
                try:
                    if place.dismiss_popups(hwnd, cfg, log=log, taps=1):
                        log("  back on the map after dismissing a leftover popup")
                        return True
                    rr, im = shot()
                    st = classify(im)
                    if st == "map":
                        log("  back on the map after dismissing a leftover popup")
                        return True
                except Exception:
                    pass
            log(f"  screen: {st} ({why}) - step {i + 1}")
            hits = []
            for tpl in (back_arrow, close_x):
                if tpl:
                    hits = match(im, tpl, cfg["threshold"], scales, 1)
                    if hits:
                        break
            if hits:
                winio.click(rr[0] + hits[0][1], rr[1] + hits[0][2])
                sleep(1.0)
                continue
            toks = ocr_tokens(im)
            text = " ".join(t[2] for t in toks)
            if RECONNECT.search(text):
                btn = [t for t in toks if re.fullmatch(r"(reconnect|retry|try again|confirm|ok)", t[2].strip(), re.I)]
                if btn:
                    reconnect_tries += 1
                    wait = 5 * min(reconnect_tries, 4)  # 5, 10, 15, 20s backoff, at least 3 tries
                    log(f"  connection dialog -> '{btn[0][2]}' (try {reconnect_tries}, wait {wait}s)")
                    winio.click(rr[0] + int(btn[0][0]), rr[1] + int(btn[0][1]))
                    sleep(wait)
                    continue
            if winio.press_escape():
                sleep(1.0)
                rr, im2 = shot()
                if re.search(r"quit|exit the game|leave the game", " ".join(t[2] for t in ocr_tokens(im2)), re.I):
                    log("  Escape opened the quit prompt - cancelling it")
                    heal("quit prompt after Escape")
                continue
        stats.add("heals")
        return heal(why)


    chest_last = [None]
    chest_errors = set()
    chore_last = [0.0]

    def do_scheduled_chores(queues_busy):
        """Schedule-aware chests; other chores keep their own interval."""
        now = time.time()
        decision = event_schedule.chest_decision(cfg, queues_busy, now, chest_last[0])
        if decision.get("error") and decision["reason"] not in chest_errors:
            chest_errors.add(decision["reason"])
            log("Chores: " + decision["reason"])
        do_chests = decision["action"] == "collect"
        other_cfg = dict(cfg)
        other_cfg["collect_event_chests"] = False
        do_other = (chores.should_run_chores(other_cfg, queues_busy)
                    and now - chore_last[0] >= float(cfg.get("chores_interval_seconds", 180)))
        if not do_chests and not do_other:
            return
        if do_chests:
            chest_last[0] = now
        if do_other:
            chore_last[0] = now

        check_stop()
        captured = [event_schedule.snapshot(time.time())["slot_start"]]
        rr, im = shot()
        tokens = ocr_tokens(im)

        def blocked(toks):
            return bool(re.search(r"active on a different device", " ".join(str(t[2]) for t in toks), re.I))

        if blocked(tokens):
            log("Chores skipped: account is active on a different device")
            return

        clicked = 0

        def capture():
            captured[0] = event_schedule.snapshot(time.time())["slot_start"]
            rect_, image_ = shot()
            return rect_, image_, ocr_tokens(image_)

        def claim(actions):
            nonlocal clicked
            count = 0
            seen = set()
            for kind, tok in actions[:6]:
                key = (int(tok[0]), int(tok[1]))
                if key in seen or chores.BUY.search(str(tok[2])):
                    continue
                seen.add(key)
                check_stop()
                winio.click(rr[0] + int(tok[0]), rr[1] + int(tok[1]))
                clicked += 1
                count += 1
                sleep(0.6)
            return count

        if do_other:
            other_actions = chores.planned_actions(tokens, other_cfg)
            if claim(other_actions):
                rr, im, tokens = capture()
                if blocked(tokens):
                    log("Chores skipped: account is active on a different device")
                    return

        opened_events = False
        stop_clicks = False

        def claim_chests():
            nonlocal rr, im, tokens, stop_clicks, clicked
            if blocked(tokens):
                stop_clicks = True
                log("Chores skipped: account is active on a different device")
                return
            captured_slot = captured[0]
            window = event_schedule.chest_decision(cfg, queues_busy, time.time())
            if window["action"] != "collect":
                return
            seen = set()
            first_count = 0
            # A second look can find daily chests revealed by claiming phase chests.
            for attempt in range(2):
                actions = [a for a in chores.planned_actions(tokens, cfg) if a[0] == "event_chest"]
                count = 0
                for _, tok in actions[:6]:
                    key = (int(tok[0]), int(tok[1]))
                    if key in seen or chores.BUY.search(str(tok[2])):
                        continue
                    check_stop()
                    if event_schedule.snapshot(time.time())["slot_start"] != captured_slot:
                        log("Chores: chest check stopped because the Arms Race slot changed")
                        chest_last[0] = None
                        return
                    seen.add(key)
                    winio.click(rr[0] + int(tok[0]), rr[1] + int(tok[1]))
                    clicked += 1
                    count += 1
                    sleep(0.6)
                first_count += count
                if not count:
                    break
                rr, im, tokens = capture()
                if blocked(tokens):
                    stop_clicks = True
                    log("Chores skipped: account is active on a different device")
                    return
                if event_schedule.snapshot(time.time())["slot_start"] != captured_slot:
                    chest_last[0] = None
                    break
            return first_count

        if do_chests:
            # Recheck timing after any other chores.
            decision = event_schedule.chest_decision(cfg, queues_busy, time.time())
            if decision["action"] == "collect":
                s = event_schedule.snapshot(time.time())
                log("Chores: scheduled chest check ({}); server {}; local {}".format(
                    decision["reason"], s["server"].strftime("%Y-%m-%d %H:%M:%S %z"),
                    s["local"].strftime("%Y-%m-%d %H:%M:%S %Z")))
                hh = match(im, events_icon, cfg["threshold"], scales, 1) if events_icon else None
                if hh:
                    check_stop()
                    opened_events = True
                    winio.click(rr[0] + hh[0][1], rr[1] + hh[0][2])
                    sleep(1.2)
                    rr, im, tokens = capture()

                if blocked(tokens):
                    log("Chores skipped: account is active on a different device")
                    return

                if opened_events:
                    visited = False
                    for name in ("arms_race", "vs"):
                        if name == "arms_race" and not cfg.get("collect_arms_race_chests", True):
                            continue
                        if name == "vs" and not cfg.get("collect_vs_chests", True):
                            continue
                        if stop_clicks:
                            break
                        current = event_schedule.chest_decision(cfg, queues_busy, time.time())
                        if current["action"] != "collect":
                            chest_last[0] = None
                            break
                        tab = next((tok for event, tok in chores.chests.event_tabs(tokens)
                                    if event == name and not chores.BUY.search(str(tok[2]))), None)
                        if tab is None:
                            continue
                        check_stop()
                        winio.click(rr[0] + int(tab[0]), rr[1] + int(tab[1]))
                        sleep(1.0)
                        rr, im, tokens = capture()
                        visited = True
                        claim_chests()
                    if not visited and not stop_clicks:
                        claim_chests()
                else:
                    claim_chests()
            else:
                chest_last[0] = None

        if stop_clicks:
            return
        if back_arrow and opened_events:
            check_stop()
            rr, im = shot()
            back = match(im, back_arrow, cfg["threshold"], scales, 1)
            if back:
                winio.click(rr[0] + back[0][1], rr[1] + back[0][2])
                sleep(0.8)
        if clicked:
            log(f"Chores: clicked {clicked} safe visible action(s)")
        else:
            log("Chores: nothing safe and visible to do")

    def do_mundane_chores(queues_busy):
        """Optional chores, only while marches are busy. Clicks only safe visible buttons."""
        if (cfg.get("collect_event_chests", False) and cfg.get("chest_schedule_enabled", True)
                and (cfg.get("collect_arms_race_chests", True) or cfg.get("collect_vs_chests", True))):
            if not chores.should_run_chores(cfg, queues_busy):
                return
            return do_scheduled_chores(queues_busy)
        if not chores.should_run_chores(cfg, queues_busy):
            return
        if time.time() - chore_last[0] < float(cfg.get("chores_interval_seconds", 180)):
            return
        chore_last[0] = time.time()
        rr, im = shot()
        tokens = ocr_tokens(im)
        text = " ".join(t[2] for t in tokens)
        if re.search(r"active on a different device", text, re.I):
            log("Chores skipped: account is active on a different device")
            return
        actions = chores.planned_actions(tokens, cfg)
        opened_events = False
        if not actions and cfg.get("collect_event_chests", False) and events_icon:
            hh = match(im, events_icon, cfg["threshold"], scales, 1)
            if hh:
                opened_events = True
                winio.click(rr[0] + hh[0][1], rr[1] + hh[0][2])
                sleep(1.2)
                rr, im = shot()
                tokens = ocr_tokens(im)
                for name, tok in chores.chests.event_tabs(tokens):
                    if name == "arms_race" and not cfg.get("collect_arms_race_chests", True):
                        continue
                    if name == "vs" and not cfg.get("collect_vs_chests", True):
                        continue
                    winio.click(rr[0] + int(tok[0]), rr[1] + int(tok[1]))
                    sleep(1.0)
                    rr, im = shot()
                    tokens = ocr_tokens(im)
                    actions = chores.planned_actions(tokens, cfg)
                    break
        clicked = 0
        for kind, tok in actions[:6]:
            if chores.BUY.search(str(tok[2])):
                continue
            winio.click(rr[0] + int(tok[0]), rr[1] + int(tok[1]))
            clicked += 1
            sleep(0.6)
        if back_arrow:
            rr, im = shot()
            back = match(im, back_arrow, cfg["threshold"], scales, 1)
            if back and opened_events:
                winio.click(rr[0] + back[0][1], rr[1] + back[0][2])
                sleep(0.8)
        if clicked:
            log(f"Chores: clicked {clicked} safe visible action(s)")
        else:
            log("Chores: nothing safe and visible to do")

    qlast = [None, None, 0.0]  # busy, total, time of the last attack

    def read_queues(im):
        """(busy, total) from the 'March Queues 2/4' panel when it is showing, else None."""
        Hs, Ws = im.shape[:2]
        try:
            txt = " ".join(t[2] for t in ocr_tokens(im, (0, int(0.15 * Hs), int(0.16 * Ws), int(0.26 * Hs))))
        except Exception:
            return None
        m = queue_re.search(txt)
        return (int(m.group(1)), int(m.group(2))) if m and 0 < int(m.group(2)) <= 8 else None

    def queue_free_in(im):
        """Seconds until the first squad timer in the March Queues panel runs out (+2), between 3 and queue_wait."""
        Hs, Ws = im.shape[:2]
        try:
            txt = " ".join(t[2] for t in ocr_tokens(im, (0, int(0.15 * Hs), int(0.16 * Ws), int(0.5 * Hs))))
        except Exception:
            txt = ""
        ts = [int(h) * 3600 + int(m) * 60 + int(s_) for h, m, s_ in re.findall(r"(\d{2}):(\d{2}):(\d{2})", txt)]
        qmax = int(cfg["queue_wait"])
        return max(3, min(qmax, min(ts) + 2)) if ts else qmax

    def recent_skips(key):
        now = time.time()
        skip[:] = [e for e in skip if now - e[3] < cfg.get("skip_seconds", 150)]
        return [(e[1], e[2]) for e in skip if e[0] == key]

    def ring_scan():
        """Old zoom-out scan around the base. Returns (k, x, y) of the tapped Goldie, or None."""
        for k, (fx, fy) in enumerate(cfg.get("search_ring", [[0, 0]])):
            check_stop()
            go_base_zoomed_out()
            if fx or fy:
                rr = winio.client_rect(hwnd)
                Wr, Hr = rr[2] - rr[0], rr[3] - rr[1]
                cx, cy = rr[0] + Wr // 2, rr[1] + int(Hr * 0.45)
                winio.drag(cx + int(fx * Wr * 0.3), cy + int(fy * Hr * 0.3), cx - int(fx * Wr * 0.3), cy - int(fy * Hr * 0.3))
                sleep(cfg["after_pan_wait"])
            rect, im = shot()
            ranked = finder.find(im, {**cfg, "zombie_threshold": zth}, skip=recent_skips(k),
                                 near=find_near, far=find_far, use_vlm=(True if args.vlm else None), log=log)
            log(f"  [ring] area {k} ({fx},{fy}): {len(ranked)} goldie(s)")
            if ranked:
                b = ranked[0]
                winio.click(rect[0] + b["x"], rect[1] + b["y"])
                sleep(cfg["after_tap_wait"])
                return k, b["x"], b["y"]
        return None

    search_fails = [0]
    find_fails = [0]
    find_off_until = [0.0]
    crash_n = [0]
    hung_since = [None]
    last_ok = [time.time()]  # watchdog: last attack / wave wait
    try:
        while attacks < max_attacks:
            check_stop()
            try:
                try:
                    place.ensure_placed(hwnd, cfg, log=None)
                except Exception:
                    pass
                if winio.is_hung(hwnd):
                    hung_since[0] = hung_since[0] or time.time()
                    if time.time() - hung_since[0] > cfg.get("hung_restart_seconds", 90):
                        open(os.path.join(HERE, "RESTART_GAME"), "w").close()
                        raise StopBot("game window is not responding - asking the runner to restart the game")
                    sleep(5)
                    continue
                hung_since[0] = None
                if time.time() - last_ok[0] > cfg.get("no_progress_heal", 1200):
                    last_ok[0] = time.time()
                    get_to_map("no attack for a long time")
                rect, screen = shot()
                ox, oy = rect[0], rect[1]
                H, W = screen.shape[:2]
                if ctypes.windll.user32.GetForegroundWindow() != hwnd:  # something came in front of the game
                    winio.focus(hwnd)
                    rect, screen = shot()
                    ox, oy = rect[0], rect[1]
                if other_dev and match(screen, other_dev, cfg["threshold"], [1.0], 1):
                    cf = match(screen, confirm_red, cfg["threshold"], [1.0], 1)
                    if cf:  # you are playing elsewhere: the game's own Confirm closes it
                        winio.click(ox + cf[0][1], oy + cf[0][2])
                    raise StopBot("account active on another device")
                if stop_tpls and match(screen, stop_tpls, cfg["threshold"], scales, 1):
                    cost = int(cfg.get("attack_cost", 10))
                    if (stam[0] or 0) >= cost:
                        log("Stop screen template matched, but stamina remains - recovering instead of ending")
                        get_to_map("false stop screen")
                        continue
                    if not cfg.get("stop_when_out_of_stamina"):
                        wait_for_stamina("stop screen (out of stamina)")
                        continue
                    log("Stop screen seen (e.g. out of stamina). Ending.")
                    break
                popup_open = bool(match(screen, steps[0][1], cfg["threshold"], scales, 1))
                march_open = bool(match(screen, steps[-1][1], cfg["threshold"], scales, 1)) or bool(
                    get_stam and match(screen, get_stam, cfg["threshold"], [1.0], 1))
                todo = steps[-1:] if march_open else steps  # March screen already open: only the last step is left
                popup_open = popup_open or march_open
                if mode != "search" and not popup_open and attack_tpls and match(screen, attack_tpls, cfg["threshold"], scales, 1):
                    popup_open, todo = True, fsteps  # a Goldie's popup (with Attack) is already open
                if not popup_open:
                    if args.dry:
                        ranked = finder.find(screen, cfg, near=find_near, far=find_far, use_vlm=None, log=log)
                        finder.annotate(screen, ranked, os.path.join(HERE, "debug.png"))
                        log(f"DRY: {len(ranked)} goldie(s) in view. Best one is green in debug.png. Nothing clicked.")
                        return
                    st = classify(screen)
                    if st != "map":
                        if not get_to_map(f"unexpected screen ({st})"):
                            continue
                        rect, screen = shot()
                        ox, oy = rect[0], rect[1]
                    q = read_queues(screen)
                    q = finder.queues_full_despite_lag(q, qlast[0], qlast[1], qlast[2], time.time())
                    if q:
                        qlast[:] = [q[0], q[1], qlast[2]]
                    if q and q[0] >= q[1]:
                        qw = queue_free_in(screen)
                        log(f"All march queues busy ({q[0]}/{q[1]}) - waiting {qw}s")
                        do_mundane_chores(True)
                        stats.state("waiting for a free march queue")
                        stats.wait("queues", qw)
                        sleep(qw)
                        last_ok[0] = time.time()
                        continue
                    r = ensure_stamina()
                    if r == "waited":
                        continue
                    stats.state("looking for Goldies")
                    leave_base_interior("before looking for Goldies")
                    k, x, y, used, t0 = -1, -999, -999, None, time.time()
                    for strat in strategy_order:
                        check_stop()
                        if strat in ("find", "nearest") and time.time() < find_off_until[0]:
                            continue  # find keeps tapping non-Goldies right now: in-game Search is the reliable path
                        S = stats.strat(strat)
                        S["tries"] += 1
                        if strat in ("find", "nearest"):
                            rect, screen = shot()
                            ox, oy = rect[0], rect[1]
                            # look around the BASE: those Goldies are the shortest march, and march time is what limits
                            # how fast queues come free. The base view is always the same, so remembered spots stay valid.
                            hb = match(screen, home, cfg["threshold"], [1.0], 1) if (home and cfg.get("look_from_base", True)) else []
                            if hb:
                                winio.click(ox + hb[0][1], oy + hb[0][2])
                                sleep(cfg.get("home_wait", 2.0))
                                at_base[0] = True
                                now_ = time.time()
                                base_skips[:] = [e for e in base_skips if now_ - e[2] < cfg.get("skip_seconds", 240)]
                                skip[:] = ([e for e in skip if e[0] != -3] + [(-3, bx_, by_, bt_) for bx_, by_, bt_ in base_skips]
                                           + [(-3, bx_, by_, now_) for bx_, by_ in bad_base])
                                rect, screen = shot()
                                ox, oy = rect[0], rect[1]
                            last_find[0] = screen
                            ranked = finder.find(screen, {**cfg, "find_rank": "nearest" if strat == "nearest" else cfg.get("find_rank", "cluster")},
                                                 skip=recent_skips(-3), near=find_near, far=find_far, use_vlm=None, log=log)
                            log(f"  [{strat}] view: {len(ranked)} goldie(s)")
                            if ranked:
                                best = ranked[0]
                                k, x, y = -3, best["x"], best["y"]
                                if at_base[0]:
                                    base_skips.append((x, y, time.time()))
                                log(f"  [{strat}] Goldie at ({x},{y}) group of {best['size']} -> tap")
                                winio.click(ox + x, oy + y)
                                sleep(cfg["after_tap_wait"])
                                used = strat
                        elif strat == "search":
                            rs = search_tap()
                            if rs == "stop":
                                log("Search could not continue - recovering and retrying (not stopping; stamina remains)")
                                get_to_map("search stopped")
                                used = "waited"
                                break
                            if rs == "waited":
                                used = "waited"
                            elif rs is True:
                                used = strat
                                search_fails[0] = 0
                            elif rs == "retry" and search_fails[0] < 2:
                                # Search could not open (game still loading, or a popup was on top). The recovery just ran:
                                # try Search again instead of blind-tapping something from the ring scan.
                                search_fails[0] += 1
                                log(f"  Search not ready - recovered, trying Search again ({search_fails[0]}/3)")
                                sleep(2)
                                used = "waited"
                                break
                            elif rs == "retry":
                                search_fails[0] = 0
                        elif strat == "ring":
                            rk = ring_scan()
                            if rk:
                                k, x, y = rk
                                used = strat
                        if used:
                            break
                    if used == "waited":
                        continue
                    if not used:
                        log(f"No Goldie found with {'/'.join(strategy_order)} - looking again in {cfg['nothing_wait']}s")
                        stats.wait("no goldies", cfg["nothing_wait"])
                        stats.row("search", "no", "/".join(strategy_order), stam[0], stam[0], "no Goldie found")
                        sleep(cfg["nothing_wait"])
                        get_to_map("after a failed search")
                        continue
                    S = stats.strat(used)
                    S["found"] += 1
                    todo = fsteps
                else:
                    log("Zombie popup already open -> attack")
                    k, x, y, used, t0 = -1, -999, -999, None, time.time()

                ok, failed_step = True, None
                for s, t in todo:
                    if s == cfg["click_steps"][-1] and idle_tpl is not None and not cfg.get("skip_squad_pick"):
                        good = None
                        for px, py in idle_squads():
                            winio.click(px, py)
                            sleep(0.5)
                            im = shot()[1]
                            if unlikely and match(im, unlikely, cfg["threshold"], [1.0], 1):
                                log("  squad says 'Unlikely to Win' - trying next")
                                continue
                            if cfg.get("ocr_power_check"):
                                pw = power_check(im)
                                if pw and pw[0] >= cfg.get("min_power_ratio", 1.5) * pw[1]:
                                    good = pw
                                    break
                                log(f"  squad too weak or unreadable {pw} - trying next")
                            else:
                                good = (1, 1)  # fast mode: not 'Unlikely to Win' = good enough
                                break
                        if not good:
                            log("  no idle squad strong enough - leaving March screen open, waiting for squads to return")
                            ok, failed_step = False, "squad"
                            break
                        if good != (1, 1):
                            log(f"  squad power {good[0]:,.0f} vs zombie {good[1]:,.0f}")
                    hit = None
                    deadline = time.time() + cfg["step_timeout"]
                    while time.time() < deadline:
                        check_stop()
                        rr, im = shot()
                        hh = match(im, t, cfg["threshold"], scales, 1)
                        if hh:
                            hit = (rr[0] + hh[0][1], rr[1] + hh[0][2], hh[0][0])
                            break
                        gs = get_stam and match(im, get_stam, cfg["threshold"], [1.0], 1)
                        if gs:  # out of stamina: March became 'Get Stamina' -> use items, then March comes back
                            if cfg.get("stamina_refill", True):
                                log("  'Get Stamina' shown - refilling from free items")
                                winio.click(rr[0] + gs[0][1], rr[1] + gs[0][2])
                                if refill_from_dialog():
                                    deadline = time.time() + cfg["step_timeout"]
                                    continue
                            log("  out of stamina - backing out, will wait for it to grow back")
                            stam[0] = 0
                            hit = "stamina"
                            break
                        time.sleep(0.4)
                    if hit == "stamina":
                        ok, failed_step = False, "stamina"
                        get_to_map("out of stamina")
                        break
                    if not hit:
                        # Retry failed taps at least 3 times with backoff before giving up on this Goldie.
                        retried = False
                        n_tries = 3 if (s != "attack" or used not in ("find", "nearest", "ring")) else 2
                        for attempt in range(1, n_tries):
                            wait = 1.5 * attempt
                            log(f"  '{s}' button not found (try {attempt}/3) - retry in {wait}s")
                            sleep(wait)
                            deadline = time.time() + cfg["step_timeout"]
                            while time.time() < deadline:
                                check_stop()
                                rr, im = shot()
                                hh = match(im, t, cfg["threshold"], scales, 1)
                                if hh:
                                    hit = (rr[0] + hh[0][1], rr[1] + hh[0][2], hh[0][0])
                                    retried = True
                                    log(f"  '{s}' button found on retry {attempt + 1}")
                                    break
                                time.sleep(0.4)
                            if hit:
                                break
                        if not hit:
                            if s == "march":
                                q_now = finder.queues_full_despite_lag(read_queues(shot()[1]), qlast[0], qlast[1], qlast[2], time.time())
                                if q_now and q_now[0] >= q_now[1]:
                                    log(f"  'march' button not shown because all march queues are busy ({q_now[0]}/{q_now[1]}) - waiting")
                                    ok, failed_step = False, "queues"
                                    back_out()
                                    break
                            log(f"  '{s}' button not found after {n_tries} tries")
                            ok, failed_step = False, s
                            if s != steps[0][0]:
                                back_out()
                            break
                        if retried and not hit:
                            ok, failed_step = False, s
                            break
                    if s == steps[-1][0]:
                        try:  # the March button shows the travel time (00:01:23): log it to compare strategies
                            rr_, im_ = shot()
                            bx, by = hit[0] - rr_[0], hit[1] - rr_[1]
                            tt = " ".join(t[2] for t in ocr_tokens(im_, (max(0, bx - 90), by, bx + 90, by + 45)))
                            mt = re.search(r"(\d{2}):(\d{2}):(\d{2})", tt)
                            if mt and int(mt.group(1)) * 3600 + int(mt.group(2)) * 60 + int(mt.group(3)) <= 7200:
                                secs = int(mt.group(1)) * 3600 + int(mt.group(2)) * 60 + int(mt.group(3))
                                stats.d["march_seconds"].append(secs)
                                if used:
                                    stats.strat(used).setdefault("march", []).append(secs)
                                log(f"  march time {secs}s")
                        except Exception:
                            pass
                    winio.click(hit[0], hit[1])
                    log(f"  clicked '{s}' ({hit[2]:.2f})")
                    sleep(cfg["after_step_wait"])

                if ok:
                    attacks += 1
                    search_fails[0] = 0
                    crash_n[0] = 0
                    if used in ("find", "nearest"):
                        find_fails[0] = 0
                    be, bm = cfg.get("break_every", 0), cfg.get("break_minutes", 0)
                    if be and bm and attacks % be == 0:
                        log(f"Break after {attacks} attacks: {bm} min")
                        sleep(bm * 60 * random.uniform(0.8, 1.2))
                        last_ok[0] = time.time()
                    if stam[0] is not None:
                        stam[0] -= 10
                    if qlast[0] is not None:
                        qlast[0] += 1
                    qlast[2] = time.time()
                    fails = squad_waits = 0
                    refills[1] = 0
                    last_ok[0] = time.time()
                    # after March the camera centres on the Goldie just attacked: move the remembered spots along with the
                    # camera, and don't send a second squad to the one now in the middle
                    amc = cfg.get("after_march_center", [0.5, 0.49])
                    cxs, cys = int(W * amc[0]), int(H * amc[1])
                    if k == -3 and x > -900:
                        dx, dy = cxs - x, cys - y
                        skip[:] = [(e[0], e[1] + dx, e[2] + dy, e[3]) if e[0] == -3 else e for e in skip]
                    else:
                        skip[:] = [e for e in skip if e[0] != -3]
                    skip.append((-3, cxs, cys, time.time()))
                    at_base[0] = False
                    if used and used in stats.d["strategies"]:
                        S = stats.strat(used)
                        S["attacks"] += 1
                        S["seconds"] = round(S["seconds"] + time.time() - t0, 1)
                    stats.d["attacks"] = attacks
                    stats.d["stamina_used"] = attacks * int(cfg.get("attack_cost", 10))
                    stats.state("running", f"attack #{attacks} via {used or 'open popup'}")
                    stats.row("attack", "yes", used or "open popup", None if stam[0] is None else stam[0] + 10, stam[0],
                              f"#{attacks} in {time.time() - t0:.1f}s")
                    log(f"Attack #{attacks} sent ({used or 'open popup'}, {time.time() - t0:.1f}s). Waiting {cfg['after_march_wait']}s")
                    sleep(cfg["after_march_wait"])
                elif failed_step == "squad":  # not a failure: just wait for a strong squad to come home
                    squad_waits += 1
                    if squad_waits * cfg["busy_wait"] > cfg.get("max_squad_wait", 900):
                        log("No strong squad came home in time")
                        squad_waits = 0
                        heal("waited too long on the March screen")
                        continue
                    log(f"  waiting {cfg['busy_wait']}s for a squad to come home")
                    sleep(cfg["busy_wait"])
                elif failed_step == "stamina":
                    continue
                elif failed_step == "queues":
                    qw = int(cfg.get("queue_wait", 20))
                    log(f"All march queues busy - waiting {qw}s")
                    stats.state("waiting for a free march queue")
                    stats.wait("queues", qw)
                    sleep(qw)
                    continue
                else:
                    fails += 1
                    if used and used in stats.d["strategies"]:
                        stats.strat(used)["fails"] += 1
                    if used in ("find", "nearest") and failed_step == "attack":
                        find_fails[0] += 1
                        if find_fails[0] >= 2:
                            find_fails[0] = 0
                            find_off_until[0] = time.time() + 1200
                            log("  Find tapped things that were not Goldies twice - using the in-game Search only for 20 min")
                    stats.save()
                    stats.row("failed", "maybe", used or "open popup", stam[0], stam[0], f"'{failed_step}' not found - skipped that spot")
                    if k == -3 and at_base[0] and failed_step == "attack":
                        # tapped something that isn't a Goldie (e.g. a golden player base): never tap that spot of the
                        # base view again this session, and keep the picture so the finder can be tuned
                        bad_base.append((x, y))
                        try:
                            os.makedirs(os.path.join(HERE, "shots", "miss"), exist_ok=True)
                            cv2.imwrite(os.path.join(HERE, "shots", "miss", time.strftime("m%m%d_%H%M%S") + f"_{x}_{y}.png"), last_find[0])
                        except Exception:
                            pass
                    get_to_map(f"'{failed_step}' step failed")
                    if fails >= cfg["max_fails"]:
                        log(f"{fails} failures in a row")
                        fails = 0
                        heal("too many failures in a row")
                    if False:
                        pass
                    else:
                        skip.append((k, x, y, time.time()))
            except (winio.NotGameWindow, winio.InputStopped) as e:
                if stopctl.should_stop() or isinstance(e, winio.InputStopped) and stopctl.should_stop():
                    raise StopBot(stopctl.reason())
                if not ctypes.windll.user32.IsWindow(hwnd):
                    raise StopBot("game window closed - the runner will start Last War again")
                log(f"Click blocked: {e} - recovering and retrying (not stopping; stamina remains)")
                try:
                    get_to_map(str(e))
                except StopBot:
                    raise
                except Exception as rec_e:
                    log(f"  recover after blocked click failed: {rec_e}")
                sleep(2)
                continue
            except (StopBot, stopctl.StopRequested):
                raise
            except Exception as e:
                import traceback
                crash_n[0] += 1
                log(f"Unexpected error #{crash_n[0]} (recovering): {e!r}")
                for _ln in traceback.format_exc().rstrip().splitlines()[-6:]:
                    log("    " + _ln)
                if not ctypes.windll.user32.IsWindow(hwnd):
                    raise StopBot("game window closed - the runner will start Last War again")
                if "empty" in str(e).lower() or "screenshot" in str(e).lower():
                    log("  empty screenshot while the game window is still open - retrying without restarting the game")
                if crash_n[0] >= 6:
                    raise StopBot(f"too many unexpected errors in a row ({e!r}) - the runner will restart the bot")
                sleep(min(5 * crash_n[0], 30))
                try:
                    get_to_map("after an unexpected error")
                except (StopBot, stopctl.StopRequested):
                    raise
                except Exception:
                    pass
                continue
    except stopctl.StopRequested as e:
        log(f"Stopped: {e}")
        stats.d["exit_reason"] = str(e)
    except StopBot as e:
        log(f"Stopped: {e}")
        stats.d["exit_reason"] = str(e)
    except winio.NotGameWindow as e:
        log(f"Click blocked at shutdown edge: {e}")
        stats.d["exit_reason"] = f"click blocked: {e}"
    except KeyboardInterrupt:
        log("Stopped: Ctrl+C")
        stats.d["exit_reason"] = "Ctrl+C"
    else:
        stats.d["exit_reason"] = "done"
    log(f"Finished. Attacks sent: {attacks}, stamina items used: {refills[0] if 'refills' in dir() else 0}")
    try:
        stats.d["attacks"] = attacks
        stats.state("stopped")
    except Exception:
        pass


if __name__ == "__main__":
    main()
