import http.server, socketserver, sys, posixpath, urllib.parse, urllib.request, urllib.error, json, os, yaml, signal, socket, subprocess, threading, time, re, shlex
import smtplib, ssl
from email.message import EmailMessage
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from Paths import WEB_UI_UI, WEB_UI_BIN, LANGUAGE, WEB_CONFIG, INDEXES, BIN, WEB_HOST, WEB_PORT, ROOT, MAINTENANCE, VERIFY, VENV, logs_dir, invoices_dir
from Messages import prune, read_messages, retention_days
from Releases import RELEASES
from Errors import message as error_message
sys.path.insert(0, str(BIN))
import Invoices
import Inquiries
import Clients
import sqlite3

# V 0.4 Ready

PORT = WEB_PORT
ROUTES = {"Ui": WEB_UI_UI, "Bin": WEB_UI_BIN, "Language": LANGUAGE}
MAX_BODY = 64 * 1024
MAX_LINKS = 200
MASK = "********"
TEST_TIMEOUT = 5
WHATSAPP_FIELDS = {
    "cloud_api": {
        "enabled": (bool, False), "host": (str, False), "port": (int, False), "path": (str, False), "phone_number_id": (str, False),
        "verify_token": (str, True), "app_secret": (str, True), "access_token": (str, True),
    },
    "bridge": {
        "enabled": (bool, False), "url": (str, False), "session": (str, False), "api_key": (str, True),
        "host": (str, False), "port": (int, False), "path": (str, False), "hmac_key": (str, True),
    },
    "provider": {"enabled": (bool, False), "account_id": (str, False), "sender_number": (str, False), "auth_token": (str, True)},
}


def read_config(path=WEB_CONFIG):
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def write_config(cfg, path=WEB_CONFIG):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    os.replace(part, path)


def whatsapp_snapshot(cfg):
    saved = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
    return json.dumps({s: v for s, v in saved.items() if v}, sort_keys=True)


def services_view(cfg):
    services = cfg.get("services") if isinstance(cfg.get("services"), dict) else {}
    return {"flaresolverr_url": str(services.get("flaresolverr_url") or "")}


def whatsapp_view(cfg):
    saved = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
    out = {}
    for section, fields in WHATSAPP_FIELDS.items():
        values = saved.get(section) if isinstance(saved.get(section), dict) else {}
        out[section] = {}
        for name, (kind, secret) in fields.items():
            value = values.get(name)
            if kind is bool:
                out[section][name] = value is True
            elif value in (None, ""):
                out[section][name] = ""
            else:
                out[section][name] = MASK if secret else value
    return out


def whatsapp_missing(cfg):
    saved = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
    cloud = saved.get("cloud_api") if isinstance(saved.get("cloud_api"), dict) else {}
    bridge = saved.get("bridge") if isinstance(saved.get("bridge"), dict) else {}
    out = []
    if cloud.get("enabled") is True:
        out += [name for name in ("verify_token", "app_secret") if not cloud.get(name)]
    if bridge.get("enabled") is True:
        out += [name for name in ("url", "hmac_key") if not bridge.get(name)]
    return out


def whatsapp_merge(cfg, incoming):
    if not isinstance(cfg.get("whatsapp"), dict):
        cfg["whatsapp"] = {}
    for section, fields in WHATSAPP_FIELDS.items():
        sent = incoming.get(section)
        if not isinstance(sent, dict):
            continue
        if not isinstance(cfg["whatsapp"].get(section), dict):
            cfg["whatsapp"][section] = {}
        target = cfg["whatsapp"][section]
        for name, (kind, secret) in fields.items():
            if name not in sent:
                continue
            if kind is bool:
                target[name] = sent[name] is True
                continue
            value = str(sent[name]).strip()
            if secret and value == MASK:
                continue
            if value == "":
                target.pop(name, None)
                continue
            converted = kind(value)
            if name == "port" and not 1 <= converted <= 65535:
                raise ValueError("port out of range")
            if name == "path" and not converted.startswith("/"):
                raise ValueError("path must start with /")
            target[name] = converted


TEST_REQUIRED = {
    "cloud_api": ("phone_number_id", "access_token"),
    "bridge": ("url",),
    "provider": ("account_id", "auth_token", "sender_number"),
}


