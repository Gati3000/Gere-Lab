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

    def test_greeting_removed_per_message(self):
        r = extract("Hola, necesito pastillas de freno delanteras para un Seat Leon 2018\nBuenos dias compañero, necesito discos de freno delanteros BMW M3 " + BMW)
        text = r["request_text"].lower()
        self.assertNotIn("buenos", text)
        self.assertNotIn("compañero", text)
        self.assertFalse(text.startswith("hola"))

    def test_no_vin(self):
        r = extract("necesito pastillas de freno delanteras para un Seat Leon 2018")
        self.assertIsNone(r["vin"])
        self.assertFalse(r["vin_valid"])

    def test_vin_without_part(self):
        r = extract(BMW)
        self.assertTrue(r["needs_human"])

    def test_words_do_not_make_second_vin(self):
        r = extract("Necesito pastillas de freno delanteras y los discos para un BMW M3 E46 del 2002. El bastidor es " + BMW + ". Gracias!")
        self.assertEqual(r["vin"], BMW)
        self.assertIsNone(r["reason"])
        self.assertEqual((r["brand"], r["model"], r["year"]), ("BMW", "M3 E46", 2002))
        self.assertEqual({p["name"] for p in r["parts"]}, {"brake pads", "brake disc"})

    def test_spaced_vins_still_work(self):
        self.assertEqual(extract("bastidor WBS BL9 204 0JR 01506 pastillas")["vin"], BMW)
        self.assertIsNotNone(extract("VIN: WVW-ZZZ-3CZ-9E-123456 pastillas de freno")["vin"])

    def test_discos_alone(self):
        r = extract("Pastillas y discos delanteros BMW E46 2002, bastidor " + BMW)
        self.assertEqual({p["name"] for p in r["parts"]}, {"brake pads", "brake disc"})
        r = extract("BMW M3 E46 del 2002 sin bastidor, necesito discos")
        self.assertEqual([p["name"] for p in r["parts"]], ["brake disc"])

    def test_greeting_with_vocative_removed(self):
        r = extract("Buenos dias compañero, necesito discos freno delanteros BMW M3 E46 " + BMW)
        self.assertTrue(r["request_text"].lower().startswith("necesito"))

    def test_greeting_removed(self):
        for text in ("Buenos dias compañero, necesito discos", "Hola que tal, necesito discos", "Buenas tardes amigo! necesito discos"):
            self.assertEqual(extract(text)["request_text"], "necesito discos")


if __name__ == "__main__":
    unittest.main()
