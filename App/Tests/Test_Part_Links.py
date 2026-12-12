import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Bin import Part_Links


class TestPartLinks(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(Part_Links.clean("03L 115-562"), "03L115562")

    def test_build(self):
        links = Part_Links.build("03l-115562")
        self.assertEqual(len(links), 6)
        self.assertIn("q=03L115562", links[0]["url"])

    def test_bad(self):
        for value in ("", "AB", "A" * 40, "ab$cd"):
            with self.assertRaises(ValueError):
                Part_Links.build(value)


if __name__ == "__main__":
    unittest.main()
