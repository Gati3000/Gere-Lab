import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import Paths
from Bin import Inquiries


def gpg_missing():
    return shutil.which("gpg") is None


def ensure_key():
    if Paths.BACKUP_KEY.exists():
        return False
    Paths.BACKUP_KEY.parent.mkdir(parents=True, exist_ok=True)
    Paths.BACKUP_KEY.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    os.chmod(Paths.BACKUP_KEY, 0o600)
    return True


def run_gpg(args):
    result = subprocess.run(
        ["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase-file", str(Paths.BACKUP_KEY)] + args,
        capture_output=True, text=True)
    lines = result.stderr.strip().splitlines()
    return result.returncode == 0, (lines[-1] if lines else "")


def create():
    if gpg_missing():
        print("gpg is missing, run: apt-get install -y gnupg", file=sys.stderr)
        return 1
    new_key = ensure_key()
    Paths.BACKUP.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(Paths.BACKUP, 0o700)
    except OSError:
        pass
    target = Paths.BACKUP / ("Backup_" + time.strftime("%Y-%m-%d_%H%M%S") + ".tar.gpg")
    with tempfile.TemporaryDirectory() as tmp:
        tar_path = Path(tmp) / "Backup.tar"
        db = Path(Inquiries.load_config()["db_path"])
        with tarfile.open(tar_path, "w") as tar:
            for name, path in (("Messages", Paths.DRIVE_MESSAGES), ("Clients", Paths.DRIVE_CLIENTS), ("Invoices", Paths.invoices_dir())):
                if Path(path).exists():
                    tar.add(path, arcname=name)
            if db.exists():
                copy = Path(tmp) / "gere.db"
                src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                dst = sqlite3.connect(copy)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                    src.close()
                tar.add(copy, arcname="gere.db")
        ok, error = run_gpg(["--symmetric", "--cipher-algo", "AES256", "-o", str(target), str(tar_path)])
    if not ok:
        target.unlink(missing_ok=True)
        print("Backup failed: " + error, file=sys.stderr)
        return 1
    print("Backup saved: " + str(target))
    if new_key:
        print("Key created: " + str(Paths.BACKUP_KEY))
        print("Copy this file to a safe place. Without it the backup cannot be opened.")
    return 0


def restore(name):
    source = Path(name)
    if not source.exists():
        source = Paths.BACKUP / name
    if not source.is_file():
        print("Backup file not found: " + name, file=sys.stderr)
        return 1
    if gpg_missing():
        print("gpg is missing, run: apt-get install -y gnupg", file=sys.stderr)
        return 1
    if not Paths.BACKUP_KEY.exists():
        print("Key file missing: " + str(Paths.BACKUP_KEY), file=sys.stderr)
        return 1
    target = Paths.BACKUP / ("Restore_" + time.strftime("%Y-%m-%d_%H%M%S"))
    with tempfile.TemporaryDirectory() as tmp:
        tar_path = Path(tmp) / "Backup.tar"
        ok, error = run_gpg(["--decrypt", "-o", str(tar_path), str(source)])
        if not ok:
            print("Restore failed: " + error, file=sys.stderr)
            return 1
        with tarfile.open(tar_path) as tar:
            for member in tar.getmembers():
                p = Path(member.name)
                if p.is_absolute() or ".." in p.parts or member.issym() or member.islnk():
                    print("Restore stopped, unsafe path in backup: " + member.name, file=sys.stderr)
                    return 1
            target.mkdir(parents=True)
            try:
                tar.extractall(target, filter="data")
            except TypeError:
                tar.extractall(target)
    print("Restored to: " + str(target))
    print("Nothing was overwritten. Copy files back by hand if needed.")
    return 0


def main(argv):
    command = argv[1] if len(argv) > 1 else "create"
    if command == "create":
        return create()
    if command == "restore" and len(argv) > 2:
        return restore(argv[2])
    print("Usage: Backup.py [create | restore <file>]", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
