import hashlib
import hmac
import json
import logging
import os
import re
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from Messages import photo_target, save_message
from Paths import WEB_CONFIG

ROOT = APP.parent
LAUNCHER_CONFIG = ROOT / "User" / "Config.yml"
DEFAULT_INBOX = "Database/inbox"
MAX_BODY = 1024 * 1024
log = logging.getLogger("whatsapp")

MAX_MEDIA = 16 * 1024 * 1024
GRAPH = "https://graph.facebook.com/v21.0"
MEDIA_TIMEOUT = 20
EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}


def media_of(msg):
    kind = msg.get("type")
    if kind not in ("image", "document"):
        return None
    media = msg.get(kind) or {}
    media_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(media.get("id") or ""))
    if not media_id:
        return None
    mime = str(media.get("mime_type") or "").split(";")[0].strip().lower()
    if kind == "document" and mime not in EXTENSIONS:
        return None
    return media_id, mime


def graph_get(url, token, limit=None):
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=MEDIA_TIMEOUT) as response:
        data = response.read(limit + 1) if limit else response.read()
    if limit and len(data) > limit:
        raise ValueError("media too large")
    return data


def download_media(media_id, mime, token, sender, msg_id, index, sent_ts):
    meta = json.loads(graph_get(f"{GRAPH}/{media_id}", token))
    url = str(meta.get("url") or "")
    if not url.startswith("https://"):
        raise ValueError("no media url")
    real_mime = str(meta.get("mime_type") or mime).split(";")[0].strip().lower()
    ext = EXTENSIONS.get(real_mime)
    if ext is None:
        raise ValueError(f"unsupported media type {real_mime}")
    data = graph_get(url, token, MAX_MEDIA)
    target, relative = photo_target(sender, msg_id, index, ext, sent_ts)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.write_bytes(data)
    os.replace(part, target)
    return relative


def fetch_photos(msg, sender, msg_id, sent_ts, cfg):
    found = media_of(msg)
    if found is None:
        return [], []
    media_id, mime = found
    if not cfg["access_token"]:
        log.warning("Brak access_token, zdjęcie %s nie zostanie pobrane", media_id)
        return [], [media_id]
    try:
        return [download_media(media_id, mime, cfg["access_token"], sender, msg_id, 1, sent_ts)], []
    except urllib.error.HTTPError as exc:
        if exc.code >= 500 or exc.code == 429:
            raise
        log.warning("Nie udało się pobrać zdjęcia %s (HTTP %s)", media_id, exc.code)
    except (ValueError, KeyError) as exc:
        log.warning("Nie udało się pobrać zdjęcia %s: %s", media_id, exc)
    return [], [media_id]


def read_yaml(path):
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_config():
    section = read_yaml(WEB_CONFIG).get("whatsapp") or {}
    cloud = section.get("cloud_api") or {}
    inbox = Path(str(read_yaml(LAUNCHER_CONFIG).get("inbox_dir", DEFAULT_INBOX))).expanduser()
    return {
        "host": str(cloud.get("host", "0.0.0.0")),
        "port": int(cloud.get("port", 8081)),
        "path": str(cloud.get("path", "/webhook")),
        "verify_token": os.environ.get("WHATSAPP_VERIFY_TOKEN") or str(cloud.get("verify_token") or ""),
        "app_secret": os.environ.get("WHATSAPP_APP_SECRET") or str(cloud.get("app_secret") or ""),
        "access_token": os.environ.get("WHATSAPP_ACCESS_TOKEN") or str(cloud.get("access_token") or ""),
        "phone_number_id": str(cloud.get("phone_number_id") or ""),
        "inbox_dir": inbox if inbox.is_absolute() else ROOT / inbox,
    }


def signature_ok(body, header, secret):
    if not secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[7:].encode())


def message_text(msg):
    kind = msg.get("type")
    if kind == "text":
        return (msg.get("text") or {}).get("body", "")
    if kind in ("image", "video", "document"):
        return (msg.get(kind) or {}).get("caption", "")
    if kind == "button":
        return (msg.get("button") or {}).get("text", "")
    if kind == "interactive":
        interactive = msg.get("interactive") or {}
        reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
        return reply.get("title", "")
    return ""


