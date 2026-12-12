import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tempfile
from unittest import mock
import Bin.Inquiries as Inq
import Bin.Clients as Cli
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


class TestClientProfile(unittest.TestCase):

    def run_messages(self, contacts):
        with tempfile.TemporaryDirectory() as d:
            clients = Path(d) / "Clients"
            conn = Inq.open_db(Path(d) / "gere.db")
            for i, c in enumerate(contacts, 1):
                conn.execute(
                    "INSERT INTO messages (source_id, contact, text, received_at, created_at) VALUES (?, ?, ?, ?, ?)",
                    (f"m{i}", c, BMW, "2026-12-09T10:00:00", "2026-12-09T10:00:00"))
            conn.commit()
            cfg = {"inbox_dir": d, "conversation_window_minutes": 60}
            with mock.patch.object(Cli, "DRIVE_CLIENTS", clients), \
                    mock.patch.object(Inq, "retention_days", return_value=0), \
                    mock.patch.object(Inq, "read_inbox", return_value=[]), \
                    mock.patch.object(Inq, "read_drive_messages", return_value=([], {})):
                Inq.run_once(cfg, conn)
                Inq.run_once(cfg, conn)
                ids = Cli.list_ids()
                profiles = [Cli.read_client(i) for i in ids]
            conn.close()
            return profiles

    def test_profile_created_on_first_message(self):
        profiles = self.run_messages([C1])
        self.assertEqual(len(profiles), 1)
        self.assertEqual(profiles[0]["status"], "incomplete")
        self.assertEqual(profiles[0]["whatsapp"], C1)

    def test_same_number_one_profile(self):
        self.assertEqual(len(self.run_messages([C1, C1])), 1)

    def test_two_numbers_two_profiles(self):
        self.assertEqual(len(self.run_messages([C1, C2])), 2)

    def test_bad_number_does_not_crash(self):
        self.assertEqual(self.run_messages(["abc"]), [])


if __name__ == "__main__":
    unittest.main()
