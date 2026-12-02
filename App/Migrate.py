import json
import os
import shutil
from pathlib import Path

from Paths import DRIVE, ROOT

NAMES = ("Messages", "Clients", "Parts", "Invoices")


def merge_jsonl(target, source):
    seen = set()
    rows = []
    for path in (target, source):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line in seen:
                continue
            seen.add(line)
            try:
                key = str(json.loads(line).get("time", ""))
            except (ValueError, AttributeError):
                key = ""
            rows.append((key, line))
    rows.sort(key=lambda row: row[0])
    target.write_text("\n".join(line for _, line in rows) + "\n", encoding="utf-8")


def move_tree(source, target):
    moved = 0
    for path in sorted(p for p in source.rglob("*") if p.is_file()):
        if path.name == ".gitkeep":
            continue
        out = target / path.relative_to(source)
        out.parent.mkdir(parents=True, exist_ok=True)
        if not out.exists():
            shutil.move(str(path), str(out))
        elif path.suffix == ".jsonl":
            merge_jsonl(out, path)
            path.unlink()
        else:
            continue
        moved += 1
    for folder in sorted((p for p in source.rglob("*") if p.is_dir()), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass
    return moved


def run():
    if os.environ.get("GERE_DRIVE_DIR"):
        return 0
    active = DRIVE.resolve()
    total = 0
    for other in (ROOT / "Database", ROOT.parent / "Gere-Drive"):
        if not other.is_dir() or other.resolve() == active:
            continue
        for name in NAMES:
            source = other / name
            if source.is_dir():
                total += move_tree(source, active / name)
    if total:
        print(f"Przeniesiono {total} plikow do {active}", flush=True)
    return total