def store_message(msg, cfg):
    sender = re.sub(r"\D", "", str(msg.get("from") or ""))
    msg_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(msg.get("id") or ""))
    if not sender or not msg_id:
        log.warning("Wiadomość bez nadawcy lub id, pomijam")
        return 0
    text = str(message_text(msg)).strip()
    try:
        sent_ts = int(msg.get("timestamp"))
    except (TypeError, ValueError):
        sent_ts = None
    photos, missing = fetch_photos(msg, sender, msg_id, sent_ts, cfg)
    if not text and not photos and not missing:
        kind = str(msg.get("type") or "unknown")
        if kind in ("reaction", "system"):
            log.info("Wiadomość %s (typ %s) pomijam", msg_id, kind)
            return 0
        text = "[" + kind + "]"
    saved = save_message(sender, msg_id, text, sent_ts, photos, missing, "cloud_api")
    if saved:
        log.info("Zapisano wiadomość od %s: %s", sender, msg_id)
    return saved


def save_messages(payload, cfg):
    if payload.get("object") != "whatsapp_business_account":
        return 0
    saved = 0
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            number_id = str((value.get("metadata") or {}).get("phone_number_id") or "")
            if cfg["phone_number_id"] and number_id and number_id != cfg["phone_number_id"]:
                log.warning("Wiadomość dla innego numeru (%s), pomijam", number_id)
                continue
            for msg in value.get("messages") or []:
                saved += store_message(msg, cfg)
    return saved


class Handler(BaseHTTPRequestHandler):
    server_version = "GereWhatsApp"

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    def reply(self, code, body=b""):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def config(self):
        try:
            return load_config()
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
            log.exception("Błąd konfiguracji webhooka")
            return None

    def do_GET(self):
        cfg = self.config()
        if cfg is None:
            return self.reply(503)
        url = urlparse(self.path)
        if url.path != cfg["path"]:
            return self.reply(404)
        query = parse_qs(url.query)
        mode = query.get("hub.mode", [""])[0]
        token = query.get("hub.verify_token", [""])[0]
        challenge = query.get("hub.challenge", [""])[0]
        if mode == "subscribe" and cfg["verify_token"] and hmac.compare_digest(
                token.encode(), cfg["verify_token"].encode()):
            log.info("Weryfikacja webhooka przeszła")
            return self.reply(200, challenge.encode())
        log.warning("Weryfikacja webhooka odrzucona")
        self.reply(403)

    def do_POST(self):
        cfg = self.config()
        if cfg is None:
            return self.reply(503)
        if urlparse(self.path).path != cfg["path"]:
            return self.reply(404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400)
        if length > MAX_BODY:
            return self.reply(413)
        if length <= 0:
            return self.reply(400)
        body = self.rfile.read(length)
        if not signature_ok(body, self.headers.get("X-Hub-Signature-256", ""), cfg["app_secret"]):
            log.warning("Zły podpis żądania, odrzucam")
            return self.reply(403)
        try:
            payload = json.loads(body)
        except ValueError:
            return self.reply(400)
        if not isinstance(payload, dict):
            return self.reply(400)
        try:
            save_messages(payload, cfg)
        except OSError:
            log.exception("Nie udało się zapisać wiadomości lub pobrać zdjęcia")
            return self.reply(500)
        self.reply(200)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()
    missing = [key for key in ("verify_token", "app_secret") if not cfg[key]]
    if missing:
        sys.exit("Brak w User/Web-Config.yml (whatsapp.cloud_api): " + ", ".join(missing))
    server = ThreadingHTTPServer((cfg["host"], cfg["port"]), Handler)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: threading.Thread(target=server.shutdown).start())
    log.info("Start. Webhook: http://%s:%s%s, inbox: %s", cfg["host"], cfg["port"], cfg["path"], cfg["inbox_dir"])
    server.serve_forever()
    server.server_close()
    log.info("Zatrzymano")


if __name__ == "__main__":
    main()
