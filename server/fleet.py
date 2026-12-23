"""Remote Raspberry Pi player control via an optional SSH jump box."""

import base64
import ipaddress
import json
import logging
import os
import re
import subprocess
import threading
from typing import Any, Dict, Optional

from . import config

logger = logging.getLogger("ondeck.fleet")

_SCREEN_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_RES_RE = re.compile(r"^\d{3,4}x\d{3,4}$")
_VALID_ACTIONS = {"status", "install", "switch", "device_info", "device_action", "screenshot", "scan_wifi"}
_VALID_MODES = {"ondeck", "yodeck"}
_VALID_ROTATIONS = {"normal", "left", "right", "inverted"}
_VALID_DEVICE_COMMANDS = {
    "reload_player",
    "reboot",
    "shutdown",
    "display_on",
    "display_off",
    "clear_cache",
    "set_volume",
    "set_display",
    "set_network",
    "set_watchdog",
}

_locks_guard = threading.Lock()
_host_locks: dict[str, threading.Lock] = {}


class FleetBusyError(RuntimeError):
    """Raised when a mutating fleet action is already running on a target host."""


def _get_host_lock(ip: str) -> threading.Lock:
    with _locks_guard:
        lock = _host_locks.get(ip)
        if lock is None:
            lock = threading.Lock()
            _host_locks[ip] = lock
        return lock


def _validate_ip(ip: str) -> str:
    clean = (ip or "").strip()
    parsed = ipaddress.IPv4Address(clean)
    return str(parsed)


def _validate_screen_id(screen_id: str) -> str:
    clean = (screen_id or "").strip()
    if not clean or not _SCREEN_ID_RE.match(clean):
        raise ValueError(f"Invalid screen_id: {screen_id!r}")
    return clean


def parse_status_output(output: str) -> Dict[str, Any]:
    """Parse `ondeck-switch status` (or fallback) output into structured state."""
    mode = "unknown"
    installed = True
    services: dict[str, str] = {}
    mgmt: dict[str, str] = {}
    saw_agent_line = False

    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if key == "MODE":
            mode = val.lower() if val.lower() in ("ondeck", "yodeck", "stopped") else "unknown"
        elif key.startswith("mgmt:"):
            mgmt[key[len("mgmt:"):]] = val
        elif key.endswith(".service"):
            services[key] = val
            if key == "ondeck-agent.service":
                saw_agent_line = True
                if "not-installed" in val.lower():
                    installed = False

    if not saw_agent_line and mode == "unknown":
        installed = False

    return {
        "mode": mode,
        "installed": installed,
        "services": services,
        "mgmt": mgmt,
    }


