import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from WhatsApp.WA_Extractor import extract

BMW = "WBSBL92040JR01506"
US = "1HGCM82633A004352"
US_BAD = "1HGCM82643A004352"


class TestWAExtractor(unittest.TestCase):

    def test_european_vin_accepted(self):
        r = extract("necesito discos de freno delanteros BMW M3 " + BMW)
        self.assertEqual(r["vin"], BMW)
        self.assertTrue(r["vin_valid"])
        self.assertFalse(r["needs_human"])

    def test_us_vin_valid(self):
        r = extract("pastillas de freno delanteras " + US)
        self.assertEqual(r["vin_check"], "us-checksum")
        self.assertTrue(r["vin_valid"])

    def test_us_vin_bad_check_digit(self):
        r = extract("pastillas de freno delanteras " + US_BAD)
        self.assertTrue(r["needs_human"])
        self.assertFalse(r["vin_valid"])

    def test_two_vins_need_human(self):
        r = extract("discos para " + BMW + " y " + US)
        self.assertTrue(r["needs_human"])
        self.assertIsNone(r["vin"])

    def test_no_vin(self):
        r = extract("necesito pastillas de freno delanteras para un Seat Leon 2018")
        self.assertIsNone(r["vin"])
        self.assertFalse(r["vin_valid"])

    def test_vin_without_part(self):
        r = extract(BMW)
        self.assertTrue(r["needs_human"])


if __name__ == "__main__":
    unittest.main()
