import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class ScaffoldTests(unittest.TestCase):
    def test_contract_names_all_slices(self):
        text = (ROOT / "CONTRACT.md").read_text(encoding="utf-8")
        for phrase in ("Slice A", "Slice B", "Slice C", "Ariadne", "minotaur"):
            self.assertIn(phrase, text)

    def test_readme_labels_simulation(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Simulation", text)
        self.assertIn("geltraxgt.github.io/labyrinth-protocol", text)


if __name__ == "__main__":
    unittest.main()
