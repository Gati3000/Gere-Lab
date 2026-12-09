import ast
import re
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "Web-Ui" / "Bin" / "Web-Ui.py"


def load_mask():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "REPORT_MASK" for t in node.targets):
            return eval(compile(ast.Expression(node.value), str(SOURCE), "eval"), {"re": re})
    raise RuntimeError("REPORT_MASK not found")


def mask(text):
    for pattern, repl in load_mask():
        text = pattern.sub(repl, text)
    return text


class TestReportMask(unittest.TestCase):

    def test_password(self):
        self.assertNotIn("Sekret123", mask("password: Sekret123"))

    def test_token(self):
        self.assertNotIn("abc123def", mask("token=abc123def"))

    def test_api_key(self):
        self.assertNotIn("XYZ987", mask("api_key=XYZ987"))

    def test_env_style_token(self):
        self.assertNotIn("ghp_abc123", mask("GITHUB_TOKEN=ghp_abc123"))

    def test_env_style_api_key(self):
        self.assertNotIn("abc123", mask("WAHA_API_KEY=abc123"))

    def test_bearer(self):
        self.assertNotIn("abc123tokenvalue", mask("Authorization: Bearer abc123tokenvalue"))

    def test_phone(self):
        self.assertNotIn("600 000 001", mask("kontakt +34 600 000 001"))

    def test_vin(self):
        self.assertNotIn("WBSBL92040JR01506", mask("VIN WBSBL92040JR01506"))

    def test_email(self):
        self.assertNotIn("jan@example.com", mask("mail jan@example.com"))

    def test_plain_text_untouched(self):
        self.assertEqual(mask("Lab verify OK"), "Lab verify OK")


if __name__ == "__main__":
    unittest.main()
