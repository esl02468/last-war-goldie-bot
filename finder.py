"""Find Goldies: locate gold zombies on a map screenshot by itself (no mouse, no game needed).

Used by bot.py (Find Goldies mode) and runnable on its own on saved screenshots:

    python finder.py screenshot.png [more.png ...] [--out folder] [--vlm]

It writes <name>_found.png next to the screenshot (or into --out) with every Goldie circled,
the clusters outlined, and the one the bot would tap marked in green. Nothing is clicked.

How it finds them
  1. Template matching at many sizes (so it still works when you zoom the map in or out) with
     templates/gold_zombie*.png (close-up) and templates/goldie_far*.png (zoomed out).
  2. A colour check: a real Goldie has gold coins / gold crowns around it, a random match does not.
  3. Optional: a local vision model (Ollama qwen2.5vl) adds extra guesses when templates find nothing.
  4. Nearby hits are grouped into clusters. The best target is the biggest cluster, then the closest
     to the middle of the screen (or just the closest, see "find_rank" in config.json).
"""
import argparse
import base64
import json
import math
import os
import re
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "templates")

DEFAULTS = {
    "find_scales": [0.6, 0.7, 0.8, 0.9, 1.0, 1.15, 1.3, 1.5],
    "zombie_threshold": 0.85,
    "find_threshold": 0.72,        # a bit looser than the button threshold: the map is busy, the colour check weeds out junk
    "find_min_gold": 0.03,         # share of gold/orange pixels around a hit (0 = skip colour check)
    "find_cluster_frac": 0.12,     # hits closer than this share of the screen width belong to one cluster
    "find_rank": "cluster",        # "cluster" = biggest group first, "nearest" = closest to the screen centre
    "find_use_vlm": False,         # ask Ollama when templates find nothing
    "find_color": True,            # gold-coin colour finder (works at any window size)
    "find_color_only": True,       # drop template-only hits unless they score >= find_template_alone
    "find_template_alone": 0.9,
    "find_vlm_confirm": False,     # ask Ollama "is this really a Goldie?" before tapping (slow)
    "find_small_threshold": 0.9,   # tiny templates (level badge) must match this well...
    "find_small_min_gold": 0.08,   # ...and have this much gold around them...
    "find_need_body": True,        # ...and never count on their own (a badge alone is often a mine)
    "ignore_rects": [],
    "vlm_model": "qwen2.5vl:7b",
    "ollama_url": "http://127.0.0.1:11434",
}


def load_templates(prefix, folder=TPL):
    out = []
    if os.path.isdir(folder):
        for n in sorted(os.listdir(folder)):
            if n.lower().startswith(prefix.lower()) and n.lower().endswith(".png"):
                img = cv2.imread(os.path.join(folder, n))
                if img is not None:
                    out.append((n, img))
    return out


def load_cfg(path=None):
    cfg = dict(DEFAULTS)
    # same as the bot: the example file gives every setting, your config.json overrides some of them
    for p in ([path] if path else [os.path.join(HERE, "config.example.json"), os.path.join(HERE, "config.json")]):
        if p and os.path.exists(p):
            with open(p, encoding="utf-8-sig") as f:
                cfg.update(json.load(f))
    return cfg


