import ctypes
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from Manifest import PACKAGES, PIP_PACKAGES
from Paths import (ROOT, APP, MAIN, MANIFEST, UPDATE, MAINTENANCE, WHATSAPP_BUSINESS, WA_BRIDGE, INQUIRIES, INVOICER,

# V 0.4 Ready
                   WEB_UI_UI, USER, LOGS, VENV, FONTS, DRIVE, WEB_CONFIG, WEB_PORT, WEB_HOST,
                   is_root, has_sudo, is_wsl, is_lxc, is_docker, distro, python_version)

COLORS = {"OK": "\033[32m", "WARN": "\033[33m", "FAIL": "\033[31m", "INFO": "\033[36m"}
RESET = "\033[0m"
LOG_KEEP = 20
RESULTS = []
LINES = []
QUICK = "--quick" in sys.argv[1:]
FULL_CHECKS = []


def add(level, text, fix=None):
    RESULTS.append(level)
    tag = f"[{level}]"
    LINES.append(f"{tag:<7}{text}")
    shown = COLORS[level] + tag + RESET if sys.stdout.isatty() else tag
    print(shown + " " * (7 - len(tag)) + text, flush=True)
    if fix:
        LINES.append("       fix: " + fix)
        print("       fix: " + fix, flush=True)


def quiet(cmd, timeout=30):
    try:
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def git(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=20)
    return r.stdout.strip()


def read_yaml(path):
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def http_status(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, ValueError):
        return None


def check_environment():
    name, version = distro()
    kind = [k for k, f in (("WSL", is_wsl), ("LXC", is_lxc), ("Docker", is_docker)) if f()]
    add("INFO", f"System: {name} {version} ({', '.join(kind) or 'native'})")
    if is_root():
        add("INFO", "User: root")
    else:
        add("INFO", "User: regular, sudo " + ("found" if has_sudo() else "not found"))
    v = python_version()
    text = "Python " + ".".join(str(n) for n in v)
    if v < (3, 7):
        add("FAIL", "Error 01: " + text + " is too old (3.7 is the minimum)", "install a newer python3")
    elif v < (3, 10):
        add("WARN", text + " (3.10 or newer is recommended)")
    else:
        add("OK", text)
    if is_wsl() and str(ROOT).startswith("/mnt/"):
        add("WARN", "Repo is on a Windows drive, chmod and symlinks are limited", "move the repo to the Linux filesystem, e.g. ~/Gere-Lab")


def check_packages():
    if not shutil.which("dpkg"):
        add("INFO", "dpkg not found, apt packages not checked")
        return
    missing = [p for p in PACKAGES if not quiet(["dpkg", "-s", p])]
    if missing:
        add("FAIL", "Error 02: Missing apt packages: " + ", ".join(missing), "apt-get install -y " + " ".join(missing))
    else:
        add("OK", "apt packages: " + ", ".join(PACKAGES))


def check_venv():
    python = VENV / "bin" / "python"
    if not python.exists():
        add("FAIL", f"Error 03: {VENV} does not exist", "python3 " + str(UPDATE))
        return
    missing = [p for p in PIP_PACKAGES if not quiet([str(python), "-m", "pip", "show", p])]
    if missing:
        add("FAIL", "Error 03: Missing pip packages in .venv: " + ", ".join(missing), "python3 " + str(UPDATE))
    else:
        add("OK", ".venv with " + ", ".join(PIP_PACKAGES))


def check_fonts():
    system = Path("/usr/share/fonts/truetype/dejavu")
    names = ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
    if all((system / n).is_file() for n in names) or all((FONTS / n).is_file() for n in names):
        add("OK", "DejaVu fonts")
    else:
        add("FAIL", "Error 02: DejaVu fonts not found", "apt-get install -y fonts-dejavu-core")


