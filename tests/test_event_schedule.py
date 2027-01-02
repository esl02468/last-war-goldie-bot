import ast
import ctypes
import json
import os
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
import event_schedule as es

ON = {"collect_event_chests": True}


def server(text):
    return datetime.fromisoformat(text).replace(tzinfo=es.SERVER_TZ)


class TimeConversionTests(unittest.TestCase):
    def test_winter_reset(self):
        s = server("2027-01-02T00:00:00")
        self.assertEqual(s.astimezone(timezone.utc).isoformat(), "2027-01-02T02:00:00+00:00")
        local = es.server_to_local(s)
        self.assertEqual(local.isoformat(), "2027-01-01T21:00:00-05:00")
        self.assertEqual(local.tzname(), "EST")
        self.assertEqual(es.local_to_server(datetime(2027, 1, 1, 21)), s)

    def test_summer_reset(self):
        local = es.server_to_local(datetime(2027, 7, 2, 0))
        self.assertEqual(local.isoformat(), "2027-07-01T22:00:00-04:00")
        self.assertEqual(local.tzname(), "EDT")
        self.assertEqual(es.local_to_server(local).isoformat(), "2027-07-02T00:00:00-02:00")

    def test_matches_iana_across_year_and_dst(self):
        try:
            eastern = ZoneInfo("America/New_York")
        except ZoneInfoNotFoundError:
            self.skipTest("IANA timezone database is not installed")
        t = datetime(2027, 1, 1, tzinfo=timezone.utc)
        end = datetime(2028, 1, 1, tzinfo=timezone.utc)
        while t < end:
            got = es.to_local(t)
            want = t.astimezone(eastern)
            self.assertEqual(got.replace(tzinfo=None), want.replace(tzinfo=None))
            self.assertEqual(got.utcoffset(), want.utcoffset())
            self.assertEqual(got.astimezone(timezone.utc), t)
            t += timedelta(hours=1)

    def test_repeated_and_missing_local_hours(self):
        first = es.local_to_server(datetime(2027, 11, 7, 1, 30, fold=0))
        second = es.local_to_server(datetime(2027, 11, 7, 1, 30, fold=1))
        self.assertEqual(second - first, timedelta(hours=1))
        with self.assertRaises(ValueError):
            es.local_to_server(datetime(2027, 3, 14, 2, 30))

    def test_six_slots_and_exact_boundaries(self):
        for i, hour in enumerate((0, 4, 8, 12, 16, 20)):
            start = server(f"2027-01-01T{hour:02d}:00:00")
            s = es.snapshot(start)
            self.assertEqual(s["slot_index"], i)
            self.assertEqual(s["slot_start"], start)
            self.assertEqual(s["slot_end"], start + timedelta(hours=4))
            before = es.snapshot(start - timedelta(seconds=1))
            self.assertEqual(before["slot_index"], (i - 1) % 6)
        s = es.snapshot(server("2027-01-02T00:00:00"))
        self.assertEqual(s["next_reset"], server("2027-01-03T00:00:00"))


