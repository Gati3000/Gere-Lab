import os
import subprocess
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from Manifest import PACKAGES, PIP_PACKAGES, SYSTEM_UPGRADE
from Paths import VENV, is_root, has_sudo
from Errors import message


STEPS = [
    ["apt-get", "update", "-qq"],
    ["apt-get", "upgrade", "-y", "-qq"],
    ["apt-get", "install", "-y", "-qq", *PACKAGES],
]


APT_OPTS = ["-o", "DPkg::Lock::Timeout=60", "-o", "Dpkg::Options::=--force-confold"]


def apt_prefix():
    if is_root():
        return []
    if has_sudo() and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
        return ["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive"]
    return None


def run(cmd, env=None, tries=3):
    for n in range(tries):
        if subprocess.run(cmd, env=env).returncode == 0:
            return True
        if n < tries - 1:
            print("  Retry in 5 s", flush=True)
            time.sleep(5)
    return False


def venv_step(prefix=None, env=None):
    python = VENV / "bin" / "python"
    if not python.exists():
        print("  python3 -m venv", flush=True)
        if not run([sys.executable, "-m", "venv", str(VENV)], tries=1):
            shutil.rmtree(str(VENV), ignore_errors=True)
            print("  Venv failed. Ask admin to run: apt-get install -y python3-venv", flush=True)
            return 1
    print("  pip install", flush=True)
    if not run([str(python), "-m", "pip", "install", "-q", *PIP_PACKAGES]):
        print("  " + message("UPD-001", "pip install"), flush=True)
        return 1
    if prefix is not None:
        print("  playwright install-deps chromium", flush=True)
        if not run(prefix + [str(python), "-m", "playwright", "install-deps", "chromium"], env):
            print("  " + message("UPD-001", "playwright install-deps chromium"), flush=True)
            return 1
    print("  playwright install chromium", flush=True)
    if not run([str(python), "-m", "playwright", "install", "chromium"]):
        print("  " + message("UPD-001", "playwright install chromium"), flush=True)
        return 1
    return 0


def main():
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    prefix = apt_prefix()
    if prefix is None:
        print("  No root or sudo. Ask admin to run: apt-get install -y " + " ".join(PACKAGES), flush=True)
    else:
        for step in STEPS:
            if step[1] == "upgrade" and not SYSTEM_UPGRADE:
                continue
            print("  " + " ".join(step[:2]), flush=True)
            if not run(prefix + [step[0], *APT_OPTS, *step[1:]], env):
                print("  " + message("UPD-001", " ".join(step)), flush=True)
                return 1
    return venv_step(prefix, env)


if __name__ == "__main__":
    sys.exit(main())
