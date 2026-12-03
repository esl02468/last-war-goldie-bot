"""Guided template capture, one button at a time, in plain words.

    python setup_wizard.py            # walk through every button (type S to skip one you want to keep)
    python setup_wizard.py --missing  # only the ones that are missing
    python setup_wizard.py --only attack march
    python setup_wizard.py --list     # just show what you have and what is missing (touches nothing)

For each step it tells you what to show on the game screen, waits for you to press Enter, takes a picture of the
game window, and lets you drag a tight box around the thing. The old picture (if any) is moved to templates/old/.
"""
import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "templates")
OLD = os.path.join(TPL, "old")

# name, required, what to show, what to box
STEPS = [
    ("gold_zombie", True,
     "Close every menu so you see the plain map, with a Goldie (the gold zombies with the treasure chests) in view and NOT covered by anything.",
     "Drag a box around ONE Goldie group: the zombies with their gold chests, including the little level badge under them."),
    ("goldie_far", False,
     "Zoom the map OUT (mouse wheel) until a Goldie is small but still visible. Skip this if you only use the close-up view.",
     "Drag a box tightly around the small Goldie icon."),
    ("events_icon", True,
     "Close everything so you see the main base/map screen with the Events button.",
     "Drag a box around the Events button (the horn icon). Don't include any player names."),
    ("tab_zombie_invasion", True,
     "Open Events and click the 'Zombie Invasion' tab so its page is showing.",
     "Drag a box around the 'Zombie Invasion' tab at the top."),
    ("inv_search", True,
     "Stay on the Zombie Invasion page. You should see a blue 'Search' button.",
     "Drag a box around the blue Search button."),
    ("attack", True,
     "Close Events. Tap one Goldie on the map so its small window opens with the red round Attack button.",
     "Drag a box around the red Attack button."),
    ("march", True,
     "Press Attack so the squad screen opens with the 'March' button (do NOT press March).",
     "Drag a box around the March button."),
    ("squad_idle", False,
     "Stay on the squad screen. Look for a squad icon with 'zZ' (an idle squad). Skip if you have none.",
     "Drag a small box around the zZ icon."),
    ("map_base", True,
     "Close everything so you see the plain map with the round buttons around the edges.",
     "Drag a box around the BASE button at the bottom right (how the bot knows it is on the map)."),
    ("stamina_icon", True,
     "Stay on the plain map. Top left there is a lightning bolt next to your stamina number.",
     "Drag a small box around ONLY the lightning bolt (not the number)."),
    ("home", False,
     "Move the map away from your base a bit, so a round blue house button appears at the top right.",
     "Drag a box around the house picture only (not the km number)."),
    ("back_arrow", False,
     "Open any screen that has the blue arrow at the top left (for example Events).",
     "Drag a box around the back arrow."),
    ("close_x", False,
     "Open any window that has a white X to close it.",
     "Drag a box around the X."),
]


def have(name):
    return os.path.isdir(TPL) and any(f.lower().startswith(name.lower()) and f.lower().endswith(".png") for f in os.listdir(TPL))


def show_status():
    print("\nButton pictures the bot knows:\n")
    for name, req, _, _ in STEPS:
        print(f"  [{'x' if have(name) else ' '}] {name:<22} {'(needed)' if req else '(optional)'}")
    print()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--missing", action="store_true", help="only steps that have no picture yet")
    ap.add_argument("--all", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--only", nargs="+", help="only these names")
    ap.add_argument("--list", action="store_true", help="show what is missing and exit")
    args = ap.parse_args()
    show_status()
    if args.list:
        return 0

    import cv2
    import winio
    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8")) if os.path.exists(os.path.join(HERE, "config.json")) \
        else json.load(open(os.path.join(HERE, "config.example.json"), encoding="utf-8"))
    hwnd, title = winio.find_window(cfg["window_title"])
    if not hwnd:
        print("I can't see the Last War window. Open the game first, then run this again.")
        input("Press Enter to close...")
        return 1
    print(f"Found the game window: {title}\n")
    print("The pictures that came with the bot were made on another screen, so it is best to redo them all once.")
    print("I will ask for one button at a time. You never have to click anything in the game except what I tell you.")
    print("Type S then Enter to skip a step, or Q then Enter to stop.\n")
    os.makedirs(TPL, exist_ok=True)
    os.makedirs(OLD, exist_ok=True)
    done = 0
    for n, (name, req, show, box) in enumerate(STEPS, 1):
        if args.only and name not in args.only:
            continue
        if args.missing and not args.only and have(name):
            continue
        print("-" * 70)
        print(f"Step {n} of {len(STEPS)}: {name}  {'(needed)' if req else '(optional)'}")
        print("  1) " + show)
        print("  2) Then come back here and press Enter. I will take a picture 5 seconds later.")
        a = input("  > ").strip().lower()
        if a == "q":
            break
        if a == "s":
            continue
        for i in range(5, 0, -1):
            print(f"  picture in {i}...", end="\r", flush=True)
            time.sleep(1)
        winio.focus(hwnd)
        time.sleep(0.3)
        img = winio.grab(winio.client_rect(hwnd))
        print("  A picture window opened. " + box + "  Press Enter when done, or C to cancel.   ")
        win = f"{name}: drag a TIGHT box, then press Enter (C = cancel)"
        cv2.namedWindow(win, cv2.WINDOW_NORMAL)
        h, w = img.shape[:2]
        k = min(1.0, 1400 / w, 850 / h)
        cv2.resizeWindow(win, int(w * k), int(h * k))
        x, y, bw, bh = cv2.selectROI(win, img, showCrosshair=True)
        cv2.destroyWindow(win)
        if bw < 8 or bh < 8:
            print("  Nothing saved (box too small or cancelled).")
            continue
        path = os.path.join(TPL, name + ".png")
        if os.path.exists(path):
            shutil.move(path, os.path.join(OLD, f"{name}_{time.strftime('%Y%m%d_%H%M%S')}.png"))
        cv2.imwrite(path, img[y:y + bh, x:x + bw])
        done += 1
        print(f"  Saved {name}.")
    show_status()
    print(f"Done. Saved {done} picture(s). Now press 'Test (no clicks)' in the Goldie Bot window to check it.")
    input("Press Enter to close...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