def check_repo():
    needed = [MAIN, MANIFEST, UPDATE, MAINTENANCE / "Lab", WHATSAPP_BUSINESS, WA_BRIDGE, INQUIRIES, INVOICER, WEB_UI_UI / "Home.html"]
    missing = [str(p.relative_to(ROOT)) for p in needed if not p.is_file()]
    if missing:
        add("FAIL", "Error 04: Missing files: " + ", ".join(missing), f"git -C {ROOT} checkout -- " + " ".join(missing))
    else:
        add("OK", "Repo files")
    if not shutil.which("git") or not (ROOT / ".git").exists():
        add("WARN", "Error 04: Not a git repository")
        return
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    version = git("log", "-1", "--format=%s")
    sha = git("rev-parse", "--short", "HEAD")
    add("INFO", f"Branch: {branch}, version: {version} ({sha})")
    changes = [l for l in git("status", "--porcelain").splitlines() if l]
    if changes:
        add("INFO", f"{len(changes)} uncommitted changes")


def check_lab_command():
    lab = MAINTENANCE / "Lab"
    found = shutil.which("Lab")
    if not found:
        add("FAIL", "Error 05: Command Lab not found in PATH", "python3 " + str(APP / "Launcher" / "Launcher.py"))
    elif Path(found).resolve() != lab.resolve():
        add("WARN", "Error 05: Command Lab points to " + str(Path(found).resolve()))
    elif not os.access(str(lab), os.X_OK):
        add("FAIL", "Error 05: Lab is not executable", "chmod +x " + str(lab))
    else:
        add("OK", "Command Lab")


