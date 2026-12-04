"""Stop, restart, and input-gate tests. No game window, no real mouse, no process kills of a live run."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import stopctl


class StopctlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        stopctl.set_home(self.tmp.name)
        stopctl._flag.clear()
        stopctl._reason[0] = "STOP file present"

    def tearDown(self):
        stopctl.set_home(HERE)
        stopctl._flag.clear()
        self.tmp.cleanup()

    def test_should_stop_on_file(self):
        self.assertFalse(stopctl.should_stop())
        open(stopctl.STOP, "w").close()
        self.assertTrue(stopctl.should_stop())
        with self.assertRaises(stopctl.StopRequested):
            stopctl.check()

    def test_request_and_clear(self):
        stopctl.request_stop("F12")
        self.assertTrue(os.path.exists(stopctl.STOP))
        self.assertTrue(stopctl.should_stop())
        self.assertEqual(stopctl.reason(), "F12")
        self.assertTrue(stopctl.recently_stopped(8))
        stopctl.clear_stop()
        self.assertFalse(os.path.exists(stopctl.STOP))
        self.assertFalse(stopctl.should_stop())

    def test_is_our_bot_never_matches_gui_or_game(self):
        here = r"C:\GoldieBot"
        self.assertTrue(stopctl.is_our_bot(
            r"C:\GoldieBot\venv\Scripts\python.exe C:\GoldieBot\runner.py",
            r"C:\GoldieBot\venv\Scripts\python.exe", here))
        self.assertTrue(stopctl.is_our_bot(
            r"C:\GoldieBot\venv\Scripts\python.exe C:\GoldieBot\bot.py",
            "", here))
        self.assertFalse(stopctl.is_our_bot(
            r"C:\GoldieBot\venv\Scripts\pythonw.exe C:\GoldieBot\gui.py",
            "", here))
        self.assertFalse(stopctl.is_our_bot(
            r"C:\GoldieBot\venv\Scripts\pythonw.exe C:\GoldieBot\farm.py --toggle --gui",
            "", here))
        self.assertFalse(stopctl.is_our_bot(
            r'"C:\Users\User\AppData\Local\FunFly\Last War-Survival Game\Game\LastWar.exe"',
            r"C:\Users\User\AppData\Local\FunFly\Last War-Survival Game\Game\LastWar.exe", here))
        self.assertFalse(stopctl.is_our_bot(
            r"C:\Program Files\NinjaTrader 8\bin\NinjaTrader.exe",
            "", here))

    def test_launcher_filter(self):
        here = r"C:\GoldieBot"
        self.assertTrue(stopctl.is_our_launcher(
            r'C:\WINDOWS\system32\cmd.exe /c ""C:\GoldieBot\run_gold_zombies.cmd" "',
            "", here))
        self.assertFalse(stopctl.is_our_launcher(
            r'C:\WINDOWS\system32\cmd.exe /c ""C:\other\run_gold_zombies.cmd" "',
            "", here))


class SourceContractTests(unittest.TestCase):
    def _src(self, name):
        return open(os.path.join(HERE, name), encoding="utf-8").read()

    def test_runner_exits_if_stop_exists_without_deleting_it(self):
        src = self._src("runner.py")
        self.assertIn("if stopctl.should_stop()", src)
        self.assertNotIn("os.remove(STOP)", src)
        self.assertIn("install_hotkey", src)
        self.assertIn("F12", src)

    def test_send_mouse_checks_stop_before_input(self):
        src = self._src("winio.py")
        self.assertIn("def _before_input", src)
        self.assertGreater(src.count("_before_input()"), 2)

    def test_farm_and_gui_use_hard_stop(self):
        farm = self._src("farm.py")
        gui = self._src("gui.py")
        self.assertIn("stopctl.hard_stop", farm)
        self.assertIn("recently_stopped", farm)
        self.assertIn("_venv_pythonw()", farm)
        self.assertIn("stopctl.hard_stop", gui)
        self.assertIn("F12", gui)
        self.assertIn("_bot_python", gui)

    def test_mouse_pause_not_in_input_path(self):
        bot = self._src("bot.py")
        win = self._src("winio.py")
        self.assertIn("user_mouse=False", bot)
        self.assertIn("def moving(", win)
        self.assertIn("def check_stop(user_mouse=True)", bot)

    def test_bot_has_retry_and_f12_and_no_early_stop(self):
        src = self._src("bot.py")
        self.assertIn("install_hotkey", src)
        self.assertTrue("retry in" in src.lower() or "try {i+1}" in src or "try {attempt" in src)
        self.assertTrue("stamina remains" in src.lower() or "not stopping" in src.lower())
        self.assertNotIn('raise StopBot("search stopped")', src)
        self.assertNotIn('raise StopBot("refilled 3 times without an attack', src)
        self.assertIn("120 cap", src)


if __name__ == "__main__":
    unittest.main()