class CollectionDecisionTests(unittest.TestCase):
    def action(self, at, cfg=ON, busy=True, last=None):
        return es.chest_decision(cfg, busy, server(at), server(last) if last else None)["action"]

    def test_off_by_default_and_in_example(self):
        with open(os.path.join(HERE, "config.example.json"), encoding="utf-8") as f:
            example = json.load(f)
        self.assertIs(example["collect_event_chests"], False)
        self.assertIs(example["allow_gem_spend"], False)
        for cfg in ({}, example, {"collect_event_chests": False},
                    {"collect_event_chests": True, "collect_arms_race_chests": False, "collect_vs_chests": False}):
            self.assertEqual(self.action("2027-01-01T23:59:00", cfg), "wait")

    def test_farming_has_priority_even_before_reset(self):
        self.assertEqual(self.action("2027-01-01T23:59:00", busy=False), "wait")
        cfg = dict(ON, chores_when_queues_busy=False, chest_collect_when_queues_busy=False)
        self.assertEqual(self.action("2027-01-01T23:59:00", cfg, busy=False), "collect")
        cfg["chest_collect_when_queues_busy"] = True
        self.assertEqual(self.action("2027-01-01T23:59:00", cfg, busy=False), "wait")

    def test_periodic_wait_and_claim(self):
        self.assertEqual(self.action("2027-01-01T21:00:00"), "collect")
        self.assertEqual(self.action("2027-01-01T21:02:59", last="2027-01-01T21:00:00"), "wait")
        self.assertEqual(self.action("2027-01-01T21:03:00", last="2027-01-01T21:00:00"), "collect")

    def test_end_of_each_slot_overrides_recent_check(self):
        for end in (4, 8, 12, 16, 20):
            boundary = server(f"2027-01-01T{end:02d}:00:00")
            window = boundary - timedelta(minutes=15)
            last = window - timedelta(seconds=10)
            self.assertEqual(es.chest_decision(ON, True, window - timedelta(seconds=1), last)["action"], "wait")
            self.assertEqual(es.chest_decision(ON, True, window, last)["action"], "collect")
            self.assertEqual(es.chest_decision(ON, True, window + timedelta(seconds=59), window)["action"], "wait")
            self.assertEqual(es.chest_decision(ON, True, window + timedelta(seconds=60), window)["action"], "collect")

    def test_before_daily_reset(self):
        self.assertEqual(self.action("2027-01-01T23:29:59", last="2027-01-01T23:29:50"), "wait")
        d = es.chest_decision(ON, True, server("2027-01-01T23:30:00"), server("2027-01-01T23:29:50"))
        self.assertEqual((d["action"], d["reason"]), ("collect", "before daily reset"))

    def test_end_of_period_mode_waits(self):
        cfg = dict(ON, chest_schedule_mode="end_of_period")
        self.assertEqual(self.action("2027-01-01T21:00:00", cfg), "wait")
        self.assertEqual(self.action("2027-01-01T23:44:59", dict(cfg, collect_vs_chests=False,
                         chest_before_reset_minutes=10)), "wait")
        self.assertEqual(self.action("2027-01-01T23:45:00", cfg), "collect")
        vs = dict(cfg, collect_arms_race_chests=False)
        self.assertEqual(self.action("2027-01-01T19:50:00", vs), "wait")
        self.assertEqual(self.action("2027-01-01T23:30:00", vs), "collect")

    def test_new_slot_and_vs_delay(self):
        self.assertEqual(self.action("2027-01-02T00:00:01", last="2027-01-01T23:59:50"), "collect")
        vs = dict(ON, collect_arms_race_chests=False)
        self.assertEqual(self.action("2027-01-02T00:04:59", vs), "wait")
        self.assertEqual(self.action("2027-01-02T00:05:00", vs, last="2027-01-01T23:59:50"), "collect")
        self.assertEqual(self.action("2027-01-01T20:00:10", vs, last="2027-01-01T19:59:50"), "wait")

    def test_invalid_settings_fail_closed(self):
        for bad in ({"chest_schedule_mode": "unknown"}, {"chest_before_slot_end_minutes": -1},
                    {"chest_urgent_interval_seconds": "nan"}, {"chest_before_reset_minutes": None}):
            d = es.chest_decision(dict(ON, **bad), True, server("2027-01-01T23:59:00"))
            self.assertEqual(d["action"], "wait")
            self.assertTrue(d["error"])