def gold_share(screen, cx, cy, w, h):
    """Share of gold / orange pixels in a box around a hit (coins, crowns, chests)."""
    H, W = screen.shape[:2]
    x1, y1 = max(0, int(cx - w * 1.2)), max(0, int(cy - h * 1.2))
    x2, y2 = min(W, int(cx + w * 1.2)), min(H, int(cy + h * 1.2))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    hsv = cv2.cvtColor(screen[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (8, 130, 150), (28, 255, 255))
    return float(np.count_nonzero(m)) / m.size


def _template_hits(gray, name, tpl, scales, thr, kind):
    tg = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
    out = []
    for s in scales:
        t = cv2.resize(tg, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        h, w = t.shape
        if h > gray.shape[0] or w > gray.shape[1] or h < 14 or w < 14:
            continue
        res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= thr)
        for x, y in zip(xs, ys):
            out.append({"score": float(res[y, x]), "x": int(x + w // 2), "y": int(y + h // 2),
                        "w": int(w), "h": int(h), "src": f"{kind}:{name}"})
    return out


def _nms(hits):
    hits = sorted(hits, key=lambda r: -r["score"])
    kept = []
    for h in hits:
        if all(abs(h["x"] - k["x"]) > max(h["w"], k["w"]) * 0.6 or abs(h["y"] - k["y"]) > max(h["h"], k["h"]) * 0.6 for k in kept):
            kept.append(h)
    return kept


def in_ignored(x, y, W, H, rects):
    return any(a * W <= x <= c * W and b * H <= y <= e * H for a, b, c, e in rects)


def vlm_points(screen, cfg, log=print):
    """Ask the local vision model (Ollama) where the gold zombies are. Slow (30-90 s). Returns [(x, y)]."""
    import requests
    h, w = screen.shape[:2]
    k = 1008 / w
    small = cv2.resize(screen, (1008, int(h * k)))
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])
    prompt = (f"This is a {small.shape[1]}x{small.shape[0]} screenshot of a mobile strategy game world map. "
              "Find every group of GOLD / golden zombies (zombies wearing gold crowns next to treasure chests and gold coins, "
              "with a level badge). Not UI icons, not buildings. "
              'Reply ONLY with JSON: [{"bbox_2d":[x1,y1,x2,y2]}] in pixel coordinates of this image, or [] if none.')
    try:
        r = requests.post(cfg.get("ollama_url", DEFAULTS["ollama_url"]) + "/api/chat", timeout=300, json={
            "model": cfg.get("vlm_model", DEFAULTS["vlm_model"]), "stream": False, "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(buf).decode()]}]})
        text = r.json()["message"]["content"]
    except Exception as e:
        log(f"  vision model unavailable ({type(e).__name__}) - skipping it")
        return []
    pts = []
    for m in re.finditer(r"\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]", text):
        x1, y1, x2, y2 = map(int, m.groups())
        cx, cy = (x1 + x2) / 2 / k, (y1 + y2) / 2 / k
        if 0 <= cx < w and 0 <= cy < h:
            pts.append((int(cx), int(cy)))
    return pts


def color_hits(screen, cfg):
    """Goldie finder that doesn't need exact pictures: Goldies throw lots of small bright-gold coins and crowns around
    them, so look for spots with many separate bright gold bits. Gold mines (yellow on grey), lumber crates (dark
    orange) and solid UI icons don't pass. Works at any window size."""
    if image_empty(screen):
        return []
    H, W = screen.shape[:2]
    hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
    lo, hi = cfg.get("color_hsv_lo", [10, 170, 215]), cfg.get("color_hsv_hi", [24, 255, 255])
    m = cv2.inRange(hsv, tuple(lo), tuple(hi))
    for a, b, c, e in cfg.get("ignore_rects", []):
        m[int(b * H):int(e * H), int(a * W):int(c * W)] = 0
    k = max(3, int(W * cfg.get("color_join", 0.022)))
    d = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, lab, st, cen = cv2.connectedComponentsWithStats(d)
    white = cv2.inRange(hsv, (0, 0, 225), (180, 40, 255))
    out = []
    min_px = cfg.get("color_min_px", 0.00045) * W * H
    for i in range(1, n):
        x, y, w, h, _ = st[i]
        sub = m[y:y + h, x:x + w] * (lab[y:y + h, x:x + w] == i)
        px = int(np.count_nonzero(sub))
        parts = cv2.connectedComponents(sub)[0] - 1
        if px < min_px or parts < cfg.get("color_min_parts", 28) or w > W * 0.3 or h > H * 0.4:
            continue
        # gold mines (solid heaps of coins + orange crates) and golden player bases (one big gold roof) also make
        # gold bits; Goldies are sparse: little gold in the box, no single big gold piece, not much orange overall
        dens = px / float(w * h)
        big = cv2.connectedComponentsWithStats(sub)[2][1:, 4].max() / float(px)
        orange = float(np.count_nonzero(cv2.inRange(hsv[y:y + h, x:x + w], (5, 120, 120), (25, 255, 255)))) / (w * h)
        if (dens > cfg.get("color_max_gold", 0.075) or big > cfg.get("color_max_bigpart", 0.5)
                or orange > cfg.get("color_max_orange", 0.27)):
            continue
        cx, cy = int(cen[i][0]), int(cen[i][1])
        # tap the level badge (white hexagon in the middle of the group) if there is one, else the nearest gold bit
        wb = white[y:y + h, x:x + w]
        nb, lb, sb, cb = cv2.connectedComponentsWithStats(wb)
        cand = [j for j in range(1, nb) if 40 <= sb[j][4] <= 0.06 * w * h and sb[j][3] < sb[j][2] < 3.5 * sb[j][3]
                and abs(cb[j][0] + x - cx) < 0.3 * w and abs(cb[j][1] + y - cy) < 0.3 * h]
        if cand:
            j = min(cand, key=lambda j: (cb[j][0] + x - cx) ** 2 + (cb[j][1] + y - cy) ** 2)
            tx, ty = int(cb[j][0] + x), int(cb[j][1] + y)
        else:
            ys, xs = np.nonzero(sub)
            q = int(np.argmin((xs + x - cx) ** 2 + (ys + y - cy) ** 2))
            tx, ty = int(xs[q] + x), int(ys[q] + y)
        out.append({"score": min(1.0, 0.6 + parts / 120), "x": tx, "y": ty, "w": int(w), "h": int(h),
                    "src": "color", "gold": px / float(w * h), "parts": parts, "px": px, "small": False})
    if len(out) >= 2:  # Goldies standing close together merge into one blob: estimate how many by size
        ref = min(o["px"] for o in out)
        for o in out:
            o["n"] = max(1, int(round(o["px"] / ref)))
    return out


def detect(screen, cfg=None, near=None, far=None, use_vlm=None, log=print):
    """Return a list of detections [{x, y, w, h, score, src, gold}] for one screenshot (BGR array)."""
    cfg = {**DEFAULTS, **(cfg or {})}
    if image_empty(screen):
        return []
    near = load_templates("gold_zombie") if near is None else near
    far = load_templates("goldie_far") if far is None else far
    H, W = screen.shape[:2]
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    thr = min(cfg["find_threshold"], cfg["zombie_threshold"])
    scales = cfg["find_scales"]
    raw = []
    for n, t in near:
        raw += _template_hits(gray, n, t, scales, thr, "near")
    for n, t in far:
        raw += _template_hits(gray, n, t, scales, thr, "far")
    hits = []
    small_thr = cfg.get("find_small_threshold", 0.9)
    small_gold = cfg.get("find_small_min_gold", 0.08)
    for h in _nms(raw):
        small = h["w"] * h["h"] < cfg.get("find_small_area", 1200)
        h["small"] = small
        # tiny templates (the level badge) also match gold mines and camps: much stricter for them
        if small and (h["score"] < small_thr or gold_share(screen, h["x"], h["y"], h["w"], h["h"]) < small_gold):
            continue
        if in_ignored(h["x"], h["y"], W, H, cfg["ignore_rects"]):
            continue
        h["gold"] = gold_share(screen, h["x"], h["y"], h["w"], h["h"])
        if cfg["find_min_gold"] and h["gold"] < cfg["find_min_gold"]:
            continue
        hits.append(h)
    # The top HUD band (resources, buffs, power, chat/news banners) is UI chrome. A "goldie" there is a gold icon, or a
    # zombie half hidden behind the bar, and the tap would land on the HUD instead of the zombie.
    hud_y = cfg.get("hud_top_frac", 0.115) * H
    hits = [h for h in hits if h["y"] >= hud_y]
    if cfg.get("find_color", True):
        for c in color_hits(screen, cfg):  # a template hit on the same Goldie is merged into the colour hit
            hits = [h for h in hits if abs(h["x"] - c["x"]) > c["w"] * 0.6 or abs(h["y"] - c["y"]) > c["h"] * 0.6]
            hits.append(c)
        if cfg.get("find_color_only", True):  # template hits alone (no gold blob) are too unreliable on a busy map
            hits = [h for h in hits if h["src"] == "color" or h["score"] >= cfg.get("find_template_alone", 0.9)]
    if not hits and (cfg["find_use_vlm"] if use_vlm is None else use_vlm):
        log("  templates found nothing - asking the vision model")
        for x, y in vlm_points(screen, cfg, log):
            if not in_ignored(x, y, W, H, cfg["ignore_rects"]):
                hits.append({"x": x, "y": y, "w": 60, "h": 60, "score": 0.5, "src": "vlm",
                             "gold": gold_share(screen, x, y, 60, 60)})
    return [h for h in hits if h["y"] >= hud_y]


def cluster(hits, W, frac=0.12):
    """Group hits closer than frac*W to each other. Returns [[hit, ...], ...]."""
    radius = frac * W
    groups = []
    for h in hits:
        near = [g for g in groups if any(math.hypot(h["x"] - o["x"], h["y"] - o["y"]) <= radius for o in g)]
        merged = [h]
        for g in near:
            merged += g
            groups.remove(g)
        groups.append(merged)
    return groups


def rank(hits, W, H, cfg=None, skip=None):
    """Rank clusters best first. skip = [(x, y)] places already attacked. Returns list of dicts:
    {"x","y" (tap point), "size", "dist", "members", "score"}."""
    cfg = {**DEFAULTS, **(cfg or {})}
    skip = skip or []
    rad = cfg.get("skip_radius", 70)
    hits = [h for h in hits if all(abs(h["x"] - sx) > rad or abs(h["y"] - sy) > rad for sx, sy in skip)]
    out = []
    diag = math.hypot(W, H)
    for g in cluster(hits, W, cfg["find_cluster_frac"]):
        if cfg.get("find_need_body", True) and all(m.get("small") for m in g):
            continue  # only a level badge, no zombie body next to it: probably a mine or camp
        mx = sum(m["x"] for m in g) / len(g)
        my = sum(m["y"] for m in g) / len(g)
        for m in g:  # tiny templates (the level badge) also match mines and camps, so they count for less
            m["wt"] = 0.0 if m.get("small") else 1.0
        strong = [m for m in g if m["wt"] >= 1] or g
        tap = min(strong, key=lambda m: math.hypot(m["x"] - mx, m["y"] - my))  # a real hit nearest the middle of the group
        dist = math.hypot(tap["x"] - W / 2, tap["y"] - H / 2) / diag
        conf = max(m["score"] for m in g)
        size = max(1, sum(m.get("n", 1) for m in g if not m.get("small")))
        weight = sum(m["wt"] * m.get("n", 1) for m in g)
        score = (weight if cfg["find_rank"] == "cluster" else 0) + conf - dist
        out.append({"x": tap["x"], "y": tap["y"], "size": size, "dist": dist, "members": g, "score": score})
    out.sort(key=lambda c: -c["score"])
    return out


def vlm_confirm(screen, c, cfg, log=print):
    """Ask the local vision model whether a crop around the target really is a gold zombie. None = no answer."""
    import requests
    H, W = screen.shape[:2]
    r = 90
    crop = screen[max(0, c["y"] - r):min(H, c["y"] + r), max(0, c["x"] - r):min(W, c["x"] + r)]
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
    try:
        resp = requests.post(cfg.get("ollama_url", DEFAULTS["ollama_url"]) + "/api/chat", timeout=120, json={
            "model": cfg.get("vlm_model", DEFAULTS["vlm_model"]), "stream": False, "options": {"temperature": 0},
            "messages": [{"role": "user", "content": "Game map crop. Is there a group of zombies wearing gold crowns next to "
                          "gold treasure chests in the middle? Answer only YES or NO.",
                          "images": [base64.b64encode(buf).decode()]}]})
        a = resp.json()["message"]["content"].strip().upper()
    except Exception as e:
        log(f"  vision check unavailable ({type(e).__name__})")
        return None
    return a.startswith("YES")


def annotate(screen, ranked, path=None):
    img = screen.copy()
    for i, c in enumerate(ranked):
        best = i == 0
        col = (60, 220, 60) if best else (40, 40, 255)
        xs = [m["x"] for m in c["members"]]
        ys = [m["y"] for m in c["members"]]
        if len(c["members"]) > 1:
            cv2.rectangle(img, (min(xs) - 40, min(ys) - 40), (max(xs) + 40, max(ys) + 40), (255, 200, 0), 2)
        for m in c["members"]:
            cv2.circle(img, (m["x"], m["y"]), max(m["w"], m["h"]) // 2 + 6, col, 2)
        cv2.circle(img, (c["x"], c["y"]), 8, col, -1)
        label = f"#{i + 1}" + (" TAP" if best else "") + f" x{c['size']}"
        cv2.putText(img, label, (c["x"] + 12, c["y"] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4)
        cv2.putText(img, label, (c["x"] + 12, c["y"] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.7, col, 2)
    if not ranked:
        cv2.putText(img, "No Goldies found", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 3)
    if path:
        cv2.imwrite(path, img)
    return img


def find(screen, cfg=None, skip=None, **kw):
    """detect + rank in one call. Returns ranked clusters (best first)."""
    cfg = {**DEFAULTS, **(cfg or {})}
    H, W = screen.shape[:2]
    ranked = rank(detect(screen, cfg, **kw), W, H, cfg, skip)
    if ranked and cfg.get("find_vlm_confirm"):
        keep = []
        for c in ranked[:3]:
            v = vlm_confirm(screen, c, cfg, kw.get("log", print))
            if v is not False:
                keep.append(c)
        ranked = keep + ranked[3:]
    return ranked


def main():
    ap = argparse.ArgumentParser(description="Mark the Goldies on saved screenshots. Detect only: nothing is clicked.")
    ap.add_argument("images", nargs="*")
    ap.add_argument("--live", action="store_true", help="take one picture of the open game window (nothing is clicked) and check it")
    ap.add_argument("--out", help="folder for the marked copies (default: next to each image)")
    ap.add_argument("--vlm", action="store_true", help="also ask the local vision model when templates find nothing")
    ap.add_argument("--config", help="config file (default config.json, else config.example.json)")
    a = ap.parse_args()
    cfg = load_cfg(a.config)
    if a.live:
        import winio  # Windows only
        hwnd, title = winio.find_window(cfg.get("window_title", "Last War"))
        if not hwnd:
            print("Can't see the Last War window. Open the game first.")
            return 2
        shot = winio.grab(winio.client_rect(hwnd))
        folder = a.out or os.path.join(HERE, "shots")
        os.makedirs(folder, exist_ok=True)
        live = os.path.join(folder, "live.png")
        cv2.imwrite(live, shot)
        a.images = [live]
        a.out = folder
    if not a.images:
        ap.error("give at least one image, or --live")
    near, far = load_templates("gold_zombie"), load_templates("goldie_far")
    print(f"Templates: {len(near)} close-up, {len(far)} zoomed-out")
    total = 0
    for p in a.images:
        img = cv2.imread(p)
        if img is None:
            print(f"{p}: cannot read image")
            continue
        ranked = find(img, cfg, near=near, far=far, use_vlm=a.vlm or None)
        folder = a.out or os.path.dirname(os.path.abspath(p))
        os.makedirs(folder, exist_ok=True)
        outp = os.path.join(folder, os.path.splitext(os.path.basename(p))[0] + "_found.png")
        annotate(img, ranked, outp)
        n = sum(c["size"] for c in ranked)
        total += n
        print(f"{os.path.basename(p)}: {n} hit(s) in {len(ranked)} group(s) -> {outp}")
        for i, c in enumerate(ranked[:5]):
            print(f"   #{i + 1}{' <- would tap' if i == 0 else ''}: ({c['x']},{c['y']}) group of {c['size']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())


def image_empty(im):
    """True when a screenshot is missing or has no pixels."""
    return im is None or getattr(im, "size", 0) == 0


def correct_stamina_read(st, previous):
    """Keep a real stamina value above 120.

    The green bar is sometimes read as an extra leading 1 (37 -> 137). Drop that
    leading 1 only when the previous reading is close to the last two digits.
    Do not treat every value above 120 as a misread: 144, 229 and 405 can be real.
    """
    if (
        previous is not None
        and st >= 100
        and st // 100 == 1
        and st > previous + 15
        and abs((st % 100) - previous) <= 15
    ):
        return st % 100
    return st


def queues_full_despite_lag(q, last_busy, last_total, last_time, now, lag_seconds=25):
    """Adjust a march-queue reading when the panel lags or is hidden.

    After a march the panel can still show the old count, and on the base view it
    may not show at all. If the last march filled the queues recently, treat them
    as full so the bot waits instead of opening Attack and missing March.
    """
    if last_busy is None or last_total is None:
        return q
    recent = (now - last_time) <= lag_seconds
    if q is None:
        if recent and last_busy >= last_total:
            return (last_busy, last_total)
        return None
    busy, total = q
    if recent and last_busy > busy:
        busy = min(last_busy, total)
    return (busy, total)

