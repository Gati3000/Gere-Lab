import argparse
import json
import logging
import signal
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from WhatsApp.WA_Extractor import extract
from Bin import Clients, Part_Links
from Paths import DRIVE_MESSAGES
from Messages import retention_days
from Bin import Clients
from Errors import message

# V 0.4 Ready

SEEN = {}
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CONFIG = ROOT / "User" / "Config.yml"
DEFAULTS = {
    "interval_seconds": 10,
    "inbox_dir": "Database/inbox",
    "db_path": "Database/gere.db",
    "conversation_window_minutes": 60,
}
log = logging.getLogger("gere")

REASON_KEYS = {
    "brak VIN": "reviewNoVin",
    "brak VIN, za mało danych o aucie": "reviewNoVinData",
    "brak części": "reviewNoParts",
    "VIN bez części": "reviewNoParts",
    "VIN ma złą długość": "reviewVinLength",
    "VIN ma niedozwolone znaki (I, O, Q)": "reviewVinChars",
    "cyfra kontrolna VIN się nie zgadza": "reviewVinCheck",
    "VIN spoza USA ma nieprawidłowy format": "reviewVinFormat",
    "kilka różnych VIN-ów": "reviewVinMany",
    "kilka referencji, nie wiadomo która": "reviewRefs",
    "zdjęcia do odczytu": "reviewPhotos",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS inquiries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact TEXT,
    vin TEXT,
    vin_valid INTEGER NOT NULL DEFAULT 0,
    request_text TEXT NOT NULL DEFAULT '',
    needs_human INTEGER NOT NULL DEFAULT 1,
    photos TEXT NOT NULL DEFAULT '[]',
    details TEXT NOT NULL DEFAULT '{}',
    reason TEXT,
    extractor_version TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    last_message_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL UNIQUE,
    contact TEXT,
    text TEXT NOT NULL,
    photos TEXT NOT NULL DEFAULT '[]',
    received_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    inquiry_id INTEGER REFERENCES inquiries(id)
);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config():
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        cfg.update(yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {})
    for key in ("inbox_dir", "db_path"):
        p = Path(str(cfg[key])).expanduser()
        cfg[key] = p if p.is_absolute() else ROOT / p
    cfg["interval_seconds"] = max(1, int(cfg["interval_seconds"]))
    cfg["conversation_window_minutes"] = max(1, int(cfg["conversation_window_minutes"]))
    return cfg


