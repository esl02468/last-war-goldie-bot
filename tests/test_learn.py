import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import learn


class LearnReviewTests(unittest.TestCase):
    def test_flags_regular_zombies_and_does_not_apply(self):
        with tempfile.TemporaryDirectory() as d:
            learn.HERE = d
            learn.LOG = os.path.join(d, "bot.log")
            learn.ATTACKS = os.path.join(d, "attacks.csv")
            learn.SHOTS = os.path.join(d, "shots")
            learn.OUT = os.path.join(d, "learn")
            with open(learn.LOG, "w", encoding="utf-8") as f:
                f.write("01:48:44 Window: Last War-Survival Game\n")
                f.write("01:50:36 World-map Search -> zombie popup with Attack\n")
                f.write("01:50:41 Attack #1 sent (search, 101.4s)\n")
                f.write("02:00:00 'attack' button not found after 2 tries\n")
                f.write("02:00:10 'attack' button not found after 2 tries\n")
            report = learn.review()
            self.assertFalse(report["applied"])
            self.assertEqual(report["counts"]["world_map_regular_zombies"], 1)
            self.assertTrue(any("regular zombies" in p.lower() for p in report["proposals"]))
            self.assertTrue(os.path.exists(os.path.join(learn.OUT, "latest.json")))
            saved = json.load(open(os.path.join(learn.OUT, "latest.json"), encoding="utf-8"))
            self.assertFalse(saved["applied"])

    def test_clean_goldie_run_proposes_nothing_unsafe(self):
        counts = {name: 0 for name in learn.PATTERNS}
        counts["goldie_attack"] = 5
        counts["invasion_goldie"] = 4
        props = learn.proposals(counts)
        self.assertEqual(props, ["No repeated failure stood out in the last run. No code change proposed."])


if __name__ == "__main__":
    unittest.main()
