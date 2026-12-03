"""Teach the bot what things look like. Grabs the game window, you drag a box, it saves templates/<name>.png.

Names the bot uses:
  gold_zombie      (save several: gold_zombie, gold_zombie2, ... for different looks/zoom)
  attack           the button in the zombie popup
  march            the button on the squad screen
  stop_no_stamina  (optional) anything that means "stop", e.g. the out-of-stamina popup
"""
import json
import os
import sys
import time

import cv2

import winio

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "templates")
os.makedirs(TPL, exist_ok=True)
cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))

hwnd, title = winio.find_window(cfg["window_title"])
if not hwnd:
    sys.exit(f"Game window containing '{cfg['window_title']}' not found.")

while True:
    name = input("\nTemplate name (gold_zombie / attack / march / stop_no_stamina), blank = quit: ").strip()
    if not name:
        break
    print("Get the game showing that thing. Grabbing in 3 seconds...")
    time.sleep(3)
    winio.focus(hwnd)
    img = winio.grab(winio.client_rect(hwnd))
    win = "Drag a TIGHT box around it, then press ENTER (C = cancel)"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    h, w = img.shape[:2]
    k = min(1.0, 1400 / w, 850 / h)
    cv2.resizeWindow(win, int(w * k), int(h * k))
    x, y, bw, bh = cv2.selectROI(win, img, showCrosshair=True)
    cv2.destroyWindow(win)
    if bw < 5 or bh < 5:
        print("Cancelled.")
        continue
    path = os.path.join(TPL, name + ".png")
    n = 2
    while os.path.exists(path):
        path = os.path.join(TPL, f"{name}{n}.png")
        n += 1
    cv2.imwrite(path, img[y:y + bh, x:x + bw])
    print("Saved", path)
