import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from Paths import SESSIONS


def session_path(site_name):
    return SESSIONS / f"{site_name}.json"


def load_session(site_name):
    path = session_path(site_name)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_session(site_name, storage_state):
    path = session_path(site_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(storage_state), encoding="utf-8")
    path.chmod(0o600)


def clear_session(site_name):
    path = session_path(site_name)
    if path.exists():
        path.unlink()
