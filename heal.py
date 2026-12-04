"""Self-heal + auto-learn for the goldie bot.

When the bot can't find its way (Events icon hidden, unknown popup, quit prompt...), Healer.recover() works
a ladder of safe actions until the normal map/flow is back:
  1. learned fixes (button crops that solved a stuck screen before, best first)
  2. known close/back templates
  3. OCR: quit prompt -> Cancel/No only; otherwise a safe word (Close, Cancel, Back, Later, Skip, OK...)
  4. tap an empty map spot (dismisses base/tile info popups) - never next to a dangerous word
  5. optional local vision model (Ollama) asked for the close button, only with enough free RAM
Every button click that ends in a good screen is saved as a learned fix (templates/learned + learned.json)
and tried first next time. Unknown stuck screens are saved to shots/unknown with their OCR text.
Never clicks: quit/exit/buy/purchase/diamond/use/confirm/teleport/relocate/attack/... (DANGER below).
"""
import ctypes
import json
import os
import re
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
LDIR = os.path.join(HERE, "templates", "learned")
LFILE = os.path.join(LDIR, "learned.json")
UDIR = os.path.join(HERE, "shots", "unknown")

DANGER = re.compile(r"quit|exit|leave|disband|delete|dismiss|kick|relocat|teleport|move\s*base|purchase|buy|recharge|"
                    r"top.?up|pay|\$|diamond|gem|speed.?up|\buse\b|confirm|surrender|retreat|recall|attack|scout|"
                    r"rally|march|demolish|upgrade|train|heal|set\s*off|send|donate|spend|claim all|reset", re.I)
SAFE = re.compile(r"^(x|cancel|close|back|later|not now|skip|no|ok|okay|got it|continue|tap to (close|continue)|"
                  r"tap anywhere.*|return|done)$", re.I)
QUIT_TEXT = re.compile(r"quit|exit the game|leave the game|close the game", re.I)
CANCEL = re.compile(r"^(cancel|no|not now|back)$", re.I)
RISKY_TEXT = re.compile(r"buy|purchase|spend|diamond|gem|cost|quit|exit|leave|teleport|relocat|disband|delete|"
                        r"dismiss|surrender|are you sure", re.I)


def _gray_small(im):
    return cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (160, 130)).astype(np.float32)


def changed(a, b):
    return float(np.mean(np.abs(_gray_small(a) - _gray_small(b)))) > 6.0


def free_ram_gb():
    class MS(ctypes.Structure):
        _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tot", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                    ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
    m = MS()
    m.l = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.avail / 2 ** 30


