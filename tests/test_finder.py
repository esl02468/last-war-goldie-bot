"""Self-test for Find Goldies on the saved screenshots in tests/screens. No game, no mouse.
Run:  python tests/test_finder.py     (also works with pytest)
It also writes marked copies to tests/out/ so you can look at what was found."""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import finder  # noqa: E402

SCREENS = os.path.join(ROOT, "tests", "screens")
OUT = os.path.join(ROOT, "tests", "out")
CFG = finder.load_cfg(os.path.join(ROOT, "config.example.json"))
# the Goldie group sits just under the popup, around (655, 510) in the 1326x831 screenshots
EXPECT = (655, 515)


def _shot(name):
    return cv2.imread(os.path.join(SCREENS, name))


def test_finds_goldie_in_real_screenshots():
    os.makedirs(OUT, exist_ok=True)
    for n in sorted(os.listdir(SCREENS)):
        if not n.startswith("live_goldie_popup"):
            continue
        img = _shot(n)
        ranked = finder.find(img, CFG)
        finder.annotate(img, ranked, os.path.join(OUT, n.replace(".png", "_found.png")))
        assert ranked, f"{n}: no Goldie found"
        best = ranked[0]
        assert abs(best["x"] - EXPECT[0]) < 60 and abs(best["y"] - EXPECT[1]) < 60, f"{n}: best at {best['x']},{best['y']}"


MAPS = {"map_two_goldies.png": [(664, 413), (931, 550)],
        "map_three_goldies.png": [(413, 275), (664, 405), (842, 640)]}


def test_finds_every_goldie_and_nothing_else_on_busy_maps():
    """Gold mines, lumber crates, level badges and HUD icons must not count (the old level-badge false positive)."""
    os.makedirs(OUT, exist_ok=True)
    for n, want in MAPS.items():
        img = _shot(n)
        ranked = finder.find(img, CFG)
        finder.annotate(img, ranked, os.path.join(OUT, n.replace(".png", "_found.png")))
        got = [(c["x"], c["y"]) for c in ranked]
        assert len(got) == len(want), f"{n}: found {len(got)} {got}, expected {len(want)}"
        for wx, wy in want:
            assert any(abs(gx - wx) < 90 and abs(gy - wy) < 90 for gx, gy in got), f"{n}: missed Goldie at {wx},{wy}"


def test_still_finds_it_when_the_window_is_a_different_size():
    img = _shot("live_goldie_popup_1.png")
    for k in (0.8, 1.2):
        small = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        ranked = finder.find(small, CFG)
        assert ranked, f"scale {k}: nothing found"
        b = ranked[0]
        assert abs(b["x"] - EXPECT[0] * k) < 70 * k + 20 and abs(b["y"] - EXPECT[1] * k) < 70 * k + 20, f"scale {k}: {b['x']},{b['y']}"


def test_prefers_the_bigger_group():
    tpl = cv2.imread(os.path.join(ROOT, "templates", "gold_zombie_live.png"))
    bg = np.full((831, 1326, 3), (60, 150, 90), np.uint8)   # plain grass
    th, tw = tpl.shape[:2]

    def paste(x, y):
        bg[y:y + th, x:x + tw] = tpl

    paste(900, 600)                                          # one lone group on the right
    for dx, dy in ((200, 200), (200 + tw + 5, 200), (200 + tw // 2, 200 + th + 5)):
        paste(dx, dy)                                        # three close together on the left
    ranked = finder.find(bg, CFG)
    assert len(ranked) >= 2, "expected two groups"
    assert ranked[0]["x"] < 600 and ranked[0]["size"] >= 3, f"best group was {ranked[0]['x']},{ranked[0]['y']} size {ranked[0]['size']}"
    # 'nearest' mode with the lone group closer to the screen centre
    near = finder.find(bg, {**CFG, "find_rank": "nearest"})
    assert near, "nearest mode found nothing"


def test_skips_places_already_attacked():
    img = _shot("live_goldie_popup_1.png")
    first = finder.find(img, CFG)[0]
    again = finder.find(img, CFG, skip=[(first["x"], first["y"])])
    assert not again or abs(again[0]["x"] - first["x"]) > 70 or abs(again[0]["y"] - first["y"]) > 70


def test_gold_mine_and_golden_player_base_are_not_goldies():
    """Live false positives seen on 2 Dec: a rich gold mine (coins + orange crates) and a golden player base."""
    img = _shot("not_goldies_mine_and_base.png")
    got = [(c["x"], c["y"]) for c in finder.find(img, CFG)]
    assert not got, f"found {got} - those are a gold mine and a player base"


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, "-", e)
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