def open_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
    if "inquiry_id" not in columns:
        sys.exit("Old database structure. Remove Database/gere.db* and start again.")
    for table in ("messages", "inquiries"):
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if "photos" not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN photos TEXT NOT NULL DEFAULT '[]'")
    if "details" not in {r["name"] for r in conn.execute("PRAGMA table_info(inquiries)")}:
        conn.execute("ALTER TABLE inquiries ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
    conn.commit()
    return conn


def read_inbox(inbox, settle_seconds=2):
    if not inbox.is_dir():
        return []
    found = []
    for path in sorted(inbox.glob("*.txt")):
        try:
            stat = path.stat()
            if time.time() - stat.st_mtime < settle_seconds:
                continue
            text = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            log.warning(message("INQ-001", "%s: %s"), path.name, exc)
            continue
        if not text:
            continue
        contact = path.stem.split("__", 1)[0] if "__" in path.stem else None
        when = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        found.append((path.name, contact, text, when.isoformat(timespec="seconds"), []))
    return found


def read_drive_messages(seen):
    found = []
    keys = {}
    if not DRIVE_MESSAGES.is_dir():
        return found, keys
    for path in sorted(DRIVE_MESSAGES.glob("*.jsonl")):
        try:
            stat = path.stat()
            key = (stat.st_mtime_ns, stat.st_size)
            if seen.get(path.name) == key:
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            log.warning(message("INQ-001", "%s: %s"), path.name, exc)
            continue
        keys[path.name] = key
        for line in lines:
            try:
                m = json.loads(line)
                sender = str(m["from"])
                msg_id = str(m["id"])
                text = str(m["text"]).strip()
                photos = [str(x) for x in (m.get("photos") or [])]
                when = datetime.fromisoformat(m["time"]).astimezone(timezone.utc)
            except (ValueError, KeyError, TypeError):
                continue
            if text or photos:
                found.append((f"{sender}__{msg_id}.txt", sender, text, when.isoformat(timespec="seconds"), photos))
    return found, keys


def car_of(text):
    r = extract(text)
    return r["vin"], r["brand"]


def open_inquiry(conn, contact, received_at, window_minutes, text=""):
    if contact is None:
        return None
    row = conn.execute(
        "SELECT id, last_message_at FROM inquiries WHERE contact = ? AND status NOT IN ('accepted', 'rejected', 'invoiced') "
        "ORDER BY last_message_at DESC, id DESC LIMIT 1", (contact,)).fetchone()
    if row is None:
        return None
    gap = datetime.fromisoformat(received_at) - datetime.fromisoformat(row["last_message_at"])
    if gap > timedelta(minutes=window_minutes):
        return None
    vin, brand = car_of(text)
    vins, brands = set(), set()
    for m in conn.execute("SELECT text FROM messages WHERE inquiry_id = ?", (row["id"],)):
        v, b = car_of(m["text"])
        if v:
            vins.add(v)
        if b:
            brands.add(b)
    if vin and vins and vin not in vins:
        return None
    if brand and brands and brand not in brands:
        return None
    return row["id"]


def reason_key(r, status):
    if status == "photos":
        return "reviewPhotos"
    if r.get("reason"):
        return REASON_KEYS.get(r["reason"], "reviewUnknown")
    return None if r.get("vin_valid") else "reviewNoVin"


def review_list(limit=50):
    path = load_config()["db_path"]
    if not path.exists():
        return []
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, contact, vin, request_text, details, status, last_message_at FROM inquiries "
            "WHERE status IN ('new', 'photos') AND NOT (needs_human = 0 AND vin_valid = 1) "
            "ORDER BY last_message_at DESC, id DESC LIMIT ?", (limit,)).fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        try:
            d = json.loads(row["details"] or "{}")
        except ValueError:
            d = {}
        car = " ".join(str(x) for x in (d.get("brand"), d.get("model"), d.get("year")) if x)
        out.append({"id": row["id"], "contact": row["contact"], "vin": row["vin"], "car": car,
                    "request": row["request_text"], "key": reason_key(d, row["status"]) or "reviewUnknown",
                    "time": row["last_message_at"]})
    return out


def parts_list(limit=30):
    path = load_config()["db_path"]
    if not path.exists():
        return []
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, contact, vin, details, last_message_at FROM inquiries "
            "ORDER BY last_message_at DESC, id DESC LIMIT 200").fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        try:
            d = json.loads(row["details"] or "{}")
        except ValueError:
            continue
        refs = []
        for ref in d.get("references") or []:
            try:
                refs.append({"ref": Part_Links.clean(ref), "links": Part_Links.build(ref)})
            except ValueError:
                continue
        if not refs:
            continue
        car = " ".join(str(x) for x in (d.get("brand"), d.get("model"), d.get("year")) if x)
        out.append({"id": row["id"], "contact": row["contact"], "vin": row["vin"], "car": car,
                    "refs": refs, "time": row["last_message_at"]})
        if len(out) >= limit:
            break
    return out


def ensure_client(contact):
    if not contact:
        return
    try:
        Clients.create_client(contact)
    except ValueError:
        return
    except OSError as exc:
        log.warning(message("INQ-004", str(exc)))