class Healer:
    def __init__(self, shot, click, match, ocr_tokens, log, good_tpls, close_tpls, cfg, sleep=time.sleep):
        self.shot, self.click, self.match, self.ocr, self.log = shot, click, match, ocr_tokens, log
        self.good, self.close, self.cfg, self.sleep = good_tpls, close_tpls, cfg, sleep
        os.makedirs(LDIR, exist_ok=True)
        os.makedirs(UDIR, exist_ok=True)
        try:
            self.db = json.load(open(LFILE, encoding="utf-8"))
        except Exception:
            self.db = []
        self.imgs = {}
        for e in self.db:
            p = os.path.join(LDIR, e["file"])
            if os.path.exists(p):
                self.imgs[e["file"]] = cv2.imread(p)
        self.tap_i = 0

    # ---------- helpers ----------
    def is_good(self, im):
        return any(self.match(im, t, self.cfg["threshold"], [1.0], 1) for t in self.good if t)

    def save_db(self):
        try:
            json.dump(self.db, open(LFILE, "w", encoding="utf-8"), indent=1)
        except Exception as e:
            self.log(f"  heal: couldn't save learned.json: {e}")

    def crop(self, im, x, y):
        H, W = im.shape[:2]
        hw, hh = int(W * 0.045), int(H * 0.025)
        x0, y0 = max(0, x - hw), max(0, y - hh)
        return im[y0:min(H, y + hh), x0:min(W, x + hw)].copy()

    def learn(self, clicks):
        """clicks = [(crop, label, source)] that led to a good screen -> store / credit them."""
        for c, label, src in clicks:
            hit = None
            for e in self.db:
                t = self.imgs.get(e["file"])
                if t is not None and t.shape[0] <= c.shape[0] + 4 and t.shape[1] <= c.shape[1] + 4:
                    try:
                        r = cv2.matchTemplate(cv2.resize(c, (t.shape[1], t.shape[0])), t, cv2.TM_CCOEFF_NORMED)
                        if float(r.max()) > 0.9:
                            hit = e
                            break
                    except Exception:
                        pass
            if hit is None:
                name = f"l_{len(self.db) + 1:03d}.png"
                cv2.imwrite(os.path.join(LDIR, name), c)
                self.imgs[name] = c
                hit = {"file": name, "label": label, "source": src, "wins": 0, "fails": 0,
                       "first": time.strftime("%Y-%m-%d %H:%M")}
                self.db.append(hit)
                self.log(f"  heal: learned a new fix '{label}' ({src}) -> {name}")
            hit["wins"] += 1
            hit["last"] = time.strftime("%Y-%m-%d %H:%M")
        self.save_db()

    def save_unknown(self, im, toks, why):
        n = time.strftime("%m%d_%H%M%S")
        try:
            sm = cv2.resize(im, (800, int(im.shape[0] * 800 / im.shape[1])))
            cv2.imwrite(os.path.join(UDIR, f"u{n}.jpg"), sm, [cv2.IMWRITE_JPEG_QUALITY, 70])
            with open(os.path.join(UDIR, f"u{n}.txt"), "w", encoding="utf-8") as f:
                f.write(why + "\n" + "\n".join(f"{int(x)},{int(y)} {t}" for x, y, t in toks))
            files = sorted(os.listdir(UDIR))
            for old in files[:-120]:  # keep the last 60 screens
                os.remove(os.path.join(UDIR, old))
        except Exception:
            pass

    def near_danger(self, toks, x, y, r):
        return any(DANGER.search(t) and abs(tx - x) < r and abs(ty - y) < r for tx, ty, t in toks)

    # ---------- candidate actions, best first ----------
    def candidates(self, im, toks):
        H, W = im.shape[:2]
        th = self.cfg["threshold"]
        out = []  # (x, y, label, source, learn_entry)
        text = " ".join(t for _x, _y, t in toks)
        quit_prompt = bool(QUIT_TEXT.search(text))
        if quit_prompt:  # game's quit prompt: only Cancel/No/X - never the quit button
            for x, y, t in toks:
                if CANCEL.match(t):
                    out.append((int(x), int(y), t, "quit-cancel", None))
            for tpl in self.close:
                for h in self.match(im, tpl, th, [1.0], 1):
                    out.append((h[1], h[2], "close", "quit-close", None))
            return out, True
        risky = bool(RISKY_TEXT.search(text))  # a spend/leave confirmation: only back-out words, never OK
        for e in sorted(self.db, key=lambda e: e["wins"] - 2 * e["fails"], reverse=True):
            if e["fails"] >= 3 and e["wins"] < e["fails"]:
                continue
            if risky and not (CANCEL.match(e["label"]) or e["label"].lower() in ("x", "close", "close/back")):
                continue
            t = self.imgs.get(e["file"])
            if t is None:
                continue
            r = cv2.matchTemplate(im, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mx >= 0.88:
                x, y = loc[0] + t.shape[1] // 2, loc[1] + t.shape[0] // 2
                if not self.near_danger(toks, x, y, 40):
                    out.append((x, y, e["label"], "learned", e))
        for tpl in self.close:
            for h in self.match(im, tpl, th, self.cfg.get("scales", [1.0]), 1):
                out.append((h[1], h[2], "close/back", "template", None))
        for x, y, t in toks:
            if SAFE.match(t) and not DANGER.search(t) and (not risky or CANCEL.match(t) or t.lower() in ("x", "close")):
                out.append((int(x), int(y), t, "ocr", None))
        return out, False

    def tap_spot(self, im, toks):
        H, W = im.shape[:2]
        spots = self.cfg.get("heal_tap_spots", [[0.19, 0.86], [0.45, 0.16], [0.72, 0.6], [0.3, 0.45]])
        for k in range(len(spots)):
            fx, fy = spots[(self.tap_i + k) % len(spots)]
            x, y = int(W * fx), int(H * fy)
            if not self.near_danger(toks, x, y, int(W * 0.08)):
                self.tap_i += k + 1
                return x, y
        return None

    def vlm_point(self, im):
        if not self.cfg.get("heal_vlm", True) or free_ram_gb() < self.cfg.get("heal_vlm_min_ram_gb", 9):
            return None
        try:
            import base64
            import requests
            H, W = im.shape[:2]
            k = 896 / W
            small = cv2.resize(im, (896, int(H * k)))
            ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
            prompt = (f"Screenshot {small.shape[1]}x{small.shape[0]} of a mobile strategy game. A popup or menu is "
                      "covering the world map. Where should I tap to CLOSE it and go back to the map? Prefer an X, "
                      "Close, Cancel or Back button. NEVER Quit, Exit, Buy, Use, Confirm or anything that spends. "
                      'Reply ONLY JSON: {"x":int,"y":int,"what":"short label"} or {"x":-1,"y":-1} if unsure.')
            r = requests.post(self.cfg.get("ollama_url", "http://127.0.0.1:11434") + "/api/chat", timeout=240, json={
                "model": self.cfg.get("vlm_model", "qwen2.5vl:7b"), "stream": False, "keep_alive": "2m",
                "options": {"temperature": 0},
                "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(buf).decode()]}]})
            txt = r.json()["message"]["content"]
            m = re.search(r'"x"\s*:\s*(-?\d+)\s*,\s*"y"\s*:\s*(-?\d+)(?:.*?"what"\s*:\s*"([^"]*)")?', txt, re.S)
            if not m or int(m.group(1)) < 0:
                return None
            what = (m.group(3) or "vlm").strip()
            if DANGER.search(what):
                return None
            return int(int(m.group(1)) / k), int(int(m.group(2)) / k), what
        except Exception as e:
            self.log(f"  heal: vision model unavailable ({type(e).__name__})")
            return None

    # ---------- main ----------
    def recover(self, why, rounds=12):
        """Try to get back to a good screen. True = recovered."""
        self.log(f"Self-heal: {why}")
        tried = set()
        chain = []  # button crops clicked during this recovery
        used_learned = []
        vlm_used = False
        saved = False
        for rnd in range(rounds):
            rr, im = self.shot()
            if self.is_good(im):
                if chain:
                    self.learn(chain)
                self.log(f"  heal: recovered after {rnd} action(s)")
                return True
            toks = self.ocr(im)
            if not saved:
                self.save_unknown(im, toks, why)
                saved = True
            text = " ".join(t[2] for t in toks)
            if re.search(r"reconnect|retry|try again|network|connection|disconnected", text, re.I):
                btn = [t for t in toks if re.fullmatch(r"(reconnect|retry|try again|confirm|ok)", t[2].strip(), re.I)]
                if btn:
                    self.log(f"  heal: connection dialog -> '{btn[0][2]}'")
                    self.click(rr[0] + int(btn[0][0]), rr[1] + int(btn[0][1]))
                    self.sleep(5)
                    continue
            cands, quit_prompt = self.candidates(im, toks)
            if quit_prompt:
                self.log("  heal: game's quit prompt is open -> Cancel")
            pick = None
            for c in cands:
                key = (c[0] // 25, c[1] // 25, c[2])
                if key not in tried:
                    pick = c
                    tried.add(key)
                    break
            if pick is None and quit_prompt:
                self.log("  heal: quit prompt without a Cancel/X I can see - not touching it")
                return False
            if pick is None:
                spot = self.tap_spot(im, toks)
                if spot and len([k for k in tried if k[2] == "tap"]) < 4:
                    tried.add((spot[0] // 25, spot[1] // 25, "tap"))
                    pick = (spot[0], spot[1], "tap", "tap", None)
            if pick is None and not vlm_used:
                vlm_used = True
                self.log("  heal: asking the local vision model")
                v = self.vlm_point(im)
                if v and not self.near_danger(toks, v[0], v[1], 40):
                    pick = (v[0], v[1], v[2], "vlm", None)
            if pick is None:
                break
            x, y, label, src, entry = pick
            self.log(f"  heal: click '{label}' ({src}) at {x},{y}")
            before = im
            self.click(rr[0] + x, rr[1] + y)
            self.sleep(1.3)
            rr2, im2 = self.shot()
            if entry is not None:
                used_learned.append(entry)
            if src != "tap" and changed(before, im2):
                chain.append((self.crop(before, x, y), label, src))
            elif entry is not None:
                entry["fails"] += 1
        for e in used_learned:
            e["fails"] += 1
        self.save_db()
        self.log("  heal: could not recover")
        return False
