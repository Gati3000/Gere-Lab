# V 0.4 Ready
Waha_Py() {
    cat <<'PY'
import os
import secrets
import yaml

path = os.environ["Config_File"]
os.makedirs(os.path.dirname(path), exist_ok=True)
cfg = {}
if os.path.exists(path):
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
whatsapp = cfg.get("whatsapp") if isinstance(cfg.get("whatsapp"), dict) else {}
bridge = whatsapp.get("bridge") if isinstance(whatsapp.get("bridge"), dict) else {}
bridge.setdefault("hmac_key", secrets.token_hex(24))
bridge.setdefault("api_key", secrets.token_hex(16))
bridge["enabled"] = True
bridge["url"] = os.environ["Waha_Url"]
bridge["session"] = "default"
bridge["port"] = int(os.environ["Bridge_Port"])
whatsapp["bridge"] = bridge
cfg["whatsapp"] = whatsapp
part = path + ".part"
fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
os.replace(part, path)
print(bridge["hmac_key"], bridge["api_key"])
PY
}

Waha_Keys() {
    Hmac_Key="${1%% *}"
    Api_Key="${1##* }"
}

Waha_Env() {
    Waha_Pass="$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    Waha_Args=(
        -e WAHA_API_KEY="$Api_Key"
        -e WAHA_DASHBOARD_USERNAME=admin
        -e WAHA_DASHBOARD_PASSWORD="$Waha_Pass"
        -e WHATSAPP_START_SESSION=default
        -e WHATSAPP_HOOK_URL="$1"
        -e WHATSAPP_HOOK_EVENTS=message
        -e WHATSAPP_HOOK_HMAC_KEY="$Hmac_Key"
    )
}
