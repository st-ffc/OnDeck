#!/usr/bin/env bash
# ==============================================================================
# install.sh — Side-by-side non-destructive installer for OnDeck Player Agent
#
# Installs into:
#   /opt/ondeck-agent/agent.py
#   /etc/ondeck-agent/config.json
#   /var/lib/ondeck/cache/
#   /etc/systemd/system/ondeck-agent.service  (disabled by default!)
#   /usr/local/bin/ondeck-switch
#
# Yodeck stays running untouched unless --activate is explicitly passed.
# ==============================================================================
set -euo pipefail

SERVER_URL="http://localhost:8080"
SERVER_URL_EXPLICIT=0
SCREEN_ID=""
SCREEN_ID_EXPLICIT=0
ACTIVATE=0
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --server)
      [[ $# -ge 2 ]] || { echo "--server requires a value" >&2; exit 1; }
      SERVER_URL="$2"; SERVER_URL_EXPLICIT=1; shift 2 ;;
    --screen-id)
      [[ $# -ge 2 ]] || { echo "--screen-id requires a value" >&2; exit 1; }
      SCREEN_ID="$2"; SCREEN_ID_EXPLICIT=1; shift 2 ;;
    --activate) ACTIVATE=1; shift ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done

if [[ $EUID -ne 0 ]]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

if [[ -z "$SCREEN_ID" ]]; then
  if [[ -f /etc/yodeck/twin.json ]]; then
    SCREEN_ID="$(python3 -c 'import json; print(json.load(open("/etc/yodeck/twin.json")).get("screen_id",""))' 2>/dev/null || true)"
  fi
  if [[ -z "$SCREEN_ID" ]]; then
    SCREEN_ID="$(hostname)"
  fi
fi

WAS_ACTIVE=0
if systemctl is-active --quiet ondeck-agent.service 2>/dev/null; then
  WAS_ACTIVE=1
fi

DATA_ROOT="/var/lib/ondeck"
if [[ -d /ds_storage ]]; then
  DATA_ROOT="/ds_storage/ondeck"
fi
CACHE_DIR="${DATA_ROOT}/cache"
PROFILE_DIR="${DATA_ROOT}/chromium"

mkdir -p /usr/local/bin /opt/ondeck-agent /etc/ondeck-agent "${CACHE_DIR}" "${PROFILE_DIR}"
if [[ "${DATA_ROOT}" == "/ds_storage/ondeck" && -d /var/lib/ondeck ]]; then
  rm -rf /var/lib/ondeck
fi

install -D -m 0755 "${SRC_DIR}/agent.py" /opt/ondeck-agent/agent.py
install -D -m 0755 "${SRC_DIR}/ondeck-switch" /usr/local/bin/ondeck-switch
install -D -m 0644 "${SRC_DIR}/ondeck-agent.service" /etc/systemd/system/ondeck-agent.service

if [[ -f "${SRC_DIR}/ondeck-wifi-watchdog" ]]; then
  install -D -m 0755 "${SRC_DIR}/ondeck-wifi-watchdog" /usr/local/bin/ondeck-wifi-watchdog
  install -D -m 0644 "${SRC_DIR}/ondeck-wifi-watchdog.service" /etc/systemd/system/ondeck-wifi-watchdog.service
  install -D -m 0644 "${SRC_DIR}/ondeck-wifi-watchdog.timer" /etc/systemd/system/ondeck-wifi-watchdog.timer
fi

python3 - "$SERVER_URL" "$SERVER_URL_EXPLICIT" "$SCREEN_ID" "$SCREEN_ID_EXPLICIT" "$CACHE_DIR" "$PROFILE_DIR" <<'PYEOF'
import json, os, sys
server_url, explicit_srv, screen_id, explicit_sid, cache_dir, profile_dir = sys.argv[1:7]
cfg_path = "/etc/ondeck-agent/config.json"
existing = {}
if os.path.isfile(cfg_path):
    try:
        with open(cfg_path, "r") as f:
            existing = json.load(f)
    except Exception:
        existing = {}
cfg = {
    "server_url": server_url,
    "screen_id": screen_id,
    "cache_dir": cache_dir,
    "chromium_profile_dir": profile_dir,
    "local_port": 8787,
    "sync_interval_sec": 30,
    "heartbeat_interval_sec": 30,
    "auto_update": True,
    "update_check_interval_sec": 300,
    "launch_kiosk": True,
    "vt": "vt3",
    "display": ":0",
    "mute_audio": True,
    "sound_output": "muted",
    "chromium_bin": "/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else "/usr/bin/chromium-browser",
}
if existing:
    # Preserve existing device-specific settings (rotation, chromium_bin, auto_update, etc.)
    for k, v in existing.items():
        if k == "screen_id" and explicit_sid == "1" and screen_id:
            continue
        if k == "server_url" and explicit_srv == "1" and server_url:
            continue
        if k in ("cache_dir", "chromium_profile_dir") and cache_dir.startswith("/ds_storage/"):
            continue
        cfg[k] = v
env_tok = (os.environ.get("ONDECK_DEVICE_TOKEN") or "").strip()
if env_tok:
    cfg["device_token"] = env_tok
tmp_path = cfg_path + ".tmp"
with open(tmp_path, "w") as f:
    json.dump(cfg, f, indent=2)
    f.write("\n")
    f.flush()
    os.fsync(f.fileno())
os.chmod(tmp_path, 0o600)
os.replace(tmp_path, cfg_path)
PYEOF

systemctl daemon-reload

if [[ -f /etc/systemd/system/ondeck-wifi-watchdog.timer ]]; then
  systemctl enable --now ondeck-wifi-watchdog.timer >/dev/null 2>&1 || true
fi

echo "[OK] Installed ondeck-agent side-by-side (screen_id=${SCREEN_ID}, server=${SERVER_URL})."
if [[ "$ACTIVATE" -eq 1 ]]; then
  /usr/local/bin/ondeck-switch ondeck
elif [[ "$WAS_ACTIVE" -eq 1 ]]; then
  systemctl enable ondeck-agent.service 2>/dev/null || true
  systemctl restart ondeck-agent.service
  sleep 2
  echo "[*] Restarted active ondeck-agent.service with updated files."
  /usr/local/bin/ondeck-switch status
elif systemctl list-unit-files digital-signage.service 2>/dev/null | grep -q '^digital-signage.service'; then
  systemctl disable ondeck-agent.service 2>/dev/null || true
  echo "Yodeck remains ACTIVE. Switch anytime with:"
  echo "  sudo ondeck-switch ondeck"
  echo "  sudo ondeck-switch yodeck"
  /usr/local/bin/ondeck-switch status
else
  systemctl disable ondeck-agent.service 2>/dev/null || true
  echo "OnDeck agent installed (disabled). Activate with: sudo ondeck-switch ondeck"
  /usr/local/bin/ondeck-switch status
fi
