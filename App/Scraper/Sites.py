import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from Paths import SITES_FILE

DEFAULTS = {
    "url": "",
    "login_required": False,
    "timeout_seconds": 30,
    "min_delay_seconds": 5,
}


def load_sites():
    if not SITES_FILE.exists():
        return {}
    data = yaml.safe_load(SITES_FILE.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def get_site(name):
    sites = load_sites()
    site = dict(DEFAULTS)
    site.update(sites.get(name) or {})
    site["name"] = name
    site["timeout_seconds"] = int(site["timeout_seconds"])
    site["min_delay_seconds"] = int(site["min_delay_seconds"])
    return site