def http_check(url, headers):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TEST_TIMEOUT):
            return "waTestOk"
    except urllib.error.HTTPError as e:
        return "waTestBadKey" if e.code in (400, 401, 403) else "waTestFail"
    except (urllib.error.URLError, OSError, ValueError):
        return "waTestNoConn"


def bridge_check(values):
    base = str(values["url"]).strip().rstrip("/")
    if urllib.parse.urlparse(base).scheme not in ("http", "https"):
        return "waTestMissing"
    session = urllib.parse.quote(str(values.get("session") or "default"), safe="")
    headers = {"X-Api-Key": str(values["api_key"])} if values.get("api_key") else {}
    req = urllib.request.Request(base + "/api/sessions/" + session, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TEST_TIMEOUT) as r:
            data = json.loads(r.read(65536).decode("utf-8"))
    except urllib.error.HTTPError as e:
        return "waTestBadKey" if e.code in (401, 403) else "waTestFail"
    except (urllib.error.URLError, OSError, ValueError):
        return "waTestNoConn"
    status = str(data.get("status", "")).upper() if isinstance(data, dict) else ""
    if status == "WORKING":
        return "waTestOk"
    if status == "SCAN_QR_CODE":
        return "waTestScan"
    return "waTestStopped"


def bridge_restart(base, session, headers):
    req = urllib.request.Request(base + "/api/sessions/" + session + "/restart", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TEST_TIMEOUT):
            pass
    except (urllib.error.URLError, OSError, ValueError):
        pass


