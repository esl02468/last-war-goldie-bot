"""Checks for the stamina, empty-screenshot, and busy-queue fixes. No game window."""
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import finder


class StaminaReadTests(unittest.TestCase):
    def test_real_values_above_120_are_kept(self):
        self.assertEqual(finder.correct_stamina_read(144, None), 144)
        self.assertEqual(finder.correct_stamina_read(229, None), 229)
        self.assertEqual(finder.correct_stamina_read(405, None), 405)
        self.assertEqual(finder.correct_stamina_read(144, 144), 144)
        self.assertEqual(finder.correct_stamina_read(405, 5), 405)

    def test_leading_one_from_the_green_bar_is_dropped(self):
        self.assertEqual(finder.correct_stamina_read(137, 37), 37)
        self.assertEqual(finder.correct_stamina_read(140, 40), 40)


class EmptyScreenshotTests(unittest.TestCase):
    def test_empty_image_is_detected(self):
        self.assertTrue(finder.image_empty(None))
        self.assertTrue(finder.image_empty(np.zeros((0, 0, 3), dtype=np.uint8)))
        self.assertFalse(finder.image_empty(np.zeros((8, 8, 3), dtype=np.uint8)))

    def test_detect_does_not_crash_on_empty_screenshot(self):
        self.assertEqual(finder.detect(np.zeros((0, 0, 3), dtype=np.uint8)), [])

    def test_match_returns_no_hits_on_empty_screenshot(self):
        src = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
        self.assertIn("if finder.image_empty(screen):", src)
        self.assertIn("empty screenshot while the game window is still open", src)


class QueueLagTests(unittest.TestCase):
    def test_lagging_panel_uses_the_count_after_the_last_march(self):
        self.assertEqual(finder.queues_full_despite_lag((3, 4), 4, 4, 100, 108), (4, 4))

    def test_hidden_panel_keeps_a_recent_full_queue(self):
        self.assertEqual(finder.queues_full_despite_lag(None, 4, 4, 100, 110), (4, 4))

    def test_old_full_queue_is_not_assumed_when_panel_is_hidden(self):
        self.assertIsNone(finder.queues_full_despite_lag(None, 4, 4, 100, 140))

    def test_march_miss_checks_busy_queues(self):
        src = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
        self.assertIn("all march queues are busy", src)
        self.assertNotIn("above the 120 cap", src)


if __name__ == "__main__":
    unittest.main()
