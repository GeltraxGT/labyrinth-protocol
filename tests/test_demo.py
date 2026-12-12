import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = (WEB / "index.html").read_text(encoding="utf-8")
        cls.script = (WEB / "labyrinth.js").read_text(encoding="utf-8")
        cls.root_index = (ROOT / "index.html").read_text(encoding="utf-8")

    def test_demo_files_exist(self):
        self.assertTrue((WEB / "index.html").is_file())
        self.assertTrue((WEB / "labyrinth.js").is_file())
        self.assertTrue((ROOT / "index.html").is_file())

    def test_no_external_resources(self):
        for name, text in (
            ("web/index.html", self.index),
            ("web/labyrinth.js", self.script),
            ("index.html", self.root_index),
        ):
            with self.subTest(file=name):
                self.assertIsNone(re.search(r"https?://", text))
                self.assertIsNone(re.search(r"""(?:src|href)\s*=\s*["']//""", text))
                self.assertNotIn("@import", text)
                self.assertIsNone(re.search(r"url\(\s*['\"]?https?:", text))
                self.assertNotIn("fonts.googleapis", text)
                self.assertNotIn("cdn", text.lower())

    def test_script_is_the_only_local_script(self):
        self.assertIn('<script src="labyrinth.js"></script>', self.index)

    def test_honest_simulation_label(self):
        for phrase in (
            "In-browser simulation",
            "not byte-identical to the Python implementation",
            "no benchmark",
            "not physical force",
            "Simulation only",
        ):
            self.assertIn(phrase, self.index)

    def test_key_controls_present(self):
        for element_id in (
            "step-btn",
            "run-btn",
            "reset-btn",
            "new-maze-btn",
            "scenario",
            "speed",
        ):
            self.assertIn(f'id="{element_id}"', self.index)
        for label in ("Step", "Run", "Reset", "New maze", "Scenario", "Speed"):
            self.assertIn(label, self.index)
        for scenario in ("static", "shifting", "minotaur"):
            self.assertIn(f'value="{scenario}"', self.index)

    def test_counters_and_status_in_words(self):
        for phrase in (
            "Counters, in words",
            "Steps (moves, including backtracking)",
            "Backtracks",
            "Dead ends found",
            "Breadcrumbs written",
            "Thread length",
            "Thread tension",
            "Walls moved",
            "Outcome:",
            'id="status"',
            "aria-live",
        ):
            self.assertIn(phrase, self.index)
        for phrase in ("Success:", "Failure:", "budget-exhausted", "blocked",
                       "unreachable", "Dead end", "backtracked"):
            self.assertIn(phrase, self.script)

    def test_maze_thread_breadcrumbs_and_minotaur_drawn(self):
        self.assertIn("<canvas", self.index)
        self.assertIn("Ariadne thread", self.index)
        self.assertIn("breadcrumbs", self.index.lower())
        self.assertIn("minotaur", self.index.lower())
        for token in ("breadcrumbs", "thread", "lastDeadEnd", "lastMoved",
                      "wallsMoved", "threadCuts"):
            self.assertIn(token, self.script)

    def test_accessibility_and_loading_state(self):
        self.assertIn("Loading simulation", self.index)
        self.assertIn("prefers-reduced-motion", self.index)
        self.assertIn("prefers-reduced-motion", self.script)
        self.assertIn(":focus-visible", self.index)
        self.assertIn("Keyboard:", self.index)
        self.assertIn("keydown", self.script)
        self.assertIn("aria-label", self.index)
        self.assertIn("@media (max-width:", self.index)

    def test_root_redirects_to_web(self):
        self.assertIn('url=web/', self.root_index)
        self.assertIn('href="web/"', self.root_index)


if __name__ == "__main__":
    unittest.main()