REMOTE_EXEC = r'''
import atexit, base64, json, os, shlex, subprocess, sys, tempfile

payload = globals().get("FLEET_PAYLOAD")
if payload is None:
    payload = json.load(sys.stdin)
action = payload["action"]
ip = payload["ip"]
opts = payload.get("opts") or {}
known_hosts = (payload.get("known_hosts") or "").strip()
known_hosts_data = payload.get("known_hosts_data") or ""
strict_host_keys = bool(payload.get("strict_host_keys", False))
allow_password_fallback = bool(payload.get("allow_password_fallback", False))

_TEMP_KH = None
if known_hosts_data:
    _kh_fd, _TEMP_KH = tempfile.mkstemp(prefix="ondeck-kh-")
    try:
        os.write(_kh_fd, known_hosts_data.encode("utf-8"))
    finally:
        os.close(_kh_fd)
    os.chmod(_TEMP_KH, 0o600)
    known_hosts = _TEMP_KH
    atexit.register(lambda p=_TEMP_KH: os.path.exists(p) and os.unlink(p))

_NOTES_CACHE = None

def load_notes_password(target_ip):
    global _NOTES_CACHE
    if _NOTES_CACHE is None:
        artisan = "/opt/librenms/artisan"
        if not os.path.exists(artisan):
            _NOTES_CACHE = {}
            return None
        try:
            php = (
                '$devs = App\\Models\\Device::whereNotNull("notes")'
                '  ->where("notes", "!=", "")'
                '  ->get(["hostname", "notes"]);'
                'echo $devs->toJson();'
            )
            out = subprocess.check_output(["php", artisan, "tinker", "--execute", php], text=True, timeout=20)
            devs = json.loads(out[out.find("["):])
            pws = {}
            for d in devs:
                notes = d.get("notes") or ""
                lines = [l.strip() for l in notes.replace("\r", "").split("\n") if l.strip()]
                if len(lines) >= 2:
                    pws[d["hostname"]] = lines[1]
            _NOTES_CACHE = pws
        except Exception:
            _NOTES_CACHE = {}
    return _NOTES_CACHE.get(target_ip)

def run_on_pi(target_ip, cmd, timeout=60, stdin_data=None):
    # Try passwordless root SSH key first
    wrapped_cmd = f"LC_ALL=C bash -c {shlex.quote(cmd)}"
    ssh_opts = [
        "ssh", "-o", "BatchMode=yes",
        "-o", "LogLevel=ERROR",
        "-o", "ConnectTimeout=5",
    ]
    if strict_host_keys or known_hosts:
        if not known_hosts or not os.path.isfile(known_hosts) or os.path.getsize(known_hosts) == 0:
            return False, "host_key_missing", "Strict SSH host key verification is enabled, but known_hosts is missing or empty."
        ssh_opts.extend(["-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}"])
    else:
        ssh_opts.extend(["-o", "StrictHostKeyChecking=accept-new", "-o", "UserKnownHostsFile=/dev/null"])
    ssh_opts.extend(["--", f"root@{target_ip}", wrapped_cmd])
    try:
        r = subprocess.run(
            ssh_opts,
            input=stdin_data,
            env=dict(os.environ, LC_ALL="C", LANG="C"),
            capture_output=True, text=True, timeout=timeout,
        )
        if r.returncode == 0:
            return True, "root_key", r.stdout.strip()
        err_lines = [
            ln for ln in (r.stderr or "").splitlines()
            if "warning: setlocale:" not in ln
        ]
        err = ("\n".join(err_lines).strip() or r.stdout.strip())
        if not (r.returncode == 255 and ("Permission denied" in err or "publickey" in err)):
            return False, "root_key", (r.stdout.strip() + "\n" + err).strip()[-800:]
    except Exception as e:
        return False, "root_key", str(e)

    if not allow_password_fallback:
        return False, "root_key", (err or "SSH key authentication failed (password fallback disabled).").strip()[-800:]

    pw = load_notes_password(target_ip)
    if not pw:
        return False, "no_pw", "Permission denied and no password found in inventory device notes."

    try:
        import paramiko
    except ImportError:
        return False, "no_paramiko", "Permission denied on SSH key and paramiko is not installed on jump host."

    c = paramiko.SSHClient()
    if strict_host_keys or known_hosts:
        if not known_hosts or not os.path.isfile(known_hosts) or os.path.getsize(known_hosts) == 0:
            return False, "host_key_missing", "Strict SSH host key verification is enabled, but known_hosts is missing or empty."
        c.load_host_keys(known_hosts)
        c.set_missing_host_key_policy(paramiko.RejectPolicy())
    else:
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(target_ip, username="user", password=pw, timeout=6, look_for_keys=False, allow_agent=False)
        tmp_in = None
        try:
            if stdin_data:
                si_w, so_w, se_w = c.exec_command(
                    "f=$(mktemp /tmp/ondeck-in-XXXXXX) && chmod 600 \"$f\" && cat > \"$f\" && printf '%s' \"$f\"",
                    timeout=timeout,
                )
                si_w.write(stdin_data)
                si_w.flush()
                si_w.channel.shutdown_write()
                tmp_out = so_w.read().decode("utf-8", errors="replace").strip()
                rc_w = so_w.channel.recv_exit_status()
                if rc_w != 0 or not tmp_out.startswith("/tmp/ondeck-in-"):
                    w_err = se_w.read().decode("utf-8", errors="replace").strip()
                    return False, "user_sudo", f"Failed to stage remote input: {w_err or tmp_out}"
                tmp_in = tmp_out
                inner_cmd = f"({cmd}) < {shlex.quote(tmp_in)}"
                remote_exec_cmd = f"sudo -S -p '' env LC_ALL=C bash -c {shlex.quote(inner_cmd)}"
            else:
                remote_exec_cmd = f"sudo -S -p '' env LC_ALL=C bash -c {shlex.quote(cmd)}"
            si, so, se = c.exec_command(remote_exec_cmd, timeout=timeout)
            si.write(pw + "\n")
            si.flush()
            si.channel.shutdown_write()
            out = so.read().decode("utf-8", errors="replace").strip()
            serr_raw = se.read().decode("utf-8", errors="replace")
            serr = "\n".join(
                ln for ln in serr_raw.splitlines()
                if "warning: setlocale:" not in ln
            ).strip()
            rc = so.channel.recv_exit_status()
        finally:
            if tmp_in:
                try:
                    c.exec_command(f"rm -f {shlex.quote(tmp_in)}", timeout=10)
                except Exception:
                    pass
    finally:
        c.close()

    if rc == 0:
        return True, "user_sudo", out
    return False, "user_sudo", (out + "\n" + serr).strip()[-800:]

STATUS_CMD = (
    'if [ -x /usr/local/bin/ondeck-switch ]; then '
    '/usr/local/bin/ondeck-switch status; '
    'else '
    'DS=$(systemctl is-active digital-signage.service 2>/dev/null || echo inactive); '
    'WD=$(systemctl is-active yodeckwdg.service 2>/dev/null || echo inactive); '
    'CB=$(systemctl is-active cb_daemon.service 2>/dev/null || echo inactive); '
    'DSE=$(systemctl is-enabled digital-signage.service 2>/dev/null || echo unknown); '
    'WDE=$(systemctl is-enabled yodeckwdg.service 2>/dev/null || echo unknown); '
    'CBE=$(systemctl is-enabled cb_daemon.service 2>/dev/null || echo unknown); '
    'MODE="stopped"; [ "$DS" = "active" ] && MODE="yodeck"; '
    'echo "MODE=$MODE"; '
    'echo "digital-signage.service=$DS/$DSE"; '
    'echo "yodeckwdg.service=$WD/$WDE"; '
    'echo "cb_daemon.service=$CB/$CBE"; '
    'echo "ondeck-agent.service=not-installed"; '
    'for u in sshd snmpd netdaemon.service; do '
    'echo "mgmt:${u}=$(systemctl is-active "$u" 2>/dev/null || echo inactive)"; '
    'done; '
    'fi'
)

DEVICE_INFO_PY = r"""
import json, os, re, socket, subprocess

def _run(cmd):
    try:
        return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""

info = {"hostname": socket.gethostname()}
try:
    with open("/proc/device-tree/model", "r", errors="ignore") as f:
        info["model"] = f.read().replace("\x00", "").strip()
except Exception:
    info["model"] = ""

os_name = ""
try:
    with open("/etc/os-release", "r") as f:
        for line in f:
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip().strip('"')
                break
except Exception:
    pass
info["os"] = os_name
info["kernel"] = _run(["uname", "-r"])

try:
    with open("/proc/uptime", "r") as f:
        info["uptime_sec"] = int(float(f.read().split()[0]))
except Exception:
    info["uptime_sec"] = None

try:
    with open("/proc/loadavg", "r") as f:
        info["load_avg"] = " ".join(f.read().split()[:3])
except Exception:
    info["load_avg"] = ""

temp_c = None
t_out = _run(["vcgencmd", "measure_temp"])
m_t = re.search(r"([0-9]+(?:\.[0-9]+)?)", t_out)
if m_t:
    temp_c = float(m_t.group(1))
else:
    try:
        with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
            temp_c = round(int(f.read().strip()) / 1000.0, 1)
    except Exception:
        pass
info["cpu_temp_c"] = temp_c

try:
    mem = {}
    with open("/proc/meminfo", "r") as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 2:
                mem[parts[0].rstrip(":")] = int(parts[1])
    total_kb = mem.get("MemTotal", 0)
    avail_kb = mem.get("MemAvailable", mem.get("MemFree", 0))
    info["mem_total_mb"] = round(total_kb / 1024)
    info["mem_used_mb"] = round(max(0, total_kb - avail_kb) / 1024)
except Exception:
    info["mem_total_mb"] = None
    info["mem_used_mb"] = None

disk_mount = "/ds_storage" if os.path.isdir("/ds_storage") else "/"
info["disk_mount"] = disk_mount
try:
    st = os.statvfs(disk_mount)
    tot = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = max(0, tot - free)
    info["disk_total_gb"] = round(tot / (1024 ** 3), 1)
    info["disk_used_gb"] = round(used / (1024 ** 3), 1)
    info["disk_pct"] = round((used / tot) * 100, 1) if tot > 0 else 0
except Exception:
    info["disk_total_gb"] = None
    info["disk_used_gb"] = None
    info["disk_pct"] = None

disp_out = ""
disp_mode = ""
disp_rot = "normal"
disp_rot_detected = False
xrandr_modes = []
wl_power = None
wl_found_output = False
try:
    wl_dir = "/run/ondeck-wayland"
    wl_socks = sorted(fn for fn in os.listdir(wl_dir) if fn.startswith("wayland-") and not fn.endswith(".lock")) if os.path.isdir(wl_dir) else []
    if wl_socks:
        env_wl = dict(os.environ, XDG_RUNTIME_DIR=wl_dir, WAYLAND_DISPLAY=wl_socks[0])
        wr = subprocess.check_output(["wlr-randr"], env=env_wl, stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", errors="ignore")
        tf_map = {"normal": "normal", "90": "right", "180": "inverted", "270": "left"}
        wl_any_on = False
        wl_cur = None
        wl_modes = []
        wl_mode_cur = ""
        wl_rot_cur = "normal"
        wl_rot_seen = False
        for line in wr.splitlines():
            if line and not line[0].isspace():
                if wl_cur is None:
                    wl_cur = line.split()[0]
                    wl_found_output = True
                else:
                    break
            elif wl_cur is not None:
                s = line.strip()
                if s.startswith("Enabled:"):
                    en_val = s.split(":", 1)[1].strip().lower()
                    if en_val == "yes":
                        wl_any_on = True
                elif s.startswith("Transform:"):
                    tf_val = s.split(":", 1)[1].strip().lower()
                    if tf_val in tf_map:
                        wl_rot_cur = tf_map[tf_val]
                        wl_rot_seen = True
                else:
                    mm = re.match(r"^(\d{3,4}x\d{3,4})\s+px\b", s)
                    if mm:
                        mstr = mm.group(1)
                        if mstr not in wl_modes:
                            wl_modes.append(mstr)
                        if "current" in s:
                            wl_mode_cur = mstr
        # Also check all outputs for Enabled: yes in case multiple outputs exist
        for line in wr.splitlines():
            if line.strip().lower() == "enabled: yes":
                wl_any_on = True
                break
        if wl_found_output:
            wl_power = 1 if wl_any_on else 0
            disp_out = wl_cur or ""
            disp_mode = wl_mode_cur
            xrandr_modes = wl_modes
            if wl_rot_seen:
                disp_rot = wl_rot_cur
                disp_rot_detected = True
except Exception:
    pass
if not wl_found_output:
    try:
        xr = subprocess.check_output(["xrandr", "--current"], env=dict(os.environ, DISPLAY=":0"), stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", errors="ignore")
        in_conn = False
        for line in xr.splitlines():
            if " connected" in line:
                disp_out = line.split()[0]
                in_conn = True
                disp_rot_detected = True
                m_mode = re.search(r"(\d{3,4}x\d{3,4})\+\d+\+\d+\s*(?:\(([a-z\s]+)\))?", line)
                if m_mode:
                    disp_mode = m_mode.group(1)
                m_rot = re.search(r"\b(left|right|inverted)\s+\(", line)
                if m_rot:
                    disp_rot = m_rot.group(1)
            elif in_conn and (" disconnected" in line or (line and not line.startswith(" "))):
                in_conn = False
            elif in_conn:
                mm = re.match(r"^\s+(\d{3,4}x\d{3,4})\s", line)
                if mm and mm.group(1) not in xrandr_modes:
                    xrandr_modes.append(mm.group(1))
    except Exception:
        pass
if not disp_rot_detected:
    try:
        if os.path.isfile("/etc/ondeck-agent/config.json"):
            with open("/etc/ondeck-agent/config.json", "r") as f:
                cfg_rot = str(json.load(f).get("rotation") or "").strip().lower()
            if cfg_rot in ("normal", "left", "right", "inverted"):
                disp_rot = cfg_rot
                disp_rot_detected = True
    except Exception:
        pass
if not disp_rot_detected:
    try:
        if os.path.isfile("/root/.fix_mode.sh"):
            with open("/root/.fix_mode.sh", "r") as f:
                fm_txt = f.read()
            m_fm = re.search(r"--rotate\s+(normal|left|right|inverted)", fm_txt)
            if m_fm:
                disp_rot = m_fm.group(1)
                disp_rot_detected = True
    except Exception:
        pass
info["display_output"] = disp_out
info["display_mode"] = disp_mode
info["display_rotation"] = disp_rot if disp_rot_detected else ""
info["hdmi_connected"] = bool(disp_out)
info["xrandr_modes"] = xrandr_modes
disp_power = wl_power
if disp_power is None:
    try:
        drm_root = "/sys/class/drm"
        if os.path.isdir(drm_root):
            conn_hdmi = []
            for entry in sorted(os.listdir(drm_root)):
                if "-HDMI-" not in entry:
                    continue
                cdir = os.path.join(drm_root, entry)
                st_path = os.path.join(cdir, "status")
                if not os.path.isfile(st_path):
                    continue
                with open(st_path, "r") as f:
                    if f.read().strip().lower() != "connected":
                        continue
                en_val = ""
                dpms_val = ""
                if os.path.isfile(os.path.join(cdir, "enabled")):
                    with open(os.path.join(cdir, "enabled"), "r") as f:
                        en_val = f.read().strip().lower()
                if os.path.isfile(os.path.join(cdir, "dpms")):
                    with open(os.path.join(cdir, "dpms"), "r") as f:
                        dpms_val = f.read().strip().lower()
                conn_hdmi.append((en_val, dpms_val))
            if conn_hdmi:
                disp_power = 1 if any(e == "enabled" and d == "on" for e, d in conn_hdmi) else 0
    except Exception:
        pass
if disp_power is None and disp_out and not disp_out.upper().startswith("XWAYLAND"):
    try:
        xsq = subprocess.check_output(["xset", "q"], env=dict(os.environ, DISPLAY=":0"), stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", errors="ignore")
        if re.search(r"Monitor is (Off|Standby|Suspend)", xsq):
            disp_power = 0
        elif "Monitor is On" in xsq:
            disp_power = 1
    except Exception:
        pass
if disp_power is None:
    dp = _run(["vcgencmd", "display_power"])
    disp_power = 1 if "display_power=1" in dp else (0 if "display_power=0" in dp else None)
info["display_power"] = disp_power
info["cec_available"] = os.path.exists("/dev/cec0") or os.path.exists("/dev/cec1") or os.path.exists("/usr/bin/cec-client")
info["throttled"] = _run(["vcgencmd", "get_throttled"])

audio_ctl = ""
audio_vol = None
audio_muted = False
sc = _run(["amixer", "scontrols"])
ctls = re.findall(r"Simple mixer control '([^']+)'", sc)
for pref in ("HDMI", "PCM", "Master"):
    if pref in ctls:
        audio_ctl = pref
        break
if not audio_ctl and ctls:
    audio_ctl = ctls[0]
if audio_ctl:
    sg = _run(["amixer", "sget", audio_ctl])
    m_vol = re.search(r"\[(\d{1,3})%\]", sg)
    if m_vol:
        audio_vol = int(m_vol.group(1))
    if "[off]" in sg or audio_vol == 0:
        audio_muted = True

agent_cfg = {}
if os.path.isfile("/etc/ondeck-agent/config.json"):
    try:
        with open("/etc/ondeck-agent/config.json", "r") as f:
            agent_cfg = json.load(f)
    except Exception:
        pass
info["agent_config"] = agent_cfg
if agent_cfg.get("mute_audio", True):
    audio_muted = True
info["audio_control"] = audio_ctl
info["audio_volume_pct"] = audio_vol
info["audio_muted"] = audio_muted

def _iface_info(name):
    st = "DOWN"
    ip_addr = ""
    mac = ""
    try:
        with open(f"/sys/class/net/{name}/operstate", "r") as f:
            st = f.read().strip().upper()
    except Exception:
        pass
    try:
        with open(f"/sys/class/net/{name}/address", "r") as f:
            mac = f.read().strip()
    except Exception:
        pass
    out = _run(["ip", "-4", "-brief", "addr", "show", "dev", name])
    m_ip = re.search(r"(\d+\.\d+\.\d+\.\d+)(?:/\d+)?", out)
    if m_ip:
        ip_addr = m_ip.group(1)
    return st, ip_addr, mac

eth_st, eth_ip, eth_mac = _iface_info("eth0")
wifi_st, wifi_ip, wifi_mac = _iface_info("wlan0")
wifi_radio = _run(["nmcli", "radio", "wifi"]).strip().lower()
wifi_enabled = (wifi_radio == "enabled") if wifi_radio else (wifi_st != "DOWN")
wifi_ssid = _run(["iwgetid", "-r"])
wifi_signal = ""
if wifi_st == "UP":
    wl = _run(["iw", "dev", "wlan0", "link"])
    m_sig = re.search(r"signal:\s*([-\d]+\s*dBm)", wl)
    if m_sig:
        wifi_signal = m_sig.group(1)
info["eth_state"] = eth_st
info["eth_ip"] = eth_ip
info["eth_mac"] = eth_mac
info["wifi_state"] = wifi_st
info["wifi_ip"] = wifi_ip
info["wifi_mac"] = wifi_mac
info["wifi_enabled"] = wifi_enabled
info["wifi_ssid"] = wifi_ssid
info["wifi_signal"] = wifi_signal
info["dhcp_mode"] = "DHCP (Auto)"
info["ips"] = [x for x in _run(["hostname", "-I"]).split() if x]

try:
    if os.path.isfile("/usr/local/bin/ondeck-switch") and os.access("/usr/local/bin/ondeck-switch", os.X_OK):
        s_raw = _run(["/usr/local/bin/ondeck-switch", "status"])
    else:
        ds = _run(["systemctl", "is-active", "digital-signage.service"]) or "inactive"
        wd = _run(["systemctl", "is-active", "yodeckwdg.service"]) or "inactive"
        cb = _run(["systemctl", "is-active", "cb_daemon.service"]) or "inactive"
        dse = _run(["systemctl", "is-enabled", "digital-signage.service"]) or "unknown"
        wde = _run(["systemctl", "is-enabled", "yodeckwdg.service"]) or "unknown"
        cbe = _run(["systemctl", "is-enabled", "cb_daemon.service"]) or "unknown"
        mode = "yodeck" if ds == "active" else "stopped"
        lines = [
            f"MODE={mode}",
            f"digital-signage.service={ds}/{dse}",
            f"yodeckwdg.service={wd}/{wde}",
            f"cb_daemon.service={cb}/{cbe}",
            "ondeck-agent.service=not-installed",
        ]
        for u in ("sshd", "snmpd", "netdaemon.service"):
            lines.append(f"mgmt:{u}={_run(['systemctl', 'is-active', u]) or 'inactive'}")
        s_raw = "\n".join(lines)
except Exception:
    s_raw = ""
info["status_raw"] = s_raw
print(json.dumps(info))
"""

SCREENSHOT_PY = r"""
import base64, ctypes, json, os, re, struct, subprocess, sys, zlib

def _png_chunk(tag, data):
    return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

def _encode_png(width, height, rgb_rows):
    raw = b"".join(rgb_rows)
    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw, 1)) + _png_chunk(b"IEND", b"")

def _detect_display_rotation():
    try:
        xr = subprocess.check_output(
            ["xrandr", "--current"],
            env=dict(os.environ, DISPLAY=":0"),
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).decode("utf-8", errors="ignore")
        m = re.search(r"\bconnected\b[^\n]*?\b(left|right|inverted)\b\s*\(", xr)
        if m:
            return m.group(1)
    except Exception:
        pass
    try:
        if os.path.isfile("/etc/ondeck-agent/config.json"):
            with open("/etc/ondeck-agent/config.json", "r") as f:
                rot = str(json.load(f).get("rotation") or "").strip().lower()
            if rot in ("left", "right", "inverted"):
                return rot
    except Exception:
        pass
    try:
        if os.path.isfile("/root/.fix_mode.sh"):
            with open("/root/.fix_mode.sh", "r") as f:
                txt = f.read()
            m = re.search(r"--rotate\s+(left|right|inverted)", txt)
            if m:
                return m.group(1)
    except Exception:
        pass
    return ""

def _capture_dispmanx():
    class ModeInfo(ctypes.Structure):
        _fields_ = [
            ("width", ctypes.c_int32),
            ("height", ctypes.c_int32),
            ("transform", ctypes.c_int32),
            ("input_format", ctypes.c_int32),
        ]

    class Rect(ctypes.Structure):
        _fields_ = [
            ("x", ctypes.c_int32),
            ("y", ctypes.c_int32),
            ("width", ctypes.c_int32),
            ("height", ctypes.c_int32),
        ]

    bcm = ctypes.CDLL("/opt/vc/lib/libbcm_host.so")
    bcm.bcm_host_init()
    dpy = bcm.vc_dispmanx_display_open(0)
    if not dpy:
        raise RuntimeError("vc_dispmanx_display_open(0) failed")
    res = 0
    try:
        info = ModeInfo()
        if bcm.vc_dispmanx_display_get_info(dpy, ctypes.byref(info)) != 0:
            raise RuntimeError("vc_dispmanx_display_get_info failed")
        w, h = int(info.width), int(info.height)
        if w <= 0 or h <= 0:
            raise RuntimeError("Invalid DispmanX size %dx%d" % (w, h))
        pitch = ((w * 3) + 63) & ~63
        res_handle = ctypes.c_uint32(0)
        # VC_IMAGE_RGB888 = 5
        res = bcm.vc_dispmanx_resource_create(5, w, h, ctypes.byref(res_handle))
        if not res:
            raise RuntimeError("vc_dispmanx_resource_create failed")
        if bcm.vc_dispmanx_snapshot(dpy, res, 0) != 0:
            raise RuntimeError("vc_dispmanx_snapshot failed")
        rect = Rect(0, 0, w, h)
        buf = ctypes.create_string_buffer(pitch * h)
        if bcm.vc_dispmanx_resource_read_data(res, ctypes.byref(rect), buf, pitch) != 0:
            raise RuntimeError("vc_dispmanx_resource_read_data failed")
        raw = buf.raw if pitch == w * 3 else b"".join(buf.raw[y * pitch : y * pitch + w * 3] for y in range(h))
    finally:
        if res:
            bcm.vc_dispmanx_resource_delete(res)
        bcm.vc_dispmanx_display_close(dpy)

    rot = _detect_display_rotation()
    if os.path.exists("/usr/bin/ffmpeg"):
        vf = []
        if rot == "left":
            vf.append("transpose=1")
        elif rot == "right":
            vf.append("transpose=2")
        elif rot == "inverted":
            vf.append("hflip,vflip")
        vf.append("scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease")
        png = subprocess.check_output(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h), "-i", "pipe:0", "-vf", ",".join(vf), "-f", "image2", "-vcodec", "png", "-"],
            input=raw,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        if png.startswith(b"\x89PNG"):
            pw, ph = struct.unpack("!II", png[16:24])
            return pw, ph, png

    step = max(1, (max(w, h) + 959) // 960)
    out_w = (w + step - 1) // step
    out_h = (h + step - 1) // step
    rows = []
    for y in range(0, h, step):
        base = y * w * 3
        line = bytearray(1 + out_w * 3)
        pos = 1
        for x in range(0, w, step):
            off = base + x * 3
            line[pos : pos + 3] = raw[off : off + 3]
            pos += 3
        rows.append(bytes(line))
    return out_w, out_h, _encode_png(out_w, out_h, rows)

def _capture_x11():
    class XImage(ctypes.Structure):
        _fields_ = [
            ("width", ctypes.c_int), ("height", ctypes.c_int),
            ("xoffset", ctypes.c_int), ("format", ctypes.c_int),
            ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
            ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
            ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
            ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int),
            ("red_mask", ctypes.c_ulong), ("green_mask", ctypes.c_ulong),
            ("blue_mask", ctypes.c_ulong), ("obdata", ctypes.c_void_p),
        ]

    xlib = ctypes.CDLL("libX11.so.6")
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    xlib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    xlib.XDefaultRootWindow.restype = ctypes.c_ulong
    xlib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
    xlib.XGetWindowAttributes.restype = ctypes.c_int
    xlib.XGetImage.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
        ctypes.c_ulong, ctypes.c_int,
    ]
    xlib.XGetImage.restype = ctypes.POINTER(XImage)
    xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]

    dpy = xlib.XOpenDisplay(b":0")
    if not dpy:
        raise RuntimeError("Cannot open X11 display :0")
    try:
        root = xlib.XDefaultRootWindow(dpy)
        attr_buf = ctypes.create_string_buffer(256)
        if not xlib.XGetWindowAttributes(dpy, root, attr_buf):
            raise RuntimeError("XGetWindowAttributes failed")
        _, _, w, h = struct.unpack_from("iiii", attr_buf.raw, 0)
        if w <= 0 or h <= 0:
            raise RuntimeError(f"Invalid root window size {w}x{h}")
        img_ptr = xlib.XGetImage(dpy, root, 0, 0, w, h, 0xFFFFFFFF, 2)
        if not img_ptr:
            raise RuntimeError("XGetImage failed")
        img = img_ptr.contents
        bpp = img.bits_per_pixel // 8
        if bpp not in (3, 4):
            raise RuntimeError(f"Unsupported bits_per_pixel={img.bits_per_pixel}")
        stride = img.bytes_per_line
        buf = ctypes.string_at(img.data, stride * h)

        def _shift(mask):
            s = 0
            while mask and (mask & 1) == 0:
                mask >>= 1
                s += 1
            return s

        r_sh, g_sh, b_sh = _shift(img.red_mask), _shift(img.green_mask), _shift(img.blue_mask)
        step = max(1, (max(w, h) + 959) // 960)
        out_w = (w + step - 1) // step
        out_h = (h + step - 1) // step
        rows = []

        if sys.byteorder == "little" and r_sh in (0, 8, 16) and g_sh in (0, 8, 16) and b_sh in (0, 8, 16):
            ri, gi, bi = r_sh // 8, g_sh // 8, b_sh // 8
            px_step = step * bpp
            end = w * bpp
            for y in range(0, h, step):
                base = y * stride
                row_bytes = buf[base : base + end]
                line = bytearray(1 + out_w * 3)
                line[1::3] = row_bytes[ri::px_step][:out_w]
                line[2::3] = row_bytes[gi::px_step][:out_w]
                line[3::3] = row_bytes[bi::px_step][:out_w]
                rows.append(bytes(line))
        else:
            for y in range(0, h, step):
                base = y * stride
                line = bytearray(1 + out_w * 3)
                pos = 1
                for x in range(0, w, step):
                    off = base + x * bpp
                    if bpp == 4:
                        px = struct.unpack_from("<I", buf, off)[0]
                    else:
                        px = buf[off] | (buf[off + 1] << 8) | (buf[off + 2] << 16)
                    line[pos] = (px & img.red_mask) >> r_sh if img.red_mask else 0
                    line[pos + 1] = (px & img.green_mask) >> g_sh if img.green_mask else 0
                    line[pos + 2] = (px & img.blue_mask) >> b_sh if img.blue_mask else 0
                    pos += 3
                rows.append(bytes(line))

        return out_w, out_h, _encode_png(out_w, out_h, rows)
    finally:
        xlib.XCloseDisplay(dpy)

# 1. Wayland (cage + grim) screenshot path for tear-free Bookworm/Trixie kiosks
if os.path.exists("/usr/bin/grim") and os.path.isdir("/run/ondeck-wayland"):
    try:
        wl_socks = sorted(f for f in os.listdir("/run/ondeck-wayland") if f.startswith("wayland-") and not f.endswith(".lock"))
        if wl_socks:
            env_wl = dict(os.environ, XDG_RUNTIME_DIR="/run/ondeck-wayland", WAYLAND_DISPLAY=wl_socks[0])
            raw_png = subprocess.check_output(["/usr/bin/grim", "-"], env=env_wl, stderr=subprocess.DEVNULL, timeout=10)
            if raw_png.startswith(b"\x89PNG"):
                png = raw_png
                if os.path.exists("/usr/bin/ffmpeg"):
                    try:
                        scaled = subprocess.check_output(
                            ["ffmpeg", "-y", "-loglevel", "error", "-i", "pipe:0", "-vf", "scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease", "-f", "image2", "-vcodec", "png", "-"],
                            input=raw_png, stderr=subprocess.DEVNULL, timeout=10,
                        )
                        if scaled.startswith(b"\x89PNG"):
                            png = scaled
                    except Exception:
                        pass
                w, h = struct.unpack("!II", png[16:24])
                print(json.dumps({"width": w, "height": h, "png_b64": base64.b64encode(png).decode("ascii"), "method": "grim"}))
                sys.exit(0)
    except Exception:
        pass

# 2. Broadcom DispmanX path (Raspbian Buster / omxplayer hardware overlay + Chromium composite)
has_x0 = os.path.exists("/tmp/.X11-unix/X0")
has_omx = False
try:
    has_omx = subprocess.call(["pgrep", "-x", "omxplayer.bin"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
except Exception:
    pass
if os.path.exists("/opt/vc/lib/libbcm_host.so") and (has_x0 or has_omx):
    try:
        w, h, png = _capture_dispmanx()
        print(json.dumps({"width": w, "height": h, "png_b64": base64.b64encode(png).decode("ascii"), "method": "dispmanx"}))
        sys.exit(0)
    except Exception:
        pass

# 3. X11 ffmpeg x11grab fallback
if os.path.exists("/usr/bin/ffmpeg") and has_x0:
    try:
        xr = subprocess.check_output(["xrandr", "--current"], env=dict(os.environ, DISPLAY=":0"), stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", errors="ignore")
        m = re.search(r"current\s+(\d+)\s*x\s*(\d+)", xr)
        sz = f"{m.group(1)}x{m.group(2)}" if m else "1920x1080"
        png = subprocess.check_output(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "x11grab", "-video_size", sz, "-i", ":0.0", "-frames:v", "1", "-vf", "scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease", "-f", "image2", "-vcodec", "png", "-"],
            env=dict(os.environ, DISPLAY=":0"),
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        if png.startswith(b"\x89PNG"):
            w, h = struct.unpack("!II", png[16:24])
            print(json.dumps({"width": w, "height": h, "png_b64": base64.b64encode(png).decode("ascii"), "method": "ffmpeg"}))
            sys.exit(0)
    except Exception:
        pass

# 4. Direct X11 root-window capture fallback + graceful JSON error when display is not up yet
try:
    w, h, png = _capture_x11()
    print(json.dumps({"width": w, "height": h, "png_b64": base64.b64encode(png).decode("ascii"), "method": "x11"}))
except Exception as exc:
    has_wl = False
    if os.path.isdir("/run/ondeck-wayland"):
        try:
            has_wl = any(f.startswith("wayland-") and not f.endswith(".lock") for f in os.listdir("/run/ondeck-wayland"))
        except Exception:
            pass
    agent_running = False
    try:
        agent_running = subprocess.call(["pgrep", "-f", "ondeck-agent/agent.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except Exception:
        pass
    if not has_x0 and not has_wl and agent_running:
        print(json.dumps({"error": "Display is still initializing (agent starting kiosk / syncing cache) — retry in a few seconds"}))
    else:
        print(json.dumps({"error": str(exc)}))
"""

WIFI_SCAN_PY = r"""
import json, re, subprocess
nets = {}
try:
    out = subprocess.check_output(
        ["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY,FREQ", "dev", "wifi", "list", "--rescan", "yes"],
        stderr=subprocess.DEVNULL, timeout=15
    ).decode("utf-8", errors="ignore")
    for line in out.splitlines():
        parts = line.split(":")
        if len(parts) < 4:
            continue
        ssid = parts[0].strip()
        if not ssid:
            continue
        try:
            sig = int(parts[1].strip())
        except Exception:
            sig = 0
        sec = parts[2].strip() or "Open"
        freq = parts[3].strip()
        band = "5 GHz" if freq.startswith("5") else ("2.4 GHz" if freq.startswith("2") else "")
        prev = nets.get(ssid)
        if not prev or sig > prev["signal"]:
            nets[ssid] = {"ssid": ssid, "signal": sig, "security": sec, "band": band}
except Exception:
    pass
if not nets:
    try:
        out = subprocess.check_output(["iw", "dev", "wlan0", "scan"], stderr=subprocess.DEVNULL, timeout=15).decode("utf-8", errors="ignore")
        cur_ssid, cur_sig, cur_freq = "", 0, ""
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("BSS "):
                if cur_ssid and (cur_ssid not in nets or cur_sig > nets[cur_ssid]["signal"]):
                    nets[cur_ssid] = {"ssid": cur_ssid, "signal": cur_sig, "security": "WPA/WPA2", "band": cur_freq}
                cur_ssid, cur_sig, cur_freq = "", 0, ""
            elif s.startswith("SSID:"):
                cur_ssid = s.split(":", 1)[1].strip()
            elif s.startswith("signal:"):
                m = re.search(r"([-\d]+)", s)
                if m:
                    dbm = int(m.group(1))
                    cur_sig = max(0, min(100, 2 * (dbm + 100)))
            elif s.startswith("freq:"):
                fv = s.split(":", 1)[1].strip()
                cur_freq = "5 GHz" if fv.startswith("5") else "2.4 GHz"
        if cur_ssid and (cur_ssid not in nets or cur_sig > nets[cur_ssid]["signal"]):
            nets[cur_ssid] = {"ssid": cur_ssid, "signal": cur_sig, "security": "WPA/WPA2", "band": cur_freq}
    except Exception:
        pass
print(json.dumps({"networks": sorted(nets.values(), key=lambda x: x["signal"], reverse=True)}))
"""

if action == "status":
    ok, auth, out = run_on_pi(ip, STATUS_CMD)
elif action == "install":
    install_payload = {
        "files_b64": opts["files_b64"],
        "server_url": opts["server_url"],
        "screen_id": opts.get("screen_id") or "",
        "activate": bool(opts.get("activate")),
        "device_token": opts.get("device_token") or "",
    }
    installer_py = (
        "import base64, json, os, shutil, subprocess, sys, tempfile\n"
        "p = json.load(sys.stdin)\n"
        "tmp = tempfile.mkdtemp(prefix='ondeck-install-')\n"
        "try:\n"
        "    for fn, b64 in p['files_b64'].items():\n"
        "        safe = os.path.basename(fn)\n"
        "        dest = os.path.join(tmp, safe)\n"
        "        with open(dest, 'wb') as f:\n"
        "            f.write(base64.b64decode(b64))\n"
        "        if safe in ('install.sh', 'ondeck-switch', 'agent.py', 'ondeck-wifi-watchdog'):\n"
        "            os.chmod(dest, 0o755)\n"
        "    cmd = [os.path.join(tmp, 'install.sh'), '--server', p['server_url']]\n"
        "    if p.get('screen_id'):\n"
        "        cmd.extend(['--screen-id', p['screen_id']])\n"
        "    if p.get('activate'):\n"
        "        cmd.append('--activate')\n"
        "    env = dict(os.environ)\n"
        "    if p.get('device_token'):\n"
        "        env['ONDECK_DEVICE_TOKEN'] = str(p['device_token']).strip()\n"
        "    r = subprocess.run(cmd, env=env)\n"
        "    raise SystemExit(r.returncode)\n"
        "finally:\n"
        "    shutil.rmtree(tmp, ignore_errors=True)\n"
    )
    inst_b64 = base64.b64encode(installer_py.encode("utf-8")).decode("ascii")
    ok, auth, out = run_on_pi(
        ip,
        f"python3 -c 'import base64; exec(base64.b64decode(\"{inst_b64}\").decode())'",
        timeout=90,
        stdin_data=json.dumps(install_payload) + "\n",
    )
elif action == "switch":
    mode = opts["mode"]
    if mode not in ("ondeck", "yodeck"):
        ok, auth, out = False, "none", f"Invalid mode: {mode}"
    else:
        cmd = (
            'if [ ! -x /usr/local/bin/ondeck-switch ]; then '
            'echo "AGENT_NOT_INSTALLED"; exit 12; '
            'fi; '
            f'/usr/local/bin/ondeck-switch {shlex.quote(mode)}'
        )
        ok, auth, out = run_on_pi(ip, cmd)
elif action == "device_info":
    b64 = base64.b64encode(DEVICE_INFO_PY.encode("utf-8")).decode("ascii")
    cmd = f"python3 -c 'import base64; exec(base64.b64decode(\"{b64}\").decode())'"
    ok, auth, out = run_on_pi(ip, cmd, timeout=25)
elif action == "screenshot":
    b64 = base64.b64encode(SCREENSHOT_PY.encode("utf-8")).decode("ascii")
    cmd = f"python3 -c 'import base64; exec(base64.b64decode(\"{b64}\").decode())'"
    ok, auth, out = run_on_pi(ip, cmd, timeout=25)
elif action == "scan_wifi":
    b64 = base64.b64encode(WIFI_SCAN_PY.encode("utf-8")).decode("ascii")
    cmd = f"python3 -c 'import base64; exec(base64.b64decode(\"{b64}\").decode())'"
    ok, auth, out = run_on_pi(ip, cmd, timeout=25)
elif action == "device_action":
    cname = opts["command"]
    if cname == "reload_player":
        cmd = (
            'if systemctl is-active --quiet ondeck-agent.service; then '
            'systemctl restart ondeck-agent.service && echo "Reloaded ondeck-agent.service"; '
            'elif systemctl is-active --quiet digital-signage.service; then '
            'systemctl restart digital-signage.service && echo "Reloaded digital-signage.service"; '
            'elif [ -f /etc/systemd/system/ondeck-agent.service ]; then '
            'systemctl start ondeck-agent.service && echo "Started ondeck-agent.service"; '
            'else echo "No player service installed"; exit 1; fi'
        )
    elif cname == "reboot":
        cmd = "nohup bash -c 'sleep 1; /sbin/reboot' >/dev/null 2>&1 </dev/null & echo 'Reboot scheduled'"
    elif cname == "shutdown":
        cmd = "nohup bash -c 'sleep 1; /sbin/poweroff' >/dev/null 2>&1 </dev/null & echo 'Shutdown scheduled'"
    elif cname == "display_on":
        cmd = (
            'WL_DONE=0; '
            'SOCK="$(ls -1 /run/ondeck-wayland/wayland-* 2>/dev/null | grep -v "\\.lock$" | head -n1 || true)"; '
            'if [ -n "$SOCK" ] && [ -S "$SOCK" ] && command -v wlr-randr >/dev/null 2>&1; then '
            '  WLD="$(basename "$SOCK")"; '
            '  TF="$(python3 -c "import json,os; m={\'normal\':\'normal\',\'right\':\'90\',\'inverted\':\'180\',\'left\':\'270\'}; p=\'/etc/ondeck-agent/config.json\'; r=(json.load(open(p)).get(\'rotation\',\'\').strip().lower() if os.path.isfile(p) else \'\'); print(m.get(r,\'\'))" 2>/dev/null || true)"; '
            '  OUTS="$(XDG_RUNTIME_DIR=/run/ondeck-wayland WAYLAND_DISPLAY="$WLD" wlr-randr 2>/dev/null | awk \'/^[^[:space:]]/{print $1}\')"; '
            '  for OUT in $OUTS; do '
            '    if [ -n "$TF" ]; then '
            '      XDG_RUNTIME_DIR=/run/ondeck-wayland WAYLAND_DISPLAY="$WLD" wlr-randr --output "$OUT" --on --transform "$TF" >/dev/null 2>&1 && WL_DONE=1 || true; '
            '    else '
            '      XDG_RUNTIME_DIR=/run/ondeck-wayland WAYLAND_DISPLAY="$WLD" wlr-randr --output "$OUT" --on >/dev/null 2>&1 && WL_DONE=1 || true; '
            '    fi; '
            '  done; '
            'fi; '
            'if [ "$WL_DONE" = "0" ]; then '
            '  vcgencmd display_power 1 2>/dev/null || true; '
            '  DISPLAY=:0 xset dpms force on 2>/dev/null || true; '
            '  DISPLAY=:0 xset -dpms s off s noblank 2>/dev/null || true; '
            'fi; '
            'if command -v cec-ctl >/dev/null 2>&1; then '
            '  for d in /dev/cec0 /dev/cec1; do '
            '    if [ -e "$d" ]; then '
            '      cec-ctl -d "$d" --playback >/dev/null 2>&1 || true; '
            '      cec-ctl -d "$d" --to 0 --image-view-on >/dev/null 2>&1 || true; '
            '    fi; '
            '  done; '
            'fi; '
            'command -v cec-client >/dev/null 2>&1 && echo "on 0" | cec-client -s -d 1 >/dev/null 2>&1 || true; '
            'echo "Display ON sent"'
        )
    elif cname == "display_off":
        cmd = (
            'WL_DONE=0; '
            'SOCK="$(ls -1 /run/ondeck-wayland/wayland-* 2>/dev/null | grep -v "\\.lock$" | head -n1 || true)"; '
            'if [ -n "$SOCK" ] && [ -S "$SOCK" ] && command -v wlr-randr >/dev/null 2>&1; then '
            '  WLD="$(basename "$SOCK")"; '
            '  OUTS="$(XDG_RUNTIME_DIR=/run/ondeck-wayland WAYLAND_DISPLAY="$WLD" wlr-randr 2>/dev/null | awk \'/^[^[:space:]]/{print $1}\')"; '
            '  for OUT in $OUTS; do '
            '    XDG_RUNTIME_DIR=/run/ondeck-wayland WAYLAND_DISPLAY="$WLD" wlr-randr --output "$OUT" --off >/dev/null 2>&1 && WL_DONE=1 || true; '
            '  done; '
            'fi; '
            'if [ "$WL_DONE" = "0" ]; then '
            '  DISPLAY=:0 xset +dpms 2>/dev/null || true; '
            '  DISPLAY=:0 xset dpms force off 2>/dev/null || true; '
            '  vcgencmd display_power 0 2>/dev/null || true; '
            'fi; '
            'if command -v cec-ctl >/dev/null 2>&1; then '
            '  for d in /dev/cec0 /dev/cec1; do '
            '    if [ -e "$d" ]; then '
            '      cec-ctl -d "$d" --playback >/dev/null 2>&1 || true; '
            '      cec-ctl -d "$d" --to 0 --standby >/dev/null 2>&1 || true; '
            '    fi; '
            '  done; '
            'fi; '
            'command -v cec-client >/dev/null 2>&1 && echo "standby 0" | cec-client -s -d 1 >/dev/null 2>&1 || true; '
            'echo "Display OFF sent"'
        )
    elif cname == "clear_cache":
        cmd = (
            'CACHE_DIR=$(python3 -c "import json,os; p=\\"/etc/ondeck-agent/config.json\\"; print(json.load(open(p)).get(\\"cache_dir\\",\\"\\") if os.path.isfile(p) else \\"\\")"); '
            'case "$CACHE_DIR" in '
            '  /ds_storage/ondeck/*|/var/lib/ondeck/*) '
            '    find "$CACHE_DIR" -mindepth 1 -delete 2>/dev/null || true; '
            '    echo "Cleared cache: $CACHE_DIR";; '
            '  *) echo "Skipped unsafe/missing cache_dir: $CACHE_DIR"; exit 1;; '
            'esac; '
            'if systemctl is-active --quiet ondeck-agent.service; then '
            '  systemctl restart ondeck-agent.service && echo "Restarted ondeck-agent.service"; '
            'fi'
        )
    elif cname == "set_volume":
        vol = int(opts["volume"])
        muted = opts.get("muted")
        eff_muted = bool(muted) or (vol == 0)
        eff_vol = 0 if eff_muted else vol
        sound_out = opts.get("sound_output") or ("muted" if eff_muted else "auto")
        upd_py = (
            "import json, os\n"
            "p = '/etc/ondeck-agent/config.json'\n"
            "if os.path.isfile(p):\n"
            "    d = json.load(open(p))\n"
            f"    d['mute_audio'] = {eff_muted!r}\n"
            f"    d['sound_output'] = {sound_out!r}\n"
            "    open(p, 'w').write(json.dumps(d, indent=2) + '\\n')\n"
        )
        upd_b64 = base64.b64encode(upd_py.encode("utf-8")).decode("ascii")
        mute_cmd = (
            f'amixer sset "$CTL" 0% mute >/dev/null 2>&1 || amixer sset "$CTL" 0% >/dev/null; echo "Audio muted (Sound OFF)"'
            if eff_muted
            else f'amixer sset "$CTL" {eff_vol}% unmute >/dev/null 2>&1 || amixer sset "$CTL" {eff_vol}% >/dev/null; echo "Set $CTL volume to {eff_vol}% (unmuted)"'
        )
        cmd = (
            f'python3 -c \'import base64; exec(base64.b64decode("{upd_b64}").decode())\'; '
            'CTL=""; '
            'SC="$(amixer scontrols 2>/dev/null || true)"; '
            'for p in HDMI PCM Master; do '
            '  echo "$SC" | grep -q "\'$p\'" && CTL="$p" && break; '
            'done; '
            'if [ -z "$CTL" ]; then '
            '  CTL="$(echo "$SC" | sed -n "s/.*\'\\([^\']*\\)\'.*/\\1/p" | head -n1)"; '
            'fi; '
            'if [ -z "$CTL" ]; then echo "Updated config (no ALSA mixer control found)"; exit 0; fi; '
            + mute_cmd
        )
    elif cname == "set_watchdog":
        allow_rb = "1" if opts.get("watchdog_allow_reboot") else "0"
        fails = max(6, min(120, int(opts.get("watchdog_reboot_after_fails") or 15)))
        conf_body = f"ALLOW_REBOOT={allow_rb}\nREBOOT_AFTER_FAILS={fails}\n"
        conf_b64 = base64.b64encode(conf_body.encode("ascii")).decode("ascii")
        cmd = (
            f"mkdir -p /etc/ondeck && "
            f"python3 -c 'import base64; open(\"/etc/ondeck/wifi-watchdog.conf\",\"wb\").write(base64.b64decode(\"{conf_b64}\"))' && "
            f"chmod 644 /etc/ondeck/wifi-watchdog.conf && "
            f"echo 'Watchdog config updated (ALLOW_REBOOT={allow_rb}, REBOOT_AFTER_FAILS={fails})'"
        )
    elif cname == "set_network":
        net_opts = {
            "ethernet_dhcp": bool(opts.get("ethernet_dhcp", True)),
            "wifi_enabled": opts.get("wifi_enabled"),
            "wifi_ssid": (opts.get("wifi_ssid") or "").strip(),
            "wifi_mode": (opts.get("wifi_mode") or "wpa").strip().lower(),
            "wifi_psk": opts.get("wifi_psk") or "",
            "wifi_hidden": bool(opts.get("wifi_hidden", False)),
            "wifi_5ghz": bool(opts.get("wifi_5ghz", True)),
            "ntp_servers": (opts.get("ntp_servers") or "").strip(),
        }
        apply_net_py = (
            "import json, os, re, subprocess, sys, uuid\n"
            "o = json.load(sys.stdin)\n"
            "msgs = []\n"
            "nm_dir = '/etc/NetworkManager/system-connections'\n"
            "if o.get('ethernet_dhcp', True):\n"
            "    eth_file = os.path.join(nm_dir, 'ondeck-eth.nmconnection')\n"
            "    if os.path.exists(eth_file):\n"
            "        os.unlink(eth_file)\n"
            "    try:\n"
            "        out = subprocess.check_output(['nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show'], stderr=subprocess.DEVNULL).decode()\n"
            "        for ln in out.splitlines():\n"
            "            parts = ln.split(':', 1)\n"
            "            if len(parts) == 2 and parts[1] == '802-3-ethernet':\n"
            "                subprocess.call(['nmcli', 'connection', 'modify', parts[0], 'ipv4.method', 'auto', 'ipv4.addresses', '', 'ipv4.gateway', '', 'ipv4.dns', ''], stderr=subprocess.DEVNULL)\n"
            "    except Exception:\n"
            "        pass\n"
            "    msgs.append('Ethernet (eth0) set to DHCP (auto)')\n"
            "we = o.get('wifi_enabled')\n"
            "if we is False:\n"
            "    eth_ip = subprocess.check_output(['ip', '-4', 'addr', 'show', 'dev', 'eth0'], stderr=subprocess.DEVNULL).decode(errors='ignore')\n"
            "    if 'inet ' not in eth_ip:\n"
            "        print('Refusing to disable Wi-Fi while Ethernet (eth0) has no active IPv4 lease.')\n"
            "        raise SystemExit(1)\n"
            "    subprocess.call(['nmcli', 'connection', 'modify', 'ondeck-wifi', 'connection.autoconnect', 'no'], stderr=subprocess.DEVNULL)\n"
            "    subprocess.call(['nmcli', 'radio', 'wifi', 'off'], stderr=subprocess.DEVNULL)\n"
            "    msgs.append('Wi-Fi disabled (Ethernet DHCP active)')\n"
            "elif we is True:\n"
            "    ssid = re.sub(r'[\\r\\n]+', '', o.get('wifi_ssid') or '').strip()\n"
            "    if not ssid:\n"
            "        print('Wi-Fi SSID is required.')\n"
            "        raise SystemExit(1)\n"
            "    mode = o.get('wifi_mode') or 'wpa'\n"
            "    psk = re.sub(r'[\\r\\n]+', '', o.get('wifi_psk') or '')\n"
            "    wifi_file = os.path.join(nm_dir, 'ondeck-wifi.nmconnection')\n"
            "    if not psk and mode != 'open' and os.path.isfile(wifi_file):\n"
            "        for ln in open(wifi_file, 'r', errors='ignore'):\n"
            "            if ln.startswith('psk='):\n"
            "                psk = ln.split('=', 1)[1].strip()\n"
            "                break\n"
            "    if mode != 'open' and not psk:\n"
            "        print('Wi-Fi PSK is required when enabling secured Wi-Fi.')\n"
            "        raise SystemExit(1)\n"
            "    subprocess.call(['rfkill', 'unblock', 'wifi'], stderr=subprocess.DEVNULL)\n"
            "    subprocess.call(['nmcli', 'radio', 'wifi', 'on'], stderr=subprocess.DEVNULL)\n"
            "    subprocess.call(['iw', 'reg', 'set', 'US'], stderr=subprocess.DEVNULL)\n"
            "    os.makedirs(nm_dir, exist_ok=True)\n"
            "    cuuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, 'ondeck-wifi-' + ssid))\n"
            "    lines = [\n"
            "        '[connection]', 'id=ondeck-wifi', f'uuid={cuuid}', 'type=wifi', 'interface-name=wlan0', 'autoconnect=true', 'autoconnect-priority=100', '',\n"
            "        '[wifi]', 'mode=infrastructure', f'ssid={ssid}',\n"
            "    ]\n"
            "    if o.get('wifi_5ghz', True):\n"
            "        lines.append('band=a')\n"
            "    if o.get('wifi_hidden', False):\n"
            "        lines.append('hidden=true')\n"
            "    if mode != 'open':\n"
            "        km = 'none' if mode == 'wep' else 'wpa-psk'\n"
            "        lines.extend(['', '[wifi-security]', f'key-mgmt={km}', f'psk={psk}'])\n"
            "    lines.extend(['', '[ipv4]', 'method=auto', '', '[ipv6]', 'method=auto', ''])\n"
            "    with open(wifi_file, 'w') as f:\n"
            "        f.write('\\n'.join(lines))\n"
            "    os.chmod(wifi_file, 0o600)\n"
            "    # Fallback wpa_supplicant.conf\n"
            "    safe_ssid = ssid.replace('\\\\', '\\\\\\\\').replace('\"', '\\\\\"')\n"
            "    safe_psk = psk.replace('\\\\', '\\\\\\\\').replace('\"', '\\\\\"')\n"
            "    os.makedirs('/etc/wpa_supplicant', exist_ok=True)\n"
            "    wpa = ['country=US', 'ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev', 'update_config=0', 'network={', f'    ssid=\"{safe_ssid}\"']\n"
            "    if mode == 'open':\n"
            "        wpa.append('    key_mgmt=NONE')\n"
            "    else:\n"
            "        wpa.append(f'    psk=\"{safe_psk}\"')\n"
            "    if o.get('wifi_hidden', False):\n"
            "        wpa.append('    scan_ssid=1')\n"
            "    if o.get('wifi_5ghz', True):\n"
            "        wpa.append('    freq_list=5180 5200 5220 5240 5260 5280 5300 5320 5500 5520 5540 5560 5580 5600 5660 5680 5700 5745 5765 5785 5805 5825 2412 2437 2462')\n"
            "    wpa.append('}')\n"
            "    with open('/etc/wpa_supplicant/wpa_supplicant.conf', 'w') as f:\n"
            "        f.write('\\n'.join(wpa) + '\\n')\n"
            "    os.chmod('/etc/wpa_supplicant/wpa_supplicant.conf', 0o600)\n"
            "    subprocess.call(['nmcli', 'connection', 'reload'], stderr=subprocess.DEVNULL)\n"
            "    subprocess.Popen(['bash', '-c', 'sleep 1; nmcli connection up ondeck-wifi >/dev/null 2>&1 || true'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)\n"
            "    msgs.append(f'Wi-Fi configured for {ssid} (DHCP auto, activation queued)')\n"
            "ntp = (o.get('ntp_servers') or '').strip()\n"
            "if ntp:\n"
            "    os.makedirs('/etc/systemd/timesyncd.conf.d', exist_ok=True)\n"
            "    clean_ntp = ' '.join(x.strip() for x in re.split(r'[\\s,]+', ntp) if x.strip())\n"
            "    with open('/etc/systemd/timesyncd.conf.d/ondeck.conf', 'w') as f:\n"
            "        f.write(f'[Time]\\nNTP={clean_ntp}\\n')\n"
            "    subprocess.call(['systemctl', 'restart', 'systemd-timesyncd'], stderr=subprocess.DEVNULL)\n"
            "    msgs.append(f'NTP updated: {clean_ntp}')\n"
            "print('; '.join(msgs) or 'No network changes applied.')\n"
        )
        an_b64 = base64.b64encode(apply_net_py.encode("utf-8")).decode("ascii")
        cmd = f"python3 -c 'import base64; exec(base64.b64decode(\"{an_b64}\").decode())'"
        ok, auth, out = run_on_pi(ip, cmd, timeout=30, stdin_data=json.dumps(net_opts) + "\n")
    elif cname == "set_display":
        rot = opts.get("rotation") or ""
        res = opts.get("resolution") or ""
        upd_py = (
            "import json, os\n"
            "p = '/etc/ondeck-agent/config.json'\n"
            "if os.path.isfile(p):\n"
            "    d = json.load(open(p))\n"
            + (f"    d['rotation'] = {rot!r}\n" if rot else "")
            + (f"    d['resolution'] = {res!r}\n" if res else "")
            + "    open(p, 'w').write(json.dumps(d, indent=2))\n"
        )
        upd_b64 = base64.b64encode(upd_py.encode("utf-8")).decode("ascii")
        xr_args = ""
        if rot:
            xr_args += f" --rotate {shlex.quote(rot)}"
        if res:
            xr_args += f" --mode {shlex.quote(res)}"
        cmd = (
            f'python3 -c \'import base64; exec(base64.b64decode("{upd_b64}").decode())\'; '
            'OUT="$(DISPLAY=:0 xrandr --current 2>/dev/null | awk \'/ connected/{print $1; exit}\')"; '
            'if [ -n "$OUT" ]; then '
            f'  DISPLAY=:0 xrandr --output "$OUT"{xr_args} && echo "Applied display on $OUT:{xr_args}"; '
            'else echo "No connected HDMI output found"; fi; '
            'if systemctl is-active --quiet ondeck-agent.service; then '
            '  systemctl restart ondeck-agent.service && echo "Restarted ondeck-agent.service"; '
            'fi'
        )
    else:
        ok, auth, out = False, "none", f"Unknown device command: {cname}"
    if cname in ("reload_player", "reboot", "shutdown", "display_on", "display_off", "clear_cache", "set_volume", "set_display", "set_watchdog"):
        ok, auth, out = run_on_pi(ip, cmd, timeout=30)
else:
    ok, auth, out = False, "none", f"Unknown action: {action}"

print(json.dumps({"ip": ip, "ok": ok, "auth": auth, "output": out}))
'''