def bridge_qr(values):
    base = str(values.get("url") or "").strip().rstrip("/")
    if urllib.parse.urlparse(base).scheme not in ("http", "https"):
        return {"code": "waTestMissing"}
    session = urllib.parse.quote(str(values.get("session") or "default"), safe="")
    headers = {"Accept": "application/json"}
    if values.get("api_key"):
        headers["X-Api-Key"] = str(values["api_key"])
    if bridge_check(values) == "waTestStopped":
        bridge_restart(base, session, headers)
    req = urllib.request.Request(base + "/api/" + session + "/auth/qr", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TEST_TIMEOUT) as r:
            data = json.loads(r.read(1048576).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return {"code": "waTestBadKey"}
        return {"code": bridge_check(values)}
    except (urllib.error.URLError, OSError, ValueError):
        return {"code": "waTestNoConn"}
    mime = str(data.get("mimetype", "")) if isinstance(data, dict) else ""
    image = str(data.get("data", "")) if isinstance(data, dict) else ""
    if mime not in ("image/png", "image/jpeg") or not image or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=" for c in image):
        return {"code": "waTestFail"}
    return {"code": "waTestScan", "qr": "data:" + mime + ";base64," + image}


def whatsapp_test(cfg, section):
    saved = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
    values = saved.get(section) if isinstance(saved.get(section), dict) else {}
    if any(not values.get(name) for name in TEST_REQUIRED[section]):
        return "waTestMissing"
    if section == "cloud_api":
        url = "https://graph.facebook.com/" + urllib.parse.quote(str(values["phone_number_id"]), safe="")
        return http_check(url, {"Authorization": "Bearer " + str(values["access_token"])})
    if section == "bridge":
        return bridge_check(values)
    return "waTestFilled"


def clean_link(data):
    name = str(data.get("name", "")).strip()[:80]
    url = str(data.get("url", "")).strip()[:500]
    desc = str(data.get("desc", "")).strip()[:200]
    parts = urllib.parse.urlparse(url)
    if not name or parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("bad link")
    return {"name": name, "url": url, "desc": desc}


def links_list(cfg):
    out = []
    for item in cfg.get("links") or []:
        try:
            out.append(clean_link(item))
        except (ValueError, AttributeError):
            continue
    return out


def invoice_route(path):
    parts = path.strip("/").split("/")
    if len(parts) == 4 and parts[:2] == ["api", "invoices"] and parts[3] in ("approve", "reject"):
        return parts[2], parts[3]
    return None


def port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def channel_status(cfg):
    saved = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
    last = {}
    for m in read_messages(retention_days(cfg), 500):
        channel = m.get("channel")
        if channel and channel not in last:
            last[channel] = str(m.get("time") or "")
    out = {}
    for name, default in (("cloud_api", 8081), ("bridge", 8082)):
        values = saved.get(name) if isinstance(saved.get(name), dict) else {}
        try:
            port = int(values.get("port") or default)
        except (TypeError, ValueError):
            port = default
        enabled = values.get("enabled") is True
        out[name] = {"enabled": enabled, "listening": enabled and port_open(port), "last": last.get(name, "")}
    return out


UPDATE_ARGS = {"Main": ["update"], "Beta": ["update", "-b"]}
UPDATE_STEPS = (("Sprawdzam", 10), ("Znaleziono zmiany", 30), ("Running Update.py", 60), ("Updated to", 85))
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
JOBS = {}
JOBS_LOCK = threading.Lock()
VERIFY_TIMEOUT = 180
GIT_TIMEOUT = 25
UPDATE_STALE = 900


def section(cfg, name):
    value = cfg.get(name)
    return value if isinstance(value, dict) else {}


def invoices_view(cfg):
    raw = str(section(cfg, "invoices").get("dir") or "")
    return {"delay_minutes": Invoices.delay_minutes(cfg), "dir": raw, "effective": str(invoices_dir(raw))}


def logs_view(cfg):
    raw = str(section(cfg, "logs").get("dir") or "")
    return {"dir": raw, "effective": str(logs_dir(raw))}


def report_view(cfg):
    saved = section(cfg, "report")
    return {name: str(saved.get(name, "")) for name in ("smtp_host", "smtp_port", "hour")}


def report_hour():
    try:
        return int(section(read_config(), "report").get("hour", REPORT_HOUR))
    except (OSError, ValueError, TypeError, yaml.YAMLError):
        return REPORT_HOUR


def lab_python():
    python = VENV / "bin" / "python"
    return str(python) if python.exists() else sys.executable


REPORT_MASK = (
    (re.compile(r"(?i)(?<![A-Za-z])(token|secret|password|passwd|api[_ -]?key|hmac[_ -]?key|verify[_ -]?token|hasło)\b\s*[:=]\s*\S+"), r"\1=***"),
    (re.compile(r"(?i)\bbearer\s+[\w.~+/=-]+"), "bearer ***"),
    (re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b"), "***VIN***"),
    (re.compile(r"\+?\d[\d ]{7,14}\d"), "***TEL***"),
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "***EMAIL***"),
)


def report_text():
    lines = []
    logs = sorted(logs_dir().glob("Log_Verify_*.log"))
    if logs:
        for line in logs[-1].read_text(encoding="utf-8", errors="replace").splitlines():
            if any(k in line for k in ("Error ", "fix:", "FAIL", "WARN")):
                lines.append(line)
    lab = logs_dir() / "lab.log"
    if lab.is_file():
        lines += ["--- lab.log ---"] + lab.read_text(encoding="utf-8", errors="replace").splitlines()[-50:]
    text = "\n".join(lines) or "Brak wyników Lab verify i lab.log."
    for pattern, repl in REPORT_MASK:
        text = pattern.sub(repl, text)
    return text


REPORT_DIR = WEB_CONFIG.parent / "Reports"
REPORT_QUEUE = REPORT_DIR / "queue.jsonl"
REPORT_STATE = REPORT_DIR / "state.json"
REPORT_HOUR = 7
REPORT_RETRY = 1800
REPORT_MAX_QUEUE = 50
REPORT_TO = "gatiserver3000@gmail.com"


def queue_rows():
    try:
        return [json.loads(line) for line in REPORT_QUEUE.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        return []


def queue_add(description):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "description": description}
    with REPORT_QUEUE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def logs_for_digest():
    lines = []
    logs = sorted(logs_dir().glob("Log_Verify_*.log"))
    if logs:
        lines += [l for l in logs[-1].read_text(encoding="utf-8", errors="replace").splitlines() if any(k in l for k in ("Error ", "fix:", "FAIL", "WARN"))]
    lab = logs_dir() / "lab.log"
    if lab.is_file():
        lines += ["--- lab.log (ostatnie 200 linii) ---"] + lab.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
    text = "\n".join(lines) or "Brak logów."
    for pattern, repl in REPORT_MASK:
        text = pattern.sub(repl, text)
    return text


def plain_text(value):
    if isinstance(value, (list, tuple)):
        return ", ".join(str(x) for x in value)
    return "" if value is None else str(value)


def clients_view():
    out = []
    for client_id in Clients.list_ids():
        client = Clients.read_client(client_id)
        if client is None:
            continue
        addresses = [", ".join(plain_text(v) for v in a.values() if v not in (None, "") and not isinstance(v, bool)) for a in Clients.read_addresses(client_id)]
        out.append({"id": client_id, "client": {k: plain_text(v) for k, v in client.items()}, "addresses": addresses,
                    "purchases": len(Clients.read_purchases(client_id)), "shipments": len(Clients.read_shipments(client_id))})
    return out


def rejections_text():
    lines = [f"{i.get('id', '')} | {i.get('decided', '')} | {i.get('reject_reason', '')}" for i in Invoices.list_invoices("rejected")[:50] if i.get("reject_reason")]
    text = "\n".join(lines)
    for pattern, repl in REPORT_MASK:
        text = pattern.sub(repl, text)
    return text


def send_digest(rows):
    cfg = read_config(WEB_CONFIG).get("report") or {}
    to = cfg.get("to") or REPORT_TO
    sender = cfg.get("from") or to
    password = (WEB_CONFIG.parent / "SMTP.txt").read_text(encoding="utf-8").strip()
    parts = [f"[{r.get('time', '')}]\n{r.get('description', '')}" for r in rows]
    body = "\n\n".join(parts) + "\n\n" + logs_for_digest()
    for pattern, repl in REPORT_MASK:
        body = pattern.sub(repl, body)
    name = "report_" + time.strftime("%d_%m_%Y") + ".txt"
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / name).write_text(body, encoding="utf-8")
    msg = EmailMessage()
    msg["Subject"] = f"Gere Lab - zgłoszenia ({len(rows)})"
    msg["From"] = sender
    msg["To"] = to
    msg.set_content(f"Zgłoszenia: {len(rows)}. Raport w załączniku: {name}")
    msg.add_attachment(body.encode("utf-8"), maintype="text", subtype="plain", filename=name)
    rejected = rejections_text()
    if rejected:
        msg.add_attachment(rejected.encode("utf-8"), maintype="text", subtype="plain", filename="rejected_" + time.strftime("%d_%m_%Y") + ".txt")
    with smtplib.SMTP_SSL(cfg.get("smtp_host", "smtp.gmail.com"), int(cfg.get("smtp_port", 465)), timeout=30, context=ssl.create_default_context()) as s:
        s.login(sender, password)
        s.send_message(msg)


