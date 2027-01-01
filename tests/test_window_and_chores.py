import ctypes
import os
import sys
import unittest

if not hasattr(ctypes, "windll"):
    class _Fn:
        def __call__(self, *a, **k):
            return 0
    class _Lib:
        def __getattr__(self, name):
            return _Fn()
    class _Dummy:
        def __getattr__(self, name):
            return _Lib()
    ctypes.windll = _Dummy()

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import chores
import place


class WindowScaleTests(unittest.TestCase):
    def test_scales_grow_for_large_and_fullscreen_widths(self):
        base = [0.8, 1.0, 1.2]
        large = place.scaled_scales(base, 1920 / 1326)
        full = place.scaled_scales(base, 2560 / 1326)
        self.assertTrue(any(s > 1.3 for s in large))
        self.assertTrue(any(s > 1.7 for s in full))
        same = place.scaled_scales(base, 1.0)
        self.assertIn(1.0, same)


class ChoreTests(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual(chores.enabled_chores({}), [])
        self.assertFalse(chores.should_run_chores({}, True))

    def test_alliance_help_and_tech_only_when_enabled_and_safe(self):
        tokens = [
            (100, 100, "Alliance Tech"),
            (200, 200, "Donate"),
            (210, 200, "Buy"),
            (400, 300, "Help All"),
        ]
        cfg = {"alliance_help": True, "alliance_tech_donate": True}
        kinds = [k for k, _ in chores.planned_actions(tokens, cfg)]
        self.assertIn("alliance_help", kinds)
        self.assertNotIn("alliance_tech", kinds)

    def test_chests_require_arms_or_vs_and_skip_buy(self):
        tokens = [
            (50, 40, "Arms Race"),
            (80, 200, "Claim"),
            (90, 200, "Buy"),
        ]
        cfg = {"collect_event_chests": True}
        self.assertEqual(chores.planned_actions(tokens, cfg), [])
        tokens = [(50, 40, "Arms Race"), (80, 200, "Claim")]
        kinds = [k for k, _ in chores.planned_actions(tokens, cfg)]
        self.assertEqual(kinds, ["event_chest"])

    def test_chores_wait_for_busy_queues(self):
        cfg = {"alliance_help": True, "chores_when_queues_busy": True}
        self.assertFalse(chores.should_run_chores(cfg, False))
        self.assertTrue(chores.should_run_chores(cfg, True))


if __name__ == "__main__":
    unittest.main()