def run_remote_action(
    ip: str,
    action: str,
    *,
    screen_id: str = "",
    mode: str = "",
    activate: bool = False,
    server_url: str = "",
    device_token: str = "",
    command: str = "",
    volume: Optional[int] = None,
    muted: Optional[bool] = None,
    sound_output: Optional[str] = None,
    rotation: Optional[str] = None,
    resolution: Optional[str] = None,
    ethernet_dhcp: Optional[bool] = None,
    wifi_enabled: Optional[bool] = None,
    wifi_ssid: Optional[str] = None,
    wifi_mode: Optional[str] = None,
    wifi_psk: Optional[str] = None,
    wifi_hidden: Optional[bool] = None,
    wifi_5ghz: Optional[bool] = None,
    ntp_servers: Optional[str] = None,
    watchdog_allow_reboot: Optional[bool] = None,
    watchdog_reboot_after_fails: Optional[int] = None,
) -> Dict[str, Any]:
    """Execute fleet actions on a Raspberry Pi via the configured SSH jump box."""
    clean_ip = _validate_ip(ip)
    if action not in _VALID_ACTIONS:
        raise ValueError(f"Unsupported fleet action: {action!r}")

    opts: Dict[str, Any] = {}
    if action == "install":
        if screen_id:
            _validate_screen_id(screen_id)
        files_b64 = {}
        for fn in ("agent.py", "ondeck-agent.service", "ondeck-switch", "install.sh", "ondeck-wifi-watchdog", "ondeck-wifi-watchdog.service", "ondeck-wifi-watchdog.timer"):
            files_b64[fn] = base64.b64encode((config.PLAYER_DIR / fn).read_bytes()).decode("ascii")
        opts = {
            "files_b64": files_b64,
            "server_url": (server_url or config.PUBLIC_URL).rstrip("/"),
            "screen_id": screen_id or "",
            "activate": bool(activate),
            "device_token": (device_token or "").strip(),
        }
    elif action == "switch":
        if mode not in _VALID_MODES:
            raise ValueError(f"Unsupported player mode: {mode!r}")
        opts = {"mode": mode}
    elif action == "device_action":
        if command not in _VALID_DEVICE_COMMANDS:
            raise ValueError(f"Unsupported device command: {command!r}")
        opts = {"command": command}
        if command == "set_volume":
            if volume is None or not (0 <= int(volume) <= 100):
                raise ValueError("Volume must be between 0 and 100")
            opts["volume"] = int(volume)
            if muted is not None:
                opts["muted"] = bool(muted)
            if sound_output:
                opts["sound_output"] = sound_output
        elif command == "set_display":
            if rotation:
                rot_clean = rotation.strip().lower()
                if rot_clean not in _VALID_ROTATIONS:
                    raise ValueError(f"Invalid rotation: {rotation!r}")
                opts["rotation"] = rot_clean
            if resolution:
                res_clean = resolution.strip()
                if not _RES_RE.match(res_clean):
                    raise ValueError(f"Invalid resolution: {resolution!r}")
                opts["resolution"] = res_clean
            if not opts.get("rotation") and not opts.get("resolution"):
                raise ValueError("Provide rotation and/or resolution")
        elif command == "set_watchdog":
            opts["watchdog_allow_reboot"] = bool(watchdog_allow_reboot)
            try:
                opts["watchdog_reboot_after_fails"] = max(6, min(120, int(watchdog_reboot_after_fails or 15)))
            except (TypeError, ValueError):
                opts["watchdog_reboot_after_fails"] = 15
        elif command == "set_network":
            clean_ssid = (wifi_ssid or "").strip()
            if wifi_enabled is True:
                if not clean_ssid or len(clean_ssid) > 64 or "\n" in clean_ssid or "\r" in clean_ssid:
                    raise ValueError("Invalid Wi-Fi SSID")
            opts.update({
                "ethernet_dhcp": True if ethernet_dhcp is None else bool(ethernet_dhcp),
                "wifi_enabled": wifi_enabled,
                "wifi_ssid": clean_ssid,
                "wifi_mode": (wifi_mode or "wpa").strip().lower(),
                "wifi_psk": wifi_psk or "",
                "wifi_hidden": bool(wifi_hidden),
                "wifi_5ghz": True if wifi_5ghz is None else bool(wifi_5ghz),
                "ntp_servers": (ntp_servers or "").strip(),
            })

    lock = _get_host_lock(clean_ip) if action in ("install", "switch", "device_action") else None
    if lock is not None and not lock.acquire(blocking=False):
        raise FleetBusyError(f"Another player operation is already running on {clean_ip}.")

    if not config.JUMP_HOST:
        return {
            "ip": clean_ip,
            "ok": False,
            "auth": "unconfigured",
            "output": "SSH jump host is not configured (set ONDECK_JUMP_HOST).",
            "mode": "unknown",
            "installed": None,
            "services": {},
            "mgmt": {},
        }

    try:
        known_hosts_data = ""
        strict_hk = bool(config.SSH_KNOWN_HOSTS)
        if strict_hk:
            if not os.path.isfile(config.SSH_KNOWN_HOSTS):
                return {
                    "ip": clean_ip,
                    "ok": False,
                    "auth": "host_key_missing",
                    "output": f"ONDECK_SSH_KNOWN_HOSTS file not found: {config.SSH_KNOWN_HOSTS}",
                    "mode": "unknown",
                    "installed": None,
                    "services": {},
                    "mgmt": {},
                }
            known_hosts_data = open(config.SSH_KNOWN_HOSTS, "r", encoding="utf-8", errors="replace").read()

        envelope = {
            "driver": REMOTE_EXEC,
            "action": action,
            "ip": clean_ip,
            "opts": opts,
            "known_hosts": config.SSH_KNOWN_HOSTS,
            "known_hosts_data": known_hosts_data,
            "strict_host_keys": strict_hk,
            "allow_password_fallback": bool(config.ALLOW_PASSWORD_FALLBACK),
        }
        remote_cmd = (
            "python3 -c 'import json,sys; p=json.load(sys.stdin); "
            "exec(compile(p[\"driver\"], \"<ondeck-fleet>\", \"exec\"), {\"__name__\":\"__main__\",\"FLEET_PAYLOAD\":p})'"
        )

        ssh_cmd = [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", "LogLevel=ERROR",
            "-o", "ConnectTimeout=8",
        ]
        if strict_hk:
            ssh_cmd.extend(["-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={config.SSH_KNOWN_HOSTS}"])
        else:
            ssh_cmd.extend(["-o", "StrictHostKeyChecking=accept-new", "-o", "UserKnownHostsFile=/dev/null"])

        if config.SSH_KEY_PATH and os.path.isfile(config.SSH_KEY_PATH):
            key_path = config.SSH_KEY_PATH
            try:
                st = os.stat(key_path)
                if (st.st_mode & 0o077) != 0:
                    # K8s Secret mounted with group-read (e.g. 0440): stage private 0600 copy for OpenSSH
                    staged = "/tmp/ondeck-ssh-key"
                    if not os.path.exists(staged) or os.path.getmtime(key_path) > os.path.getmtime(staged):
                        data = open(key_path, "rb").read()
                        fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                        try:
                            os.write(fd, data)
                        finally:
                            os.close(fd)
                    key_path = staged
            except Exception:
                pass
            ssh_cmd.extend(["-i", key_path, "-o", "IdentitiesOnly=yes"])
        ssh_cmd.extend(["--", config.JUMP_HOST, remote_cmd])

        proc = subprocess.run(
            ssh_cmd,
            input=json.dumps(envelope),
            env={**os.environ, "LC_ALL": "C", "LANG": "C"},
            capture_output=True,
            text=True,
            timeout=config.FLEET_SSH_TIMEOUT_SEC,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            logger.warning(f"Jump-box SSH failed for {clean_ip} ({action}): {err}")
            return {
                "ip": clean_ip,
                "ok": False,
                "auth": "jump_error",
                "output": err[-800:] or f"Jump-box SSH exited with code {proc.returncode}",
                "mode": "unknown",
                "installed": None,
                "services": {},
                "mgmt": {},
            }

        raw_out = (proc.stdout or "").strip()
        json_start = raw_out.find("{")
        if json_start == -1:
            return {
                "ip": clean_ip,
                "ok": False,
                "auth": "parse_error",
                "output": raw_out[-800:] or "Empty response from jump box",
                "mode": "unknown",
                "installed": None,
                "services": {},
                "mgmt": {},
            }

        res = json.loads(raw_out[json_start:])
        out_text = str(res.get("output") or "")
        ok = bool(res.get("ok"))
        auth_used = str(res.get("auth") or "unknown")

        if action == "screenshot":
            if not ok:
                return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": out_text[-800:] or "Screenshot failed", "png_bytes": b""}
            try:
                idx = out_text.find("{")
                shot = json.loads(out_text[idx:]) if idx != -1 else {}
                if shot.get("error"):
                    return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": str(shot["error"]), "png_bytes": b""}
                png_bytes = base64.b64decode(shot.get("png_b64") or "")
                if not png_bytes.startswith(b"\x89PNG"):
                    return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": "Invalid PNG captured", "png_bytes": b""}
                return {
                    "ip": clean_ip,
                    "ok": True,
                    "auth": auth_used,
                    "png_bytes": png_bytes,
                    "width": shot.get("width"),
                    "height": shot.get("height"),
                    "method": shot.get("method"),
                    "output": f"Captured {shot.get('width')}x{shot.get('height')} via {shot.get('method')}",
                }
            except Exception as exc:
                return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": f"Failed to decode screenshot: {exc}", "png_bytes": b""}

        if action == "scan_wifi":
            if not ok:
                return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": out_text[-800:], "networks": []}
            try:
                idx = out_text.find("{")
                data = json.loads(out_text[idx:]) if idx != -1 else {}
                return {"ip": clean_ip, "ok": True, "auth": auth_used, "networks": data.get("networks") or [], "output": "OK"}
            except Exception as exc:
                return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": f"Failed to parse Wi-Fi scan: {exc}", "networks": []}

        if action == "device_info":
            if not ok:
                return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": out_text[-800:], "info": {}, "mode": "unknown", "installed": None, "services": {}, "mgmt": {}}
            try:
                idx = out_text.find("{")
                info = json.loads(out_text[idx:]) if idx != -1 else {}
            except Exception as exc:
                return {"ip": clean_ip, "ok": False, "auth": auth_used, "output": f"Failed to parse device info: {exc}", "info": {}, "mode": "unknown", "installed": None, "services": {}, "mgmt": {}}
            status_raw = str(info.pop("status_raw", "") or "")
            parsed = parse_status_output(status_raw)
            return {
                "ip": clean_ip,
                "ok": True,
                "auth": auth_used,
                "output": status_raw,
                "info": info,
                "mode": parsed["mode"],
                "installed": parsed["installed"],
                "services": parsed["services"],
                "mgmt": parsed["mgmt"],
            }

        parsed = parse_status_output(out_text)
        not_installed = "AGENT_NOT_INSTALLED" in out_text
        if not_installed:
            out_text = "ondeck-agent is not installed on this player yet. Click Install Agent Side-by-Side first."
        return {
            "ip": clean_ip,
            "ok": ok,
            "auth": auth_used,
            "output": out_text,
            "mode": parsed["mode"],
            "installed": False if not_installed else (parsed["installed"] if ok else None),
            "services": parsed["services"],
            "mgmt": parsed["mgmt"],
            "not_installed": not_installed,
        }
    except subprocess.TimeoutExpired:
        return {
            "ip": clean_ip,
            "ok": False,
            "auth": "timeout",
            "output": f"Timed out after {config.FLEET_SSH_TIMEOUT_SEC}s contacting {clean_ip} via {config.JUMP_HOST}.",
            "mode": "unknown",
            "installed": None,
            "services": {},
            "mgmt": {},
        }
    finally:
        if lock is not None:
            lock.release()


def _known_hosts_has_host(kh_path: str, host: str) -> bool:
    if not kh_path or not os.path.isfile(kh_path):
        return False
    try:
        for ln in open(kh_path, "r", encoding="utf-8", errors="replace"):
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            hosts_field = s.split(" ", 1)[0]
            if host in hosts_field.split(","):
                return True
    except Exception:
        return False
    return False


def _stage_ssh_key() -> Optional[str]:
    if not (config.SSH_KEY_PATH and os.path.isfile(config.SSH_KEY_PATH)):
        return None
    key_path = config.SSH_KEY_PATH
    try:
        st = os.stat(key_path)
        if (st.st_mode & 0o077) != 0:
            staged = "/tmp/ondeck-ssh-key"
            if not os.path.exists(staged) or os.path.getmtime(key_path) > os.path.getmtime(staged):
                data = open(key_path, "rb").read()
                fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                try:
                    os.write(fd, data)
                finally:
                    os.close(fd)
            key_path = staged
    except Exception:
        pass
    return key_path


def record_pi_host_key(ip: str) -> Dict[str, Any]:
    """Scan a Pi's SSH host keys via the jump box and upsert them into ONDECK_SSH_KNOWN_HOSTS."""
    clean_ip = _validate_ip(ip)
    kh_path = (config.SSH_KNOWN_HOSTS or "").strip()
    if not kh_path:
        return {"ok": False, "ip": clean_ip, "error": "ONDECK_SSH_KNOWN_HOSTS is not configured."}
    if not config.JUMP_HOST:
        return {"ok": False, "ip": clean_ip, "error": "ONDECK_JUMP_HOST is not configured."}
    if not os.path.isfile(kh_path):
        return {"ok": False, "ip": clean_ip, "error": f"known_hosts file not found: {kh_path}"}

    ssh_cmd = [
        "ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=8",
        "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={kh_path}",
    ]
    key_path = _stage_ssh_key()
    if key_path:
        ssh_cmd.extend(["-i", key_path, "-o", "IdentitiesOnly=yes"])
    ssh_cmd.extend(["--", config.JUMP_HOST, f"ssh-keyscan -T 5 -t ed25519,rsa {clean_ip} 2>/dev/null"])
    proc = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=20)
    new_lines = [
        ln.strip() for ln in (proc.stdout or "").splitlines()
        if ln.strip() and not ln.strip().startswith("#") and ln.strip().split(" ", 1)[0].split(",")[0] == clean_ip
    ]
    if not new_lines:
        return {"ok": False, "ip": clean_ip, "error": (proc.stderr or "No SSH host keys returned").strip()[:300]}

    with _locks_guard:
        existing = open(kh_path, "r", encoding="utf-8", errors="replace").read().splitlines()
        kept = []
        for ln in existing:
            s = ln.strip()
            if s and not s.startswith("#") and clean_ip in s.split(" ", 1)[0].split(","):
                continue
            kept.append(ln)
        merged = "\n".join(kept + new_lines).rstrip("\n") + "\n"
        tmp = kh_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(merged)
        os.chmod(tmp, 0o644)
        os.replace(tmp, kh_path)

    return {"ok": True, "ip": clean_ip, "keys_recorded": len(new_lines)}