def report_loop():
    while True:
        try:
            state = json.loads(REPORT_STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        now = time.localtime()
        today = time.strftime("%Y-%m-%d", now)
        if now.tm_hour >= report_hour() and state.get("sent") != today:
            try:
                rows = queue_rows()
                if rows:
                    send_digest(rows)
                    REPORT_QUEUE.unlink(missing_ok=True)
                REPORT_DIR.mkdir(parents=True, exist_ok=True)
                REPORT_STATE.write_text(json.dumps({"sent": today}), encoding="utf-8")
            except (OSError, ValueError, smtplib.SMTPException):
                time.sleep(REPORT_RETRY)
                continue
        time.sleep(60)



def verify_work(job):
    lines, code = [], 2
    try:
        r = subprocess.run([lab_python(), str(VERIFY)], capture_output=True, text=True, timeout=VERIFY_TIMEOUT, cwd=str(ROOT))
        lines = [ANSI.sub("", line) for line in r.stdout.splitlines() if line.strip()]
        code = r.returncode
    except (OSError, subprocess.TimeoutExpired):
        pass
    logs = sorted(logs_dir().glob("Log_Verify_*.log"))
    with JOBS_LOCK:
        job.update(running=False, lines=lines[-200:], code=code, log=str(logs[-1]) if logs else "")


def verify_start():
    with JOBS_LOCK:
        job = JOBS.get("test")
        if job and job["running"]:
            return False
        job = JOBS["test"] = {"running": True, "lines": [], "code": None, "log": ""}
    threading.Thread(target=verify_work, args=(job,), daemon=True).start()
    return True


def verify_status():
    with JOBS_LOCK:
        job = JOBS.get("test")
        return dict(job) if job else {"running": False, "lines": [], "code": None, "log": ""}


def git_out(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "git failed")
    return r.stdout.strip()


def update_check():
    branch = git_out("rev-parse", "--abbrev-ref", "HEAD")
    if not branch or branch == "HEAD" or branch not in UPDATE_ARGS:
        return {"state": "unsupported", "branch": branch}
    git_out("fetch", "--quiet", "origin", branch)
    count = int(git_out("rev-list", "--count", "HEAD..origin/" + branch) or 0)
    return {"state": "available" if count else "current", "branch": branch, "count": count}


def update_status():
    folder = logs_dir()
    log, done = folder / "Log_Update.log", folder / "Log_Update.exit"
    try:
        if done.exists():
            code = int(done.read_text(encoding="utf-8").strip() or 1)
            tail = ANSI.sub("", log.read_text(encoding="utf-8", errors="replace")).splitlines()[-4:] if log.exists() else []
            return {"state": "done" if code == 0 else "failed", "progress": 100 if code == 0 else 0, "tail": tail}
        if log.exists() and time.time() - log.stat().st_mtime < UPDATE_STALE:
            text = ANSI.sub("", log.read_text(encoding="utf-8", errors="replace"))
            progress = 5
            for marker, value in UPDATE_STEPS:
                if marker in text:
                    progress = value
            return {"state": "running", "progress": progress}
    except (OSError, ValueError):
        pass
    return {"state": "idle", "progress": 0}


def update_start():
    if update_status()["state"] == "running":
        return "busy"
    args = UPDATE_ARGS.get(git_out("rev-parse", "--abbrev-ref", "HEAD"))
    if args is None:
        return "unsupported"
    folder = logs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    log, done = folder / "Log_Update.log", folder / "Log_Update.exit"
    done.unlink(missing_ok=True)
    log.write_text("", encoding="utf-8")
    command = shlex.quote(str(MAINTENANCE / "Lab")) + " " + " ".join(args) + " > " + shlex.quote(str(log)) + " 2>&1; echo $? > " + shlex.quote(str(done))
    subprocess.Popen(["sh", "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(ROOT), start_new_session=True)
    return "started"


def release_version():
    try:
        for line in git_out("log", "-50", "--format=%s").splitlines():
            m = re.match(r"V\s*(\d+(?:\.\d+)+)", line.strip())
            if m:
                return m.group(1)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        pass
    return None


def release_key(version):
    return ".".join(version.split(".")[:2]) if version else None


def release_view():
    version = release_version()
    key = release_key(version)
    notes = RELEASES.get(key)
    seen = str(section(read_config(), "release").get("seen") or "")
    return {"version": version, "show": bool(notes) and seen != key, "notes": notes or {}}


def release_seen():
    key = release_key(release_version())
    if not key:
        return
    cfg = read_config()
    cfg["release"] = {**section(cfg, "release"), "seen": key}
    write_config(cfg)


def auto_update_on(cfg):
    return section(cfg, "jobs").get("autoupdate", True) is not False


def auto_update_tick():
    try:
        if not auto_update_on(read_config()) or update_status()["state"] == "running":
            return 3600
        if update_check()["state"] != "available" or git_out("status", "--porcelain", "--untracked-files=no"):
            return 86400
        return 86400 if update_start() in ("started", "busy") else 3600
    except (OSError, RuntimeError, ValueError, yaml.YAMLError, subprocess.TimeoutExpired):
        return 3600


def auto_update_loop():
    time.sleep(300)
    while True:
        time.sleep(auto_update_tick())


class H(http.server.SimpleHTTPRequestHandler):
    timeout = 15

    def translate_path(self, path):
        path = posixpath.normpath(urllib.parse.unquote(urllib.parse.urlparse(path).path))
        parts = [p for p in path.split("/") if p and p not in (".", "..")]
        if not parts or parts[0] not in ROUTES:
            return str(WEB_UI_UI / "__not_found__")
        if parts[0] == "Bin" and parts[1:] != ["Common.js"]:
            return str(WEB_UI_UI / "__not_found__")
        return str(ROUTES[parts[0]].joinpath(*parts[1:]))

    def list_directory(self, path):
        self.send_error(404, "Not found")
        return None

    def send_error(self, code, message=None, explain=None):
        if code != 404 or self.command != "GET" or self.path.startswith("/api/"):
            return super().send_error(code, message, explain)
        body = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'><title>404</title>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<link rel='stylesheet' href='/Ui/Themes.css'></head><body>"
            "<div class='window' style='margin:12vh auto;max-width:420px;padding:24px;gap:14px'>"
            "<h2 style='padding:0;background:none;border:0'>" + error_message("WEB-005") + "</h2>"
            "<div><a class='btn primary' href='/Ui/Home.html'>Home</a></div></div></body></html>"
        ).encode("utf-8")
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urllib.parse.urlparse(self.path).path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if self.path in ("/", ""):
            self.send_response(302)
            self.send_header("Location", "/Ui/Home.html")
            self.end_headers()
            return
        if urllib.parse.urlparse(self.path).path == "/api/config":
            try:
                cfg = read_config()
                return self.send_json(200, {"whatsapp": whatsapp_view(cfg), "messages": {"retention_days": retention_days(cfg)}, "invoices": invoices_view(cfg), "services": services_view(cfg), "logs": logs_view(cfg), "report": report_view(cfg), "jobs": {"autoupdate": auto_update_on(cfg)}})
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Config read failed")
        if urllib.parse.urlparse(self.path).path == "/api/status":
            try:
                cfg = read_config()
                return self.send_json(200, {"channels": channel_status(cfg), "missing": whatsapp_missing(cfg)})
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Status read failed")
        if urllib.parse.urlparse(self.path).path == "/api/bridge/qr":
            try:
                cfg = read_config()
                saved = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
                values = saved.get("bridge") if isinstance(saved.get("bridge"), dict) else {}
                return self.send_json(200, bridge_qr(values))
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Config read failed")
        if urllib.parse.urlparse(self.path).path == "/api/lab/test":
            return self.send_json(200, verify_status())
        if urllib.parse.urlparse(self.path).path == "/api/lab/update/status":
            return self.send_json(200, update_status())
        if urllib.parse.urlparse(self.path).path == "/api/lab/update":
            try:
                return self.send_json(200, update_check())
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
                return self.send_json(200, {"state": "error"})
        if urllib.parse.urlparse(self.path).path == "/api/messages":
            try:
                return self.send_json(200, {"messages": read_messages(retention_days())})
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Messages read failed")
        if urllib.parse.urlparse(self.path).path == "/api/release":
            try:
                return self.send_json(200, release_view())
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Release read failed")
        if urllib.parse.urlparse(self.path).path == "/api/links":
            try:
                return self.send_json(200, {"links": links_list(read_config(INDEXES))})
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Links read failed")
        if urllib.parse.urlparse(self.path).path == "/api/report":
            return self.send_json(200, {"text": report_text()})
        if urllib.parse.urlparse(self.path).path == "/api/clients":
            try:
                return self.send_json(200, {"clients": clients_view()})
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Clients read failed")
        if urllib.parse.urlparse(self.path).path == "/api/parts":
            try:
                return self.send_json(200, {"parts": Inquiries.parts_list()})
            except (OSError, sqlite3.Error):
                return self.send_error(500, "Parts read failed")
        if urllib.parse.urlparse(self.path).path == "/api/review":
            try:
                return self.send_json(200, {"review": Inquiries.review_list()})
            except (OSError, sqlite3.Error):
                return self.send_error(500, "Review read failed")
        if urllib.parse.urlparse(self.path).path == "/api/invoices":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            status = (query.get("status") or [None])[0]
            if status is not None and status not in Invoices.STATUSES:
                return self.send_error(400)
            try:
                return self.send_json(200, {"invoices": Invoices.list_invoices(status)})
            except OSError:
                return self.send_error(500, "Invoices read failed")
        super().do_GET()

    def read_json(self):
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self.send_error(415)
            return None
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return None
        if length <= 0 or length > MAX_BODY:
            self.send_error(400)
            return None
        try:
            return json.loads(self.rfile.read(length))
        except ValueError:
            self.send_error(400)
            return None

    def save_config(self, data):
        try:
            cfg = read_config()
            before = whatsapp_snapshot(cfg)
            whatsapp_merge(cfg, data["whatsapp"])
            restart = whatsapp_snapshot(cfg) != before
            messages = data.get("messages")
            if isinstance(messages, dict) and "retention_days" in messages:
                days = int(str(messages["retention_days"]).strip() or 0)
                if days < 0:
                    raise ValueError("retention_days < 0")
                if not isinstance(cfg.get("messages"), dict):
                    cfg["messages"] = {}
                cfg["messages"]["retention_days"] = days
            invoices = data.get("invoices")
            if isinstance(invoices, dict) and "delay_minutes" in invoices:
                minutes = int(str(invoices["delay_minutes"]).strip() or 0)
                if not 0 <= minutes <= 1440:
                    raise ValueError("delay_minutes out of range")
                if not isinstance(cfg.get("invoices"), dict):
                    cfg["invoices"] = {}
                cfg["invoices"]["delay_minutes"] = minutes
            if isinstance(invoices, dict) and "dir" in invoices:
                value = str(invoices["dir"]).strip()
                if len(value) > 300 or "\x00" in value:
                    raise ValueError("invoices dir")
                try:
                    invoices_dir(value).mkdir(parents=True, exist_ok=True)
                except OSError:
                    raise ValueError("invoices dir not writable")
                cfg["invoices"] = {**section(cfg, "invoices"), "dir": value}
            logs = data.get("logs")
            if isinstance(logs, dict) and "dir" in logs:
                value = str(logs["dir"]).strip()
                if len(value) > 300 or "\x00" in value:
                    raise ValueError("logs dir")
                try:
                    logs_dir(value).mkdir(parents=True, exist_ok=True)
                except OSError:
                    raise ValueError("logs dir not writable")
                cfg["logs"] = {**section(cfg, "logs"), "dir": value}
            jobs = data.get("jobs")
            if isinstance(jobs, dict) and isinstance(jobs.get("autoupdate"), bool):
                cfg["jobs"] = {**section(cfg, "jobs"), "autoupdate": jobs["autoupdate"]}
            report = data.get("report")
            if isinstance(report, dict):
                saved = dict(section(cfg, "report"))
                for name, low, high in (("smtp_host", None, None), ("smtp_port", 1, 65535), ("hour", 0, 23)):
                    if name not in report:
                        continue
                    value = str(report[name]).strip()
                    if not value:
                        saved.pop(name, None)
                        continue
                    if low is None:
                        if len(value) > 200 or " " in value:
                            raise ValueError(name)
                        saved[name] = value
                    else:
                        if not low <= int(value) <= high:
                            raise ValueError(name)
                        saved[name] = int(value)
                cfg["report"] = saved
            services = data.get("services")
            if isinstance(services, dict) and "flaresolverr_url" in services:
                url = str(services["flaresolverr_url"]).strip()
                parsed = urllib.parse.urlparse(url)
                if url and (len(url) > 200 or parsed.scheme not in ("http", "https") or not parsed.netloc or " " in url):
                    raise ValueError("flaresolverr_url invalid")
                if not isinstance(cfg.get("services"), dict):
                    cfg["services"] = {}
                cfg["services"]["flaresolverr_url"] = url
        except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
            return self.send_error(400)
        try:
            write_config(cfg)
        except OSError:
            return self.send_error(500, "Config write failed")
        removed = prune(retention_days(cfg))
        self.send_json(200, {"whatsapp": whatsapp_view(cfg), "messages": {"retention_days": retention_days(cfg), "removed": len(removed)}, "invoices": invoices_view(cfg), "services": services_view(cfg), "logs": logs_view(cfg), "report": report_view(cfg), "jobs": {"autoupdate": auto_update_on(cfg)}, "restart": restart, "missing": whatsapp_missing(cfg)})

    def send_report_mail(self, data):
        desc = str(data.get("description") or "").strip()
        if not desc:
            return self.send_json(400, {"ok": False})
        if len(queue_rows()) >= REPORT_MAX_QUEUE:
            return self.send_json(429, {"ok": False})
        try:
            queue_add(desc)
        except OSError:
            return self.send_json(500, {"ok": False})
        return self.send_json(200, {"ok": True})


    def save_link(self, data):
        try:
            cfg = read_config(INDEXES)
            links = links_list(cfg)
            index = data.get("index")
            if index is not None:
                if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(links):
                    raise ValueError("bad index")
                if data.get("delete") is True:
                    links.pop(index)
                else:
                    links[index] = clean_link(data)
            else:
                link = clean_link(data)
                if len(links) >= MAX_LINKS:
                    raise ValueError("too many links")
                links.append(link)
            cfg["links"] = links
        except (ValueError, TypeError, AttributeError, yaml.YAMLError):
            return self.send_error(400)
        try:
            write_config(cfg, INDEXES)
        except OSError:
            return self.send_error(500, "Links write failed")
        self.send_json(200, {"links": links})

    def run_test(self, data):
        section = data.get("section") if isinstance(data, dict) else None
        if section not in TEST_REQUIRED:
            return self.send_error(400)
        try:
            code = whatsapp_test(read_config(), section)
        except (OSError, yaml.YAMLError):
            return self.send_error(500, "Config read failed")
        self.send_json(200, {"code": code})

    def create_invoice(self, data):
        try:
            invoice = Invoices.create_invoice(
                data["items"], client_id=data.get("client_id"), contact=data.get("contact", ""),
                inquiry_id=data.get("inquiry_id"), note=str(data.get("note", "")).strip()[:500], source="api")
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.send_error(400)
        except OSError:
            return self.send_error(500, "Invoice write failed")
        self.send_json(201, {"invoice": invoice})

    def decide_invoice(self, invoice_id, action, data):
        status = "approved" if action == "approve" else "rejected"
        reason = str(data.get("reason", "")).strip()[:500] if isinstance(data, dict) else ""
        try:
            invoice = Invoices.decide(invoice_id, status, reason)
        except ValueError:
            return self.send_error(400)
        except Invoices.NotFound:
            return self.send_error(404, "No such invoice")
        except Invoices.AlreadyDecided:
            return self.send_error(409, "Already decided")
        except OSError:
            return self.send_error(500, "Invoice write failed")
        self.send_json(200, {"invoice": invoice})

    def restart_webhook(self):
        try:
            os.kill(int(os.environ["GERE_MAIN_PID"]), signal.SIGUSR1)
        except (KeyError, ValueError, OSError):
            return self.send_error(503, "Restart failed")
        self.send_json(200, {"ok": True})

    def lab_test_start(self):
        started = verify_start()
        self.send_json(202 if started else 409, {"ok": started})

    def lab_update_start(self):
        try:
            result = update_start()
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            return self.send_error(500, "Update failed to start")
        if result == "busy":
            return self.send_error(409, "Update already running")
        if result == "unsupported":
            return self.send_error(400, "Branch not supported")
        self.send_json(202, {"ok": True})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        route = invoice_route(path)
        if path not in ("/api/config", "/api/links", "/api/test", "/api/invoices", "/api/restart", "/api/lab/test", "/api/lab/update", "/api/report/send", "/api/release/seen") and route is None:
            return self.send_error(404, "Not found")
        data = self.read_json()
        if data is None:
            return
        if path == "/api/restart":
            return self.restart_webhook()
        if path == "/api/lab/test":
            return self.lab_test_start()
        if path == "/api/lab/update":
            return self.lab_update_start()
        if path == "/api/release/seen":
            try:
                release_seen()
            except (OSError, yaml.YAMLError):
                return self.send_error(500, "Release write failed")
            return self.send_json(200, {"ok": True})
        if path == "/api/invoices":
            return self.create_invoice(data)
        if route is not None:
            return self.decide_invoice(route[0], route[1], data)
        if path == "/api/links":
            return self.save_link(data)
        if path == "/api/test":
            return self.run_test(data)
        if path == "/api/report/send":
            return self.send_report_mail(data)
        self.save_config(data)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

threading.Thread(target=auto_update_loop, daemon=True).start()
threading.Thread(target=report_loop, daemon=True).start()
socketserver.TCPServer.allow_reuse_address = True
http.server.ThreadingHTTPServer((WEB_HOST, PORT), H).serve_forever()
