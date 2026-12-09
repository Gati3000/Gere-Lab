import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from Bin.Inquiries import open_inquiry

C1 = "+34600000001"
C2 = "+34600000002"
BMW = "necesito pastillas de freno delanteras para BMW M3 WBSBL92040JR01506"
SEAT = "necesito pastillas de freno delanteras para un Seat Leon 2018"


def make_db(status, last, text):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE inquiries (id INTEGER PRIMARY KEY, contact TEXT, status TEXT, last_message_at TEXT)")
    conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, inquiry_id INTEGER, text TEXT)")
    conn.execute("INSERT INTO inquiries VALUES (1, ?, ?, ?)", (C1, status, last))
    conn.execute("INSERT INTO messages (inquiry_id, text) VALUES (1, ?)", (text,))
    return conn


class TestInquiries(unittest.TestCase):

    def test_same_car_joins(self):
        conn = make_db("new", "2026-12-09T10:00:00", BMW)
        self.assertEqual(open_inquiry(conn, C1, "2026-12-09T10:15:00", 60, BMW), 1)

    def test_different_car_does_not_join(self):
        conn = make_db("new", "2026-12-09T10:00:00", SEAT)
        self.assertIsNone(open_inquiry(conn, C1, "2026-12-09T10:15:00", 60, BMW))

    def test_outside_window(self):
        conn = make_db("new", "2026-12-09T10:00:00", BMW)
        self.assertIsNone(open_inquiry(conn, C1, "2026-12-09T12:00:00", 60, BMW))

    def test_closed_inquiry(self):
        conn = make_db("invoiced", "2026-12-09T10:00:00", BMW)
        self.assertIsNone(open_inquiry(conn, C1, "2026-12-09T10:15:00", 60, BMW))

    def test_other_contact(self):
        conn = make_db("new", "2026-12-09T10:00:00", BMW)
        self.assertIsNone(open_inquiry(conn, C2, "2026-12-09T10:15:00", 60, BMW))

    def test_no_contact(self):
        conn = make_db("new", "2026-12-09T10:00:00", BMW)
        self.assertIsNone(open_inquiry(conn, None, "2026-12-09T10:15:00", 60, BMW))


if __name__ == "__main__":
    unittest.main()