def check_config():
    files = sorted(USER.glob("*.yml")) if USER.is_dir() else []
    if not files:
        add("WARN", "Error 06: No yml files in " + str(USER))
        return
    try:
        import yaml
    except ImportError:
        add("WARN", "Error 03: yaml module not available, config files not parsed", "run Lab verify, it uses .venv")
        return
    bad = []
    for f in files:
        try:
            yaml.safe_load(f.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            bad.append(f.name)
    if bad:
        add("FAIL", "Error 06: Config files do not parse: " + ", ".join(bad), "edit the file in " + str(USER))
    else:
        add("OK", "Config files: " + ", ".join(f.name for f in files))


def check_dirs():
    for label, path in (("User", USER), ("Drive", DRIVE)):
        if label == "User" and not path.exists():
            continue
        if not path.is_dir():
            add("FAIL", f"Error 07: {label} folder missing: {path}", "python3 " + str(APP / "Launcher" / "Launcher.py"))
        elif not os.access(str(path), os.W_OK):
            add("FAIL", f"Error 07: {label} folder is not writable: {path}", f"chown -R $(id -un) {path}")
        else:
            add("OK", f"{label} folder writable")


def check_crlf():
    files = [MAIN, MAINTENANCE / "Lab", *APP.rglob("*.py")]
    bad = []
    for f in files:
        try:
            if b"\r\n" in f.read_bytes():
                bad.append(f)
        except OSError:
            pass
    if bad:
        add("FAIL", "Error 08: CRLF line endings in: " + ", ".join(str(f.relative_to(ROOT)) for f in bad),
            "sed -i 's/\\r$//' " + " ".join(str(f) for f in bad))
    else:
        add("OK", "Line endings (LF)")


def check_running():
    run_dir = Path(os.environ.get("TMPDIR") or "/tmp") / "gere-lab"
    pid = None
    try:
        pid = int((run_dir / "lab.pid").read_text().strip())
        os.kill(pid, 0)
    except ProcessLookupError:
        pid = None
    except PermissionError:
        pass
    except (OSError, ValueError):
        pid = None
    if pid is None:
        add("INFO", "Gere-Lab is not running")
        return
    add("OK", f"Gere-Lab is running (PID {pid})")
    if http_status(f"http://127.0.0.1:{WEB_PORT}/Ui/Home.html") == 200:
        add("OK", f"Panel answers on port {WEB_PORT}")
    else:
        add("FAIL", f"Error 09: Panel does not answer on port {WEB_PORT}", f"Lab restart (log: {run_dir / 'lab.log'})")
    try:
        bridge = (read_yaml(WEB_CONFIG).get("whatsapp") or {}).get("bridge") or {}
    except Exception:
        bridge = {}
    if bridge.get("enabled") is True:
        if not (os.environ.get("WHATSAPP_BRIDGE_HMAC_KEY") or bridge.get("hmac_key")):
            add("FAIL", "Error 56: Bridge is enabled but hmac_key is empty", "fill it in Settings (WhatsApp)")
        else:
            bridge_port = int(bridge.get("port") or 8082)
            if http_status(f"http://127.0.0.1:{bridge_port}/") is not None:
                add("OK", f"Bridge receiver answers on port {bridge_port}")
            else:
                add("FAIL", f"Error 57: Bridge receiver does not answer on port {bridge_port}", f"Lab restart (log: {run_dir / 'lab.log'})")
    try:
        cloud = (read_yaml(WEB_CONFIG).get("whatsapp") or {}).get("cloud_api") or {}
    except Exception:
        return
    if cloud.get("enabled") is True:
        keys = (("verify_token", "WHATSAPP_VERIFY_TOKEN"), ("app_secret", "WHATSAPP_APP_SECRET"))
        empty = [k for k, env in keys if not (os.environ.get(env) or cloud.get(k))]
        if empty:
            add("FAIL", "Error 56: Cloud API is enabled but empty: " + ", ".join(empty), "fill them in Settings (WhatsApp)")
            return
        port = int(cloud.get("port") or 8081)
        if http_status(f"http://127.0.0.1:{port}/") is not None:
            add("OK", f"Webhook answers on port {port}")
        else:
            add("FAIL", f"Error 57: Webhook does not answer on port {port}", f"Lab restart (log: {run_dir / 'lab.log'})")


def check_libcrypt():
    try:
        ctypes.CDLL("libcrypt.so.1")
    except OSError:
        add("WARN", "Error 10: libcrypt.so.1 not found, Lab remove cannot verify the root password", "apt-get install -y libcrypt1")
    else:
        add("OK", "libcrypt")


def check_wsl():
    if not is_wsl():
        return
    state = "running" if Path("/run/systemd/system").is_dir() else "not running"
    add("INFO", f"WSL: systemd {state} (Gere-Lab does not need it)")
    if shutil.which("powershell.exe"):
        task = "if (Get-ScheduledTask -TaskName 'GereLab' -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
        if quiet(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", task], 30):
            add("OK", "Autostart with Windows is on")
        else:
            add("WARN", "Error 13: Autostart with Windows is off", "Lab autostart on")
    if shutil.which("wslinfo"):
        try:
            mode = subprocess.run(["wslinfo", "--networking-mode"], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            mode = ""
        if mode:
            add("INFO", "WSL networking mode: " + mode)


def check_timezone():
    name = time.strftime("%Z") or "?"
    if name == "UTC":
        add("WARN", "Error 11: Time zone is UTC, message days and retention follow it", "set the container time zone, e.g. timedatectl set-timezone Europe/Madrid (Docker: TZ variable)")
    else:
        add("OK", "Time zone " + name)


def check_message_dirs():
    active = DRIVE / "Messages"
    for other in (ROOT / "Database" / "Messages", ROOT.parent / "Gere-Drive" / "Messages"):
        if other.resolve() != active.resolve() and any(other.glob("*.jsonl")):
            add("WARN", f"Error 12: Messages in {other} are not used, active folder is {active}", f"move them: mv -n {other}/*.jsonl {active}/")


def check_exposure():
    if WEB_HOST not in ("127.0.0.1", "localhost"):
        add("WARN", f"Error 14: Panel listens on {WEB_HOST} and has no login yet (BUG-01)", "set GERE_HOST=127.0.0.1 if the panel should be local only")


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_port(port, seconds=8):
    import socket
    end = time.time() + seconds
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            return True
        except OSError:
            time.sleep(0.2)
    return False


def post_signed(url, body, header, value):
    req = urllib.request.Request(url, data=body, headers={header: value, "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, ValueError):
        return None


def check_pipeline():
    import hashlib
    import hmac
    import json
    import tempfile
    try:
        import yaml
    except ImportError:
        add("WARN", "Message save test skipped, yaml module not available", "run Lab verify, it uses .venv")
        return
    tmp = Path(tempfile.mkdtemp(prefix="gere-verify-"))
    procs = []
    try:
        (tmp / "User").mkdir()
        (tmp / "Drive").mkdir()
        cloud_port, bridge_port = free_port(), free_port()
        cfg = {"whatsapp": {
            "cloud_api": {"enabled": True, "host": "127.0.0.1", "port": cloud_port, "path": "/webhook", "verify_token": "vt",
                          "app_secret": "test-secret", "access_token": "x", "phone_number_id": "1"},
            "bridge": {"enabled": True, "host": "127.0.0.1", "port": bridge_port, "path": "/waha", "hmac_key": "test-key", "session": "default"}}}
        (tmp / "User" / "Web-Config.yml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("WHATSAPP_")}
        env.update({"GERE_USER_DIR": str(tmp / "User"), "GERE_DRIVE_DIR": str(tmp / "Drive")})
        for script in (WHATSAPP_BUSINESS, WA_BRIDGE):
            procs.append(subprocess.Popen([sys.executable, str(script)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        ts = int(time.time())
        cloud_body = json.dumps({"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": "1"},
            "messages": [{"from": "34000000001", "id": "verify-cloud-1", "timestamp": str(ts), "type": "text", "text": {"body": "verify test"}}]}}]}]}).encode()
        bridge_body = json.dumps({"event": "message", "session": "default", "payload": {
            "id": "verify-bridge-1", "from": "34000000002@c.us", "fromMe": False, "body": "verify test", "timestamp": ts, "type": "chat"}}).encode()
        tests = (
            ("Cloud API webhook", cloud_port, "/webhook", cloud_body, "X-Hub-Signature-256",
             "sha256=" + hmac.new(b"test-secret", cloud_body, hashlib.sha256).hexdigest(), "verify-cloud-1"),
            ("Bridge receiver", bridge_port, "/waha", bridge_body, "X-Webhook-Hmac",
             hmac.new(b"test-key", bridge_body, hashlib.sha512).hexdigest(), "verify-bridge-1"),
        )
        for name, port, path, body, header, good, msg_id in tests:
            if not wait_port(port):
                add("FAIL", f"Error 57: {name} did not start in the test run", f"python3 {WHATSAPP_BUSINESS if port == cloud_port else WA_BRIDGE}")
                continue
            url = f"http://127.0.0.1:{port}{path}"
            if post_signed(url, body, header, "bad") != 403:
                add("FAIL", f"Error 58: {name} accepted a message with a wrong signature")
                continue
            code = post_signed(url, body, header, good)
            saved = any(msg_id in f.read_text(encoding="utf-8") for f in (tmp / "Drive" / "Messages").glob("*.jsonl"))
            if code == 200 and saved:
                add("OK", f"{name} saves a signed test message")
            else:
                add("FAIL", f"Error 58: {name} did not save a signed test message (HTTP {code}, saved: {saved})", "run the receiver by hand and read its output")
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


FULL_CHECKS.append(check_pipeline)


def write_log():
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d_%H%M%S")
        (LOGS / f"Log_Verify_{stamp}.log").write_text("\n".join(LINES) + "\n", encoding="utf-8")
        old = sorted(LOGS.glob("Log_Verify_*.log"))[:-LOG_KEEP]
        for f in old:
            f.unlink()
    except OSError as e:
        print(f"Could not write log: {e}")


def main():
    if [a for a in sys.argv[1:] if a != "--quick"]:
        print("Usage: Verify_Lab.py [--quick]")
        return 2
    add("INFO", "Mode: " + ("quick" if QUICK else "full"))
    for check in (check_environment, check_wsl, check_packages, check_venv, check_fonts, check_libcrypt, check_repo, check_lab_command,
                  check_config, check_dirs, check_crlf, check_running, check_exposure, check_timezone, check_message_dirs, *([] if QUICK else FULL_CHECKS)):
        try:
            check()
        except Exception as e:
            add("FAIL", f"{check.__name__} crashed: {e}")
    counts = {k: RESULTS.count(k) for k in ("OK", "WARN", "FAIL")}
    add("INFO", f"Result: {counts['OK']} OK, {counts['WARN']} WARN, {counts['FAIL']} FAIL")
    write_log()
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
