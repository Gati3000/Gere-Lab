import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import Bin.Inquiries as Inq

OLD = "2020-01-01T00:00:00"


def run(days, statuses):
    with tempfile.TemporaryDirectory() as d:
        conn = Inq.open_db(Path(d) / "gere.db")
        for i, s in enumerate(statuses, 1):
            conn.execute(
                "INSERT INTO inquiries (id, contact, status, last_message_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)", (i, "+34600000001", s, OLD, OLD, OLD))
        conn.commit()
        cfg = {"inbox_dir": d, "conversation_window_minutes": 60}
        with mock.patch.object(Inq, "retention_days", return_value=days), \
                mock.patch.object(Inq, "read_inbox", return_value=[]), \
                mock.patch.object(Inq, "read_drive_messages", return_value=([], {})):
            Inq.run_once(cfg, conn)
        left = [r["status"] for r in conn.execute("SELECT status FROM inquiries ORDER BY id")]
        conn.close()
        return left


class TestRetention(unittest.TestCase):

    def test_keeps_accepted_and_invoiced(self):
        left = run(1, ["new", "accepted", "invoiced", "rejected"])
        self.assertEqual(left, ["accepted", "invoiced"])

    def test_zero_means_never(self):
        left = run(0, ["new", "accepted", "invoiced", "rejected"])
        self.assertEqual(left, ["new", "accepted", "invoiced", "rejected"])


if __name__ == "__main__":
    unittest.main()
