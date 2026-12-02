import os
import signal
import subprocess
import sys
import threading
import json
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent / "App"))
from Paths import WEB_UI_BIN, WHATSAPP_BUSINESS, WA_BRIDGE, WEB_CONFIG, INQUIRIES, INVOICER, ROOT, APP, DRIVE, DRIVE_MESSAGES, AUTO_STATE, AUTO_LOG
import Migrate

WEB_SERVE = WEB_UI_BIN / "Web-Ui.py"
PORT = 8080


def cloud_api_enabled():
    try:
        cfg = yaml.safe_load(WEB_CONFIG.read_text(encoding="utf-8")) or {}
        return cfg["whatsapp"]["cloud_api"]["enabled"] is True
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        return False


def bridge_enabled():
    try:
        cfg = yaml.safe_load(WEB_CONFIG.read_text(encoding="utf-8")) or {}
        return cfg["whatsapp"]["bridge"]["enabled"] is True
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        return False


def start_webhook():
    """Uruchamia webhook WhatsApp według aktualnych ustawień. Zwraca Popen albo None."""
    if not cloud_api_enabled():
        print("WhatsApp Cloud API wyłączone w Settings, webhook nie startuje.", flush=True)
        return None
    if not WHATSAPP_BUSINESS.is_file():
        print(f"Brak pliku webhooka: {WHATSAPP_BUSINESS}", flush=True)
        return None
    proc = subprocess.Popen([sys.executable, str(WHATSAPP_BUSINESS)])
    print(f"WhatsApp webhook started (PID {proc.pid})", flush=True)
    return proc


def start_bridge():
    if not bridge_enabled():
        print("WhatsApp Bridge wyłączony w Settings, odbiornik nie startuje.", flush=True)
        return None
    if not WA_BRIDGE.is_file():
        print(f"Brak pliku odbiornika Bridge: {WA_BRIDGE}", flush=True)
        return None
    proc = subprocess.Popen([sys.executable, str(WA_BRIDGE)])
    print(f"WhatsApp Bridge receiver started (PID {proc.pid})", flush=True)
    return proc