def get_player_status(ip: str) -> Dict[str, Any]:
    return run_remote_action(ip, "status")


def install_player_agent(
    ip: str,
    screen_id: str,
    activate: bool = False,
    server_url: Optional[str] = None,
    device_token: str = "",
    trust_if_missing: bool = False,
) -> Dict[str, Any]:
    clean_ip = _validate_ip(ip)
    if trust_if_missing and config.SSH_KNOWN_HOSTS and not _known_hosts_has_host(config.SSH_KNOWN_HOSTS, clean_ip):
        hk_res = record_pi_host_key(clean_ip)
        if not hk_res.get("ok"):
            logger.warning("Could not pre-record host key for %s: %s", clean_ip, hk_res.get("error"))
    return run_remote_action(
        clean_ip,
        "install",
        screen_id=screen_id,
        activate=activate,
        server_url=server_url or config.PUBLIC_URL,
        device_token=device_token,
    )


def switch_player_mode(ip: str, mode: str) -> Dict[str, Any]:
    return run_remote_action(ip, "switch", mode=mode)


def get_device_info(ip: str) -> Dict[str, Any]:
    return run_remote_action(ip, "device_info")


def run_device_action(
    ip: str,
    command: str,
    *,
    volume: Optional[int] = None,
    muted: Optional[bool] = None,
    sound_output: Optional[str] = None,
    rotation: Optional[str] = None,
    resolution: Optional[str] = None,
    ethernet_dhcp: Optional[bool] = None,
    wifi_enabled: Optional[bool] = None,
    wifi_ssid: Optional[str] = None,
    wifi_mode: Optional[str] = None,
    wifi_psk: Optional[str] = None,
    wifi_hidden: Optional[bool] = None,
    wifi_5ghz: Optional[bool] = None,
    ntp_servers: Optional[str] = None,
    watchdog_allow_reboot: Optional[bool] = None,
    watchdog_reboot_after_fails: Optional[int] = None,
) -> Dict[str, Any]:
    return run_remote_action(
        ip,
        "device_action",
        command=command,
        volume=volume,
        muted=muted,
        sound_output=sound_output,
        rotation=rotation,
        resolution=resolution,
        ethernet_dhcp=ethernet_dhcp,
        wifi_enabled=wifi_enabled,
        wifi_ssid=wifi_ssid,
        wifi_mode=wifi_mode,
        wifi_psk=wifi_psk,
        wifi_hidden=wifi_hidden,
        wifi_5ghz=wifi_5ghz,
        ntp_servers=ntp_servers,
        watchdog_allow_reboot=watchdog_allow_reboot,
        watchdog_reboot_after_fails=watchdog_reboot_after_fails,
    )


def scan_wifi(ip: str) -> Dict[str, Any]:
    return run_remote_action(ip, "scan_wifi")


def capture_screenshot(ip: str) -> Dict[str, Any]:
    return run_remote_action(ip, "screenshot")