class ScheduledBotTests(unittest.TestCase):
    """Run the actual nested bot function against a simulated screen."""

    def make(self, cfg, at="2027-01-01T23:50:00", blocked=False):
        with open(os.path.join(HERE, "bot.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        body = []
        for n in main.body:
            if isinstance(n, ast.FunctionDef) and n.name in ("do_scheduled_chores", "do_mundane_chores"):
                body.append(n)
            elif isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in
                    ("chest_last", "chest_errors", "chore_last") for t in n.targets):
                body.append(n)
        self.assertEqual(len(body), 5)
        state = {"screen": "blocked" if blocked else "map", "now": server(at).timestamp(), "clicks": [], "shots": 0}
        screens = {
            "map": [],
            "events": [(10, 10, "Arms Race"), (10, 100, "VS")],
            "arms": [(10, 10, "Arms Race"), (10, 100, "VS"), (300, 300, "Claim"),
                     (600, 300, "Claim"), (610, 300, "Buy")],
            "vs": [(10, 10, "Arms Race"), (10, 100, "VS"), (300, 500, "Claim")],
            "blocked": [(300, 300, "Account is active on a different device")],
        }

        def shot():
            state["shots"] += 1
            return (0, 0), state["screen"]

        def click(x, y):
            state["clicks"].append((state["screen"], x, y))
            if (x, y) == (1, 1):
                state["screen"] = "events"
            elif (x, y) == (10, 10):
                state["screen"] = "arms"
            elif (x, y) == (10, 100):
                state["screen"] = "vs"
            elif (x, y) == (2, 2):
                state["screen"] = "map"
            elif state["screen"] in screens:
                screens[state["screen"]] = [t for t in screens[state["screen"]] if (t[0], t[1]) != (x, y)]

        def match(im, tpl, *_):
            if tpl == "events" and im == "map":
                return [[1, 1, 1]]
            if tpl == "back" and im != "map":
                return [[1, 2, 2]]
            return []

        def sleep(seconds):
            state["now"] += state.get("sleep_jump", 0)

        env = {
            "cfg": cfg, "chores": chores, "event_schedule": es, "re": re,
            "time": SimpleNamespace(time=lambda: state["now"]),
            "shot": shot, "ocr_tokens": lambda im: list(screens[im]),
            "log": lambda msg: None, "check_stop": lambda: None, "sleep": sleep,
            "winio": SimpleNamespace(click=click), "match": match,
            "events_icon": "events", "back_arrow": "back", "scales": [1],
        }
        # Keep threshold available in every simulated config.
        if isinstance(cfg, dict):
            cfg.setdefault("threshold", 0.8)
        exec(compile(ast.Module(body=body, type_ignores=[]), "bot.py", "exec"), env)
        return env["do_mundane_chores"], state

    def test_visits_both_events_and_never_buys(self):
        run, state = self.make(dict(ON))
        run(True)
        self.assertIn(("arms", 300, 300), state["clicks"])
        self.assertIn(("vs", 300, 500), state["clicks"])
        self.assertNotIn(("arms", 600, 300), state["clicks"])
        self.assertEqual(state["screen"], "map")
        previous = list(state["clicks"])
        run(True)
        self.assertEqual(state["clicks"], previous)

    def test_disabled_free_queues_and_waiting_do_not_click(self):
        for cfg, busy, at in (
            ({}, True, "2027-01-01T23:50:00"),
            (dict(ON), False, "2027-01-01T23:50:00"),
            (dict(ON, chest_schedule_mode="end_of_period"), True, "2027-01-01T21:00:00"),
            (dict(ON, chest_schedule_enabled=False, collect_event_chests=False), True, "2027-01-01T23:50:00"),
        ):
            run, state = self.make(cfg, at)
            run(busy)
            self.assertEqual(state["clicks"], [])
            self.assertEqual(state["shots"], 0)

    def test_selected_event_only(self):
        run, state = self.make(dict(ON, collect_arms_race_chests=False))
        run(True)
        self.assertNotIn(("events", 10, 10), state["clicks"])
        self.assertIn(("vs", 300, 500), state["clicks"])

    def test_other_device_prompt_prevents_clicks(self):
        run, state = self.make(dict(ON), blocked=True)
        run(True)
        self.assertEqual(state["clicks"], [])

    def test_boundary_change_skips_stale_chest_claims(self):
        run, state = self.make(dict(ON, chest_schedule_mode="end_of_period"), at="2027-01-01T23:59:59")
        state["sleep_jump"] = 1
        run(True)
        self.assertFalse(any(screen in ("arms", "vs") and x == 300 for screen, x, y in state["clicks"]))


if __name__ == "__main__":
    unittest.main()