def stop_proc(name, proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        print(f"{name} stopped.", flush=True)


AUTO_BRANCH = "Main"
AUTO_INTERVAL = 86400
AUTO_QUIET = 900
AUTO_CHECK_EVERY = 300


def auto_log(msg):
    AUTO_LOG.parent.mkdir(parents=True, exist_ok=True)
    with AUTO_LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%F %T')} {msg}\n")
    print(msg, flush=True)


def git(*args, cwd=None):
    return subprocess.run(["git", "-C", str(cwd or ROOT), *args], capture_output=True, text=True, timeout=120)


def auto_state():
    try:
        return json.loads(AUTO_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def auto_save(state):
    AUTO_STATE.parent.mkdir(parents=True, exist_ok=True)
    AUTO_STATE.write_text(json.dumps(state), encoding="utf-8")


def auto_enabled():
    try:
        cfg = yaml.safe_load(WEB_CONFIG.read_text(encoding="utf-8")) or {}
    except OSError:
        return True
    except yaml.YAMLError:
        return False
    return (cfg.get("auto_update") or {}).get("enabled", True) is not False


def messages_quiet():
    try:
        files = list(DRIVE_MESSAGES.glob("*.jsonl"))
    except OSError:
        return True
    if not files:
        return True
    return time.time() - max(f.stat().st_mtime for f in files) >= AUTO_QUIET


def auto_update():
    if not auto_enabled():
        return False
    state = auto_state()
    now = time.time()
    if now - state.get("last_check", 0) < AUTO_INTERVAL:
        return False
    if git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != AUTO_BRANCH:
        state["last_check"] = now
        auto_save(state)
        auto_log(f"Auto-update: pominięty, serwer nie jest na gałęzi {AUTO_BRANCH}.")
        return False
    if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        state["last_check"] = now
        auto_save(state)
        auto_log("Auto-update: pominięty, są niezacommitowane zmiany.")
        return False
    if git("fetch", "--quiet", "origin", AUTO_BRANCH).returncode != 0:
        auto_log("Auto-update: nie udało się pobrać zmian z GitHuba.")
        return False
    old = git("rev-parse", "HEAD").stdout.strip()
    new = git("rev-parse", f"origin/{AUTO_BRANCH}").stdout.strip()
    state["last_check"] = now
    if old == new:
        auto_save(state)
        return False
    if not messages_quiet():
        return False
    pulled = git("pull", "--ff-only", "origin", AUTO_BRANCH)
    if pulled.returncode != 0:
        auto_save(state)
        auto_log("Auto-update: pull --ff-only nie przeszedł: " + pulled.stderr.strip())
        return False
    if (DRIVE / ".git").is_dir() and not git("status", "--porcelain", cwd=DRIVE).stdout.strip():
        drive = git("pull", "--ff-only", "origin", "main", cwd=DRIVE)
        auto_log("Gere-Drive: " + ("zaktualizowane." if drive.returncode == 0 else "pull nie przeszedł."))
    check = subprocess.run([sys.executable, "-m", "compileall", "-q", str(APP), str(ROOT / "Main.py")],
                           capture_output=True)
    if check.returncode != 0:
        git("reset", "--hard", old)
        auto_save(state)
        auto_log(f"Auto-update: nowa wersja nie przeszła kontroli składni, cofnięto do {old[:7]}.")
        return False
    auto_save(state)
    auto_log(f"Auto-update: {old[:7]} -> {new[:7]}, restart Gere-Lab.")
    return True


def main():
    if not WEB_SERVE.is_file():
        sys.exit(f"Web UI server not found: {WEB_SERVE}")

    try:
        Migrate.run()
    except OSError as error:
        print(f"Przenoszenie danych nie powiodlo sie: {error}", flush=True)

    stop = threading.Event()
    restart_wa = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    signal.signal(signal.SIGUSR1, lambda *_: restart_wa.set())

    web = subprocess.Popen([sys.executable, str(WEB_SERVE)],
                           env={**os.environ, "GERE_MAIN_PID": str(os.getpid())})
    print(f"Web UI started (PID {web.pid}): http://localhost:{PORT}", flush=True)

    wa = start_webhook()
    br = start_bridge()

    inq = None
    if INQUIRIES.is_file():
        inq = subprocess.Popen([sys.executable, str(INQUIRIES), "run"])
        print(f"Inquiries processor started (PID {inq.pid})", flush=True)
    else:
        print(f"Brak pliku: {INQUIRIES}", flush=True)

    inv = None
    if INVOICER.is_file():
        inv = subprocess.Popen([sys.executable, str(INVOICER), "run"])
        print(f"Invoicer started (PID {inv.pid})", flush=True)
    else:
        print(f"Brak pliku: {INVOICER}", flush=True)

    restart_now = False
    next_auto = 0
    try:
        while not stop.is_set():
            code = web.poll()
            if code is not None:
                sys.exit(f"Web UI stopped unexpectedly (exit code {code})")
            if restart_wa.is_set():
                restart_wa.clear()
                print("Restart webhooka WhatsApp (zmiana ustawień).", flush=True)
                stop_proc("WhatsApp webhook", wa)
                wa = start_webhook()
                stop_proc("WhatsApp Bridge", br)
                br = start_bridge()
            if wa is not None and wa.poll() is not None:
                print(f"WhatsApp webhook zakończył się (kod {wa.returncode}), Web UI działa dalej.", flush=True)
                wa = None
            if br is not None and br.poll() is not None:
                print(f"WhatsApp Bridge zakończył się (kod {br.returncode}), Web UI działa dalej.", flush=True)
                br = None
            if inq is not None and inq.poll() is not None:
                print(f"Inquiries processor zakończył się (kod {inq.returncode}), Web UI działa dalej.", flush=True)
                inq = None
            if inv is not None and inv.poll() is not None:
                print(f"Invoicer zakończył się (kod {inv.returncode}), Web UI działa dalej.", flush=True)
                inv = None
            if time.time() >= next_auto:
                next_auto = time.time() + AUTO_CHECK_EVERY
                if auto_update():
                    restart_now = True
                    break
            stop.wait(1)
    finally:
        for name, proc in (("Invoicer", inv), ("Inquiries processor", inq), ("WhatsApp webhook", wa), ("WhatsApp Bridge", br), ("Web UI", web)):
            stop_proc(name, proc)
    if restart_now:
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve())])


if __name__ == "__main__":
    main()
