
import os
import platform
import shutil
import sys
from pathlib import Path
from Manifest import VENV as VENV_NAME


ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "App"
BIN = APP / "Bin"
MAIN = ROOT / "Main.py"
MAINTENANCE = APP / "Maintenance"
WHATSAPP = APP / "WhatsApp"
WEB_UI = APP / "Web-Ui"
LANGUAGE = WEB_UI / "Language"
WEB_UI_UI = WEB_UI / "Ui"
WEB_UI_BIN = WEB_UI / "Bin"
USER = Path(os.environ.get("GERE_USER_DIR") or ROOT / "User")
WEB_CONFIG = USER / "Web-Config.yml"
INDEXES = USER / "Indexes.yml"
SITES_FILE = USER / "Sites.yml"
SESSIONS = USER / "Sessions"
MANIFEST = APP / "Manifest.py"
UPDATE = MAINTENANCE / "Update.py"
BACKUP = Path(os.environ.get("GERE_BACKUP_DIR") or "/Gere-Backup")
BACKUP_KEY = USER / "Backup.key"

DRIVE = ROOT.parent / "Gere-Drive"
if not (DRIVE / ".git").is_dir():
    DRIVE = ROOT / "Database"
if os.environ.get("GERE_DRIVE_DIR"):
    DRIVE = Path(os.environ["GERE_DRIVE_DIR"])
DRIVE_MESSAGES = DRIVE / "Messages"
DRIVE_PHOTOS = DRIVE_MESSAGES / "Photos"
DRIVE_CLIENTS = DRIVE / "Clients"
DRIVE_PARTS = DRIVE / "Parts"
DRIVE_INVOICES = DRIVE / "Invoices"
DRIVE_INVOICES_REVIEW = DRIVE_INVOICES / "To-Review"
DRIVE_INVOICES_ACCEPTED = DRIVE_INVOICES / "Accepted"
DRIVE_INVOICES_REJECTED = DRIVE_INVOICES / "Rejected"
WHATSAPP_BUSINESS = WHATSAPP / "WhatsApp-Business.py"
WA_BRIDGE = WHATSAPP / "WA_Bridge.py"
INQUIRIES = APP / "Bin" / "Inquiries.py"
INVOICER = APP / "Bin" / "Invoicer.py"

def logs_dir(value=None):
    if value is None:
        try:
            import yaml
            cfg = yaml.safe_load(WEB_CONFIG.read_text(encoding="utf-8")) or {}
            value = (cfg.get("logs") or {}).get("dir")
        except Exception:
            value = None
    value = str(value or "").strip()
    if not value:
        return USER / "Logs"
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


LOGS = logs_dir()


def invoices_dir(value=None):
    if value is None:
        try:
            import yaml
            cfg = yaml.safe_load(WEB_CONFIG.read_text(encoding="utf-8")) or {}
            value = (cfg.get("invoices") or {}).get("dir")
        except Exception:
            value = None
    value = str(value or "").strip()
    if not value:
        return DRIVE_INVOICES
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


VERIFY = MAINTENANCE / "Verify_Lab.py"
VENV = ROOT / VENV_NAME
FONTS = APP / "Fonts"

def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0

def has_sudo():
    return shutil.which("sudo") is not None

def is_wsl():
    return "microsoft" in platform.release().lower()

def is_docker():
    return Path("/.dockerenv").exists()

def is_lxc():
    try:
        if Path("/run/systemd/container").read_text().strip() == "lxc":
            return True
        return b"container=lxc" in Path("/proc/1/environ").read_bytes()
    except OSError:
        return False

def distro():
    info = {}
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                info[key] = value.strip('"')
    except OSError:
        pass
    return info.get("ID", "unknown"), info.get("VERSION_ID", "unknown")

def python_version():
    return sys.version_info[:3]

WEB_PORT = int(os.environ.get("GERE_WEB_PORT") or 8080)
WEB_HOST = os.environ.get("GERE_HOST") or ("0.0.0.0" if is_docker() or is_lxc() else "127.0.0.1")