def run_once(cfg, conn):
    new = 0
    days = retention_days()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds") if days else None
    drive, keys = read_drive_messages(SEEN)
    for source_id, contact, text, received_at, photos in read_inbox(cfg["inbox_dir"]) + drive:
        if cutoff and received_at < cutoff:
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO messages (source_id, contact, text, photos, received_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (source_id, contact, text, json.dumps(photos, ensure_ascii=False), received_at, now()))
        new += cur.rowcount
        if cur.rowcount:
            log.info("New message: %s", source_id)
    if cutoff:
        conn.execute("DELETE FROM messages WHERE received_at < ?", (cutoff,))
        conn.execute("DELETE FROM inquiries WHERE last_message_at < ? AND status NOT IN ('accepted', 'invoiced')", (cutoff,))
    conn.commit()
    SEEN.update(keys)

    pending = conn.execute(
        "SELECT id, contact, text, received_at FROM messages WHERE inquiry_id IS NULL "
        "ORDER BY received_at, id").fetchall()
    touched = []
    profiles = set()
    for m in pending:
        if m["contact"] and m["contact"] not in profiles:
            profiles.add(m["contact"])
            try:
                _, created = Clients.create_client(m["contact"])
                if created:
                    log.info("New client profile for %s", m["contact"])
            except (ValueError, OSError) as exc:
                log.warning("Could not create client profile for %s: %s", m["contact"], exc)
        inquiry_id = open_inquiry(conn, m["contact"], m["received_at"], cfg["conversation_window_minutes"], m["text"])
        if inquiry_id is None:
            inquiry_id = conn.execute(
                "INSERT INTO inquiries (contact, last_message_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)", (m["contact"], m["received_at"], now(), now())).lastrowid
            ensure_client(m["contact"])
        conn.execute("UPDATE messages SET inquiry_id = ? WHERE id = ?", (inquiry_id, m["id"]))
        conn.execute("UPDATE inquiries SET last_message_at = MAX(last_message_at, ?) WHERE id = ?",
                     (m["received_at"], inquiry_id))
        if inquiry_id not in touched:
            touched.append(inquiry_id)

    for inquiry_id in touched:
        rows = conn.execute(
            "SELECT text, photos FROM messages WHERE inquiry_id = ? ORDER BY received_at, id",
            (inquiry_id,)).fetchall()
        r = extract("\n".join(row["text"] for row in rows))
        photos = [p for row in rows for p in json.loads(row["photos"] or "[]")]
        status = "new"
        if photos and r["vin"] is None:
            r["needs_human"] = False
            r["reason"] = "zdjęcia do odczytu"
            status = "photos"
        conn.execute(
            "UPDATE inquiries SET vin = ?, vin_valid = ?, request_text = ?, needs_human = ?, "
            "reason = ?, extractor_version = ?, photos = ?, details = ?, "
            "status = CASE WHEN status IN ('new', 'photos') THEN ? ELSE status END, "
            "updated_at = ? WHERE id = ?",
            (r["vin"], int(r["vin_valid"]), r["request_text"], int(r["needs_human"]),
             r["reason"], r["extractor_version"], json.dumps(photos, ensure_ascii=False), json.dumps(r, ensure_ascii=False),
             status, now(), inquiry_id))
        if r["needs_human"]:
            log.info("Inquiry %s needs Gere: %s", inquiry_id, REASON_KEYS.get(r["reason"], "reviewUnknown"))
        else:
            log.info("Inquiry %s: VIN %s", inquiry_id, r["vin"])
    conn.commit()
    return new, len(touched)


def run_loop():
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        cfg = load_config()
        conn = open_db(cfg["db_path"])
    except Exception:
        log.exception(message("INQ-002"))
        raise SystemExit(1)
    log.info("Start. Inbox: %s, interval: %ss", cfg["inbox_dir"], cfg["interval_seconds"])
    while not stop.is_set():
        try:
            cfg = load_config()
            run_once(cfg, conn)
        except Exception:
            log.exception(message("INQ-003", "retrying"))
        stop.wait(cfg["interval_seconds"])
    conn.close()
    log.info("Stopped")


def cmd_list(human_only, limit=50):
    conn = open_db(load_config()["db_path"])
    sql = "SELECT * FROM inquiries" + (" WHERE needs_human = 1" if human_only else "")
    rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    if not rows:
        print("No inquiries.")
        return
    print(f"{'id':>4}  {'contact':<12}  {'human':<5}  {'vin':<17}  {'reason':<34}  text")
    for r in rows:
        text = " ".join(r["request_text"].split())[:40]
        print(f"{r['id']:>4}  {(r['contact'] or '-')[:12]:<12}  "
              f"{'yes' if r['needs_human'] else 'no':<5}  {(r['vin'] or '-'):<17}  "
              f"{(r['reason'] or '')[:34]:<34}  {text}")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("once")
    sub.add_parser("run")
    p = sub.add_parser("list")
    p.add_argument("--human", action="store_true")
    p = sub.add_parser("extract")
    p.add_argument("text")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.cmd == "run":
        run_loop()
    elif args.cmd == "once":
        cfg = load_config()
        conn = open_db(cfg["db_path"])
        new, done = run_once(cfg, conn)
        print(f"New messages: {new}, updated inquiries: {done}")
    elif args.cmd == "list":
        cmd_list(args.human)
    elif args.cmd == "extract":
        print(json.dumps(extract(args.text), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
