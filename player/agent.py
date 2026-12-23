#!/usr/bin/env python3
"""
Lightweight, stdlib-only signage player agent for Raspberry Pi (Python 3.7+ compatible).

Features:
- Syncs playback manifest from the self-hosted signage server
- Downloads & verifies SHA-256 media files into /var/lib/signage/cache (separate from Yodeck's /ds_storage)
- Serves cached media & rewritten local manifest on 127.0.0.1:8787 (offline-resilient)
- Sends periodic heartbeats to /api/player/{screen_id}/heartbeat
- Launches/supervises Xorg on vt3 + Chromium kiosk pointed at the local player UI
"""

import ast
import base64
import hashlib
import hmac
import http.server
import json
import logging
import os
import random
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AGENT_VERSION = "1.4.2"
DEFAULT_CONFIG_PATH = "/etc/ondeck-agent/config.json"

UPDATE_SIGNING_PUBKEY_PEM = """-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEFyCfF8vJVF1EU1Y8gARU1aYsAfTL
tEjkmeetdN5NoToRpnQbYiCxGpZWOGaTqbJId6YlnycbEL5JuSC9LlIsHQ==
-----END PUBLIC KEY-----
"""

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("ondeck-agent")


def load_config(path):
    default_root = "/ds_storage/ondeck" if os.path.isdir("/ds_storage") else "/var/lib/ondeck"
    cfg = {
        "server_url": "http://localhost:8080",
        "screen_id": socket.gethostname(),
        "cache_dir": os.path.join(default_root, "cache"),
        "chromium_profile_dir": os.path.join(default_root, "chromium"),
        "local_port": 8787,
        "cdp_port": 9222,
        "sync_interval_sec": 30,
        "heartbeat_interval_sec": 30,
        "auto_update": True,
        "allow_insecure_updates": False,
        "update_check_interval_sec": 300,
        "device_token": "",
        "agent_path": os.path.realpath(__file__),
        "switch_path": "/usr/local/bin/ondeck-switch",
        "launch_kiosk": True,
        "display_backend": "auto",
        "vt": "vt3",
        "display": ":0",
        "rotation": "",
        "mute_audio": True,
        "sound_output": "muted",
        "chromium_bin": "/usr/bin/chromium-browser",
    }
    if path and os.path.exists(path):
        with open(path, "r") as f:
            user_cfg = json.load(f)
        cfg.update(user_cfg)
    cfg["server_url"] = cfg["server_url"].rstrip("/")
    return cfg


def _mute_alsa_audio():
    """Mute the primary ALSA mixer control silently (best effort)."""
    try:
        sc = subprocess.check_output(["amixer", "scontrols"], stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", errors="ignore")
        ctls = re.findall(r"Simple mixer control '([^']+)'", sc)
        ctl = None
        for pref in ("HDMI", "PCM", "Master"):
            if pref in ctls:
                ctl = pref
                break
        if not ctl and ctls:
            ctl = ctls[0]
        if ctl:
            subprocess.call(["amixer", "sset", ctl, "0%", "mute"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            log.info("Audio muted by default on ALSA control '%s'", ctl)
    except Exception:
        pass


def _atomic_write_bytes(path, data, mode=None):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def _auth_headers(cfg, extra=None):
    hdrs = {"User-Agent": "ondeck-agent/" + AGENT_VERSION}
    tok = str(cfg.get("device_token") or "").strip()
    if tok:
        hdrs["X-OnDeck-Device-Token"] = tok
    if extra:
        hdrs.update(extra)
    return hdrs


def get_local_ip(server_url=None):
    targets = []
    if server_url:
        try:
            parsed = urllib.parse.urlparse(server_url)
            if parsed.hostname:
                port = parsed.port or (443 if parsed.scheme == "https" else 80)
                targets.append((parsed.hostname, port))
        except Exception:
            pass
    targets.append(("1.1.1.1", 80))
    for host, port in targets:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2.0)
                s.connect((host, port))
                ip = s.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except Exception:
            continue
    return None


def get_uptime_sec():
    try:
        with open("/proc/uptime", "r") as f:
            return int(float(f.read().split()[0]))
    except Exception:
        return None


def _read_watchdog_allow_reboot():
    conf = "/etc/ondeck/wifi-watchdog.conf"
    if not os.path.isfile(conf):
        return False
    try:
        with open(conf, "r") as f:
            for line in f:
                s = line.strip()
                if s.startswith("ALLOW_REBOOT="):
                    return s.split("=", 1)[1].strip() == "1"
    except Exception:
        pass
    return False


def collect_telemetry():
    """Collect lightweight hardware, Wi-Fi, storage, and HDMI telemetry (Python 3.7+)."""
    t = {}
    # CPU temperature
    try:
        tz_path = "/sys/class/thermal/thermal_zone0/temp"
        if os.path.isfile(tz_path):
            with open(tz_path, "r") as f:
                t["cpu_temp_c"] = round(float(f.read().strip()) / 1000.0, 1)
    except Exception:
        pass

    # Root disk usage
    try:
        st = os.statvfs("/")
        total_b = st.f_blocks * st.f_frsize
        free_b = st.f_bavail * st.f_frsize
        if total_b > 0:
            t["disk_total_mb"] = int(total_b / (1024 * 1024))
            t["disk_free_mb"] = int(free_b / (1024 * 1024))
            t["disk_used_pct"] = round(100.0 * (1.0 - float(free_b) / float(total_b)), 1)
    except Exception:
        pass

    # Memory usage
    try:
        mem_total = None
        mem_avail = None
        with open("/proc/meminfo", "r") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    mem_total = float(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    mem_avail = float(line.split()[1])
        if mem_total and mem_avail is not None and mem_total > 0:
            t["mem_used_pct"] = round(100.0 * (1.0 - mem_avail / mem_total), 1)
    except Exception:
        pass

    # Active network interface & Wi-Fi signal/band
    try:
        eth_carrier = "0"
        if os.path.isfile("/sys/class/net/eth0/carrier"):
            with open("/sys/class/net/eth0/carrier", "r") as f:
                eth_carrier = f.read().strip()
        if eth_carrier == "1":
            p_ip = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", "eth0"], capture_output=True, timeout=3)
            if p_ip.returncode == 0 and p_ip.stdout.strip():
                t["net_type"] = "ethernet"
    except Exception:
        pass

    if "net_type" not in t and os.path.isdir("/sys/class/net/wlan0"):
        t["net_type"] = "wifi"
    if t.get("net_type") == "wifi":
        try:
            p_iw = subprocess.run(["iw", "dev", "wlan0", "link"], capture_output=True, timeout=3)
            if p_iw.returncode == 0:
                txt = (p_iw.stdout or b"").decode("utf-8", errors="ignore")
                m_ssid = re.search(r"SSID:\s*(.+)", txt)
                if m_ssid:
                    t["wifi_ssid"] = m_ssid.group(1).strip()
                m_sig = re.search(r"signal:\s*(-?\d+)\s*dBm", txt)
                if m_sig:
                    t["wifi_rssi_dbm"] = int(m_sig.group(1))
                m_freq = re.search(r"freq:\s*(\d+)", txt)
                if m_freq:
                    freq = int(m_freq.group(1))
                    t["wifi_freq_mhz"] = freq
                    t["wifi_band"] = "5GHz" if freq >= 4900 else "2.4GHz"
        except Exception:
            pass

    # HDMI connection & power state
    try:
        drm_root = "/sys/class/drm"
        if os.path.isdir(drm_root):
            found = False
            for name in sorted(os.listdir(drm_root)):
                if "HDMI" not in name.upper():
                    continue
                st_p = os.path.join(drm_root, name, "status")
                if os.path.isfile(st_p):
                    with open(st_p, "r") as f:
                        val = f.read().strip().lower()
                    if val == "connected":
                        t["hdmi_connected"] = True
                        found = True
                        break
                    elif val == "disconnected":
                        found = False
            if "hdmi_connected" not in t:
                for name in sorted(os.listdir(drm_root)):
                    if "HDMI" in name.upper() and os.path.isfile(os.path.join(drm_root, name, "status")):
                        t["hdmi_connected"] = False
                        break
        if os.path.exists("/usr/bin/vcgencmd") or os.path.exists("/bin/vcgencmd"):
            p_pw = subprocess.run(["vcgencmd", "display_power"], capture_output=True, timeout=3)
            if p_pw.returncode == 0:
                out_pw = (p_pw.stdout or b"").decode("utf-8", errors="ignore").strip()
                if "=1" in out_pw:
                    t["display_power"] = "on"
                elif "=0" in out_pw:
                    t["display_power"] = "off"
    except Exception:
        pass

    t["watchdog_allow_reboot"] = _read_watchdog_allow_reboot()
    return t


def _parse_hhmm_minutes(val):
    try:
        parts = str(val or "").strip().split(":")
        h = int(parts[0])
        m = int(parts[1]) if len(parts) > 1 else 0
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except Exception:
        pass
    return None


def _eval_working_hours_local(wh):
    """Evaluate working_hours dict against local system time. Returns True/False or None if disabled."""
    if not isinstance(wh, dict) or not wh.get("enabled"):
        return None
    windows = wh.get("windows") or []
    if not isinstance(windows, list) or not windows:
        return True
    now_lt = time.localtime()
    today = now_lt.tm_wday  # 0=Mon..6=Sun
    yesterday = (today - 1) % 7
    cur_min = now_lt.tm_hour * 60 + now_lt.tm_min
    for w in windows:
        if not isinstance(w, dict):
            continue
        days_raw = w.get("days") if w.get("days") is not None else (w.get("days_of_week") or [])
        days = set()
        for d in days_raw:
            try:
                days.add(int(d))
            except Exception:
                pass
        if not days:
            continue
        st = _parse_hhmm_minutes(w.get("start") or w.get("on_time"))
        en = _parse_hhmm_minutes(w.get("end") or w.get("off_time"))
        if st is None or en is None:
            continue
        if st == en:
            if today in days:
                return True
        elif st < en:
            if today in days and st <= cur_min < en:
                return True
        else:
            if (today in days and cur_min >= st) or (yesterday in days and cur_min < en):
                return True
    return False


def _set_local_display_power(turn_on):
    """Set HDMI display power using Wayland wlr-randr -> X11/vcgencmd -> CEC."""
    flag = "on" if turn_on else "off"
    try:
        wl_dir = "/run/ondeck-wayland"
        wl_done = False
        if os.path.isdir(wl_dir):
            socks = [n for n in sorted(os.listdir(wl_dir)) if n.startswith("wayland-") and not n.endswith(".lock")]
            if socks:
                env = dict(os.environ)
                env["XDG_RUNTIME_DIR"] = wl_dir
                env["WAYLAND_DISPLAY"] = socks[0]
                p_out = subprocess.run(["wlr-randr"], env=env, capture_output=True, timeout=5)
                if p_out.returncode == 0:
                    for line in (p_out.stdout or b"").decode("utf-8", errors="ignore").splitlines():
                        if line and not line[0].isspace():
                            out_name = line.split()[0]
                            rc = subprocess.call(
                                ["wlr-randr", "--output", out_name, "--on" if turn_on else "--off"],
                                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                            )
                            if rc == 0:
                                wl_done = True
        if not wl_done:
            x_env = dict(os.environ)
            x_env["DISPLAY"] = ":0"
            if turn_on:
                subprocess.call(["vcgencmd", "display_power", "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                subprocess.call(["xset", "dpms", "force", "on"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                subprocess.call(["xset", "-dpms", "s", "off", "s", "noblank"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            else:
                subprocess.call(["xset", "+dpms"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                subprocess.call(["xset", "dpms", "force", "off"], env=x_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                subprocess.call(["vcgencmd", "display_power", "0"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        for cec_dev in ("/dev/cec0", "/dev/cec1"):
            if os.path.exists(cec_dev):
                arg = "--image-view-on" if turn_on else "--standby"
                subprocess.call(["cec-ctl", "-d", cec_dev, "--to", "0", arg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        log.info("[WORKING-HOURS] Set HDMI display power -> %s", flag.upper())
        return True
    except Exception as exc:
        log.warning("[WORKING-HOURS] Display power %s failed: %s", flag, exc)
        return False


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(256 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class SelfUpdater(object):
    """Downloads, verifies (HTTPS + SHA-256 + AST parse), and atomically applies agent updates."""

    FAILURE_COOLDOWN_SEC = 600
    MAX_BOOT_CRASHES = 3

    def __init__(self, cfg, agent_path=None, switch_path=None, jitter=True):
        self.cfg = cfg
        self.server_url = cfg["server_url"].rstrip("/")
        self.agent_path = agent_path or cfg.get("agent_path") or os.path.realpath(__file__)
        self.switch_path = switch_path or cfg.get("switch_path") or "/usr/local/bin/ondeck-switch"
        self.watchdog_path = cfg.get("watchdog_path") or "/usr/local/bin/ondeck-wifi-watchdog"
        self.cache_dir = cfg["cache_dir"]
        self.jitter = jitter
        self.state_file = os.path.join(self.cache_dir, "update_state.json")
        self.boot_file = os.path.join(self.cache_dir, "boot_health.json")
        self.failed_hashes = self._load_failed_hashes()
        try:
            self.local_agent_sha = sha256_file(self.agent_path)
        except Exception:
            self.local_agent_sha = ""

    def _updates_transport_allowed(self):
        parsed = urllib.parse.urlparse(self.server_url)
        if parsed.scheme.lower() == "https":
            return True
        if parsed.hostname in ("127.0.0.1", "localhost", "::1"):
            return True
        if bool(self.cfg.get("allow_insecure_updates", False)):
            return True
        return False

    def _verify_signature(self, file_path, sig_b64, label):
        if not sig_b64:
            if bool(self.cfg.get("allow_unsigned_updates", False)):
                return True
            raise ValueError("%s missing ECDSA signature" % label)
        pub_pem = (self.cfg.get("update_signing_pubkey_pem") or UPDATE_SIGNING_PUBKEY_PEM or "").strip()
        if not pub_pem:
            raise ValueError("No update signing public key configured")
        try:
            sig_bytes = base64.b64decode(str(sig_b64).strip())
        except Exception as exc:
            raise ValueError("%s invalid base64 signature: %s" % (label, exc))
        if not sig_bytes:
            raise ValueError("%s empty signature" % label)
        pub_path = None
        sig_path = None
        try:
            fd_p, pub_path = tempfile.mkstemp(prefix="ondeck-pub-")
            with os.fdopen(fd_p, "w") as fp:
                fp.write(pub_pem + "\n")
            fd_s, sig_path = tempfile.mkstemp(prefix="ondeck-sig-")
            with os.fdopen(fd_s, "wb") as fs:
                fs.write(sig_bytes)
            proc = subprocess.run(
                ["openssl", "dgst", "-sha256", "-verify", pub_path, "-signature", sig_path, file_path],
                capture_output=True,
                timeout=10,
            )
            out = (proc.stdout or b"").decode("utf-8", errors="ignore")
            if proc.returncode != 0 or "Verified OK" not in out:
                raise ValueError("%s ECDSA signature verification failed" % label)
            return True
        finally:
            for tp in (pub_path, sig_path):
                if tp:
                    try:
                        os.unlink(tp)
                    except Exception:
                        pass

    def record_boot_and_check_rollback(self):
        """Track consecutive fast restarts ONLY immediately after an update and roll back to .bak if needed."""
        bak = self.agent_path + ".bak"
        try:
            if not os.path.isfile(self.boot_file):
                return False
            with open(self.boot_file, "r") as f:
                data = json.load(f)
        except Exception:
            return False
        pending_sha = str(data.get("pending_sha") or "").strip()
        if not pending_sha or not self.local_agent_sha or pending_sha != self.local_agent_sha:
            return False
        count = int(data.get("crash_count", 0)) + 1
        if count >= self.MAX_BOOT_CRASHES and os.path.isfile(bak):
            try:
                log.error("[AUTO-UPDATE] %d consecutive fast crashes after update %s; rolling back to %s", count, pending_sha[:8], bak)
                if self.local_agent_sha:
                    self._mark_failed("ag:" + self.local_agent_sha)
                with open(bak, "rb") as f:
                    bak_bytes = f.read()
                _atomic_write_bytes(self.agent_path, bak_bytes, mode=0o755)
                self.reset_boot_counter()
                return True
            except Exception as exc:
                log.error("[AUTO-UPDATE] Rollback failed: %s", exc)
        try:
            _atomic_write_bytes(
                self.boot_file,
                json.dumps({"pending_sha": pending_sha, "crash_count": count, "ts": time.time()}).encode("utf-8"),
            )
        except Exception:
            pass
        return False

    def reset_boot_counter(self):
        try:
            if os.path.isfile(self.boot_file):
                _atomic_write_bytes(
                    self.boot_file,
                    json.dumps({"pending_sha": "", "crash_count": 0, "ts": time.time()}).encode("utf-8"),
                )
        except Exception:
            pass

    def local_build_label(self):
        if self.local_agent_sha:
            return "%s (%s)" % (AGENT_VERSION, self.local_agent_sha[:8])
        return AGENT_VERSION

    def _load_failed_hashes(self):
        if not os.path.isfile(self.state_file):
            return {}
        try:
            with open(self.state_file, "r") as f:
                data = json.load(f)
            return data.get("failed_hashes") if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_failed_hashes(self):
        try:
            _atomic_write_bytes(
                self.state_file,
                json.dumps({"failed_hashes": self.failed_hashes}).encode("utf-8"),
            )
        except Exception:
            pass

    def _is_cooled_down(self, sha):
        ts = self.failed_hashes.get(sha)
        if not ts:
            return False
        return (time.time() - float(ts)) < self.FAILURE_COOLDOWN_SEC

    def _mark_failed(self, sha):
        self.failed_hashes[sha] = time.time()
        self._save_failed_hashes()

    def _fetch_meta(self):
        url = self.server_url + "/api/player/agent/meta"
        req = urllib.request.Request(url, headers=_auth_headers(self.cfg))
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _download_file(self, filename, dest_tmp):
        url = self.server_url + "/api/player/agent/file/" + urllib.parse.quote(filename)
        req = urllib.request.Request(url, headers=_auth_headers(self.cfg))
        with urllib.request.urlopen(req, timeout=30) as resp, open(dest_tmp, "wb") as out:
            shutil.copyfileobj(resp, out, 64 * 1024)
            out.flush()
            os.fsync(out.fileno())

    def _update_switch(self, target_sha, target_sig=""):
        if not target_sha or not os.path.isfile(self.switch_path):
            return False
        if not os.access(os.path.dirname(self.switch_path) or ".", os.W_OK):
            return False
        try:
            cur_sha = sha256_file(self.switch_path)
        except Exception:
            cur_sha = ""
        if cur_sha == target_sha:
            return False
        if self._is_cooled_down("sw:" + target_sha):
            return False
        tmp = self.switch_path + ".new"
        try:
            self._download_file("ondeck-switch", tmp)
            if sha256_file(tmp) != target_sha:
                raise ValueError("ondeck-switch SHA-256 mismatch")
            self._verify_signature(tmp, target_sig, "ondeck-switch")
            rc = subprocess.call(["bash", "-n", tmp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            if rc != 0:
                raise ValueError("ondeck-switch failed bash -n syntax check")
            os.chmod(tmp, 0o755)
            os.replace(tmp, self.switch_path)
            log.info("[AUTO-UPDATE] Updated %s to %s", self.switch_path, target_sha[:8])
            return True
        except Exception as exc:
            log.warning("[AUTO-UPDATE] Failed to update ondeck-switch: %s", exc)
            self._mark_failed("sw:" + target_sha)
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except Exception:
                pass
            return False

    def _update_agent(self, target_sha, target_ver="", target_sig=""):
        if not target_sha or not os.path.isfile(self.agent_path):
            return False
        if not os.access(os.path.dirname(self.agent_path) or ".", os.W_OK):
            return False
        try:
            cur_sha = sha256_file(self.agent_path)
        except Exception:
            cur_sha = ""
        if cur_sha == target_sha:
            self.local_agent_sha = cur_sha
            return False
        if self._is_cooled_down("ag:" + target_sha):
            return False
        if self.jitter:
            time.sleep(random.uniform(1.0, 12.0))
        tmp = self.agent_path + ".new"
        try:
            self._download_file("agent.py", tmp)
            actual_sha = sha256_file(tmp)
            if actual_sha != target_sha:
                raise ValueError("agent.py SHA-256 mismatch (got %s, expected %s)" % (actual_sha[:8], target_sha[:8]))
            self._verify_signature(tmp, target_sig, "agent.py")
            # Validate syntax & top-level main() definition via AST without executing untrusted code as root
            with open(tmp, "rb") as f:
                src = f.read()
            tree = ast.parse(src, filename="agent.py")
            has_main = any(isinstance(n, ast.FunctionDef) and n.name == "main" for n in tree.body)
            if not has_main:
                raise ValueError("agent.py AST missing top-level def main()")
            p_comp = subprocess.run([sys.executable, "-m", "py_compile", tmp], capture_output=True, timeout=15)
            if p_comp.returncode != 0:
                raise ValueError("agent.py failed py_compile")
            with open(self.agent_path, "rb") as f:
                _atomic_write_bytes(self.agent_path + ".bak", f.read(), mode=0o755)
            _atomic_write_bytes(self.agent_path, src, mode=0o755)
            try:
                _atomic_write_bytes(
                    self.boot_file,
                    json.dumps({"pending_sha": actual_sha, "crash_count": 0, "ts": time.time()}).encode("utf-8"),
                )
            except Exception:
                pass
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except Exception:
                pass
            pycache = os.path.join(os.path.dirname(self.agent_path), "__pycache__")
            if os.path.isdir(pycache):
                shutil.rmtree(pycache, ignore_errors=True)
            log.info(
                "[AUTO-UPDATE] Updated agent.py to %s (%s); restarting cleanly via systemd...",
                target_ver or "latest",
                target_sha[:8],
            )
            return True
        except Exception as exc:
            log.warning("[AUTO-UPDATE] Rejected agent.py update %s: %s", target_sha[:8], exc)
            self._mark_failed("ag:" + target_sha)
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except Exception:
                pass
            return False

    def _update_watchdog(self, target_sha, target_sig=""):
        if not target_sha or not os.path.isfile(self.watchdog_path):
            return False
        if not os.access(os.path.dirname(self.watchdog_path) or ".", os.W_OK):
            return False
        try:
            cur_sha = sha256_file(self.watchdog_path)
        except Exception:
            cur_sha = ""
        if cur_sha == target_sha:
            return False
        if self._is_cooled_down("wd:" + target_sha):
            return False
        tmp = self.watchdog_path + ".new"
        try:
            self._download_file("ondeck-wifi-watchdog", tmp)
            if sha256_file(tmp) != target_sha:
                raise ValueError("ondeck-wifi-watchdog SHA-256 mismatch")
            self._verify_signature(tmp, target_sig, "ondeck-wifi-watchdog")
            rc = subprocess.call(["bash", "-n", tmp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            if rc != 0:
                raise ValueError("ondeck-wifi-watchdog failed bash -n syntax check")
            os.chmod(tmp, 0o755)
            os.replace(tmp, self.watchdog_path)
            log.info("[AUTO-UPDATE] Updated %s to %s", self.watchdog_path, target_sha[:8])
            return True
        except Exception as exc:
            log.warning("[AUTO-UPDATE] Failed to update ondeck-wifi-watchdog: %s", exc)
            self._mark_failed("wd:" + target_sha)
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except Exception:
                pass
            return False

    def needs_check(self, hint_meta):
        if not isinstance(hint_meta, dict) or not self.cfg.get("auto_update", True):
            return False
        if not self._updates_transport_allowed():
            return False
        ag_sha = (hint_meta.get("agent_sha256") or "").strip()
        sw_sha = (hint_meta.get("switch_sha256") or "").strip()
        wd_sha = (hint_meta.get("watchdog_sha256") or "").strip()
        if ag_sha and ag_sha != self.local_agent_sha and not self._is_cooled_down("ag:" + ag_sha):
            return True
        if sw_sha and os.path.isfile(self.switch_path) and not self._is_cooled_down("sw:" + sw_sha):
            try:
                if sha256_file(self.switch_path) != sw_sha:
                    return True
            except Exception:
                pass
        if wd_sha and os.path.isfile(self.watchdog_path) and not self._is_cooled_down("wd:" + wd_sha):
            try:
                if sha256_file(self.watchdog_path) != wd_sha:
                    return True
            except Exception:
                pass
        return False

    def check_and_apply(self, hint_meta=None):
        if not self.cfg.get("auto_update", True):
            return False
        if not self._updates_transport_allowed():
            log.warning("[AUTO-UPDATE] Skipping update over non-HTTPS server_url (%s); set allow_insecure_updates=true to override.", self.server_url)
            return False
        meta = hint_meta if (isinstance(hint_meta, dict) and hint_meta.get("agent_sha256") and "agent_sig_b64" in hint_meta) else None
        if meta is None:
            try:
                meta = self._fetch_meta()
            except Exception as exc:
                log.warning("[AUTO-UPDATE] Could not fetch agent meta: %s", exc)
                return False
        self._update_switch(
            (meta.get("switch_sha256") or "").strip(),
            (meta.get("switch_sig_b64") or "").strip(),
        )
        self._update_watchdog(
            (meta.get("watchdog_sha256") or "").strip(),
            (meta.get("watchdog_sig_b64") or "").strip(),
        )
        return self._update_agent(
            (meta.get("agent_sha256") or "").strip(),
            (meta.get("agent_version") or meta.get("version") or "").strip(),
            (meta.get("agent_sig_b64") or "").strip(),
        )


class HardwareVideoPlayer(object):
    """Broadcom hardware video decoder via omxplayer on legacy Raspbian 10 Pis."""

    ROTATION_DEG = {
        "normal": 0,
        "right": 90,
        "inverted": 180,
        "left": 270,
    }

    def __init__(self, state):
        self.state = state
        self.cfg = state.cfg
        self.omx_bin = "/usr/bin/omxplayer" if os.path.isfile("/usr/bin/omxplayer") and os.access("/usr/bin/omxplayer", os.X_OK) else None
        self.backend = "omxplayer" if self.omx_bin else None
        self.width, self.height = self._detect_dimensions()
        self.orientation = self._detect_orientation()
        self._lock = threading.Lock()
        self._proc = None
        self._play_gen = 0

    def _detect_dimensions(self):
        # omxplayer --win uses the physical unrotated DispmanX framebuffer dimensions
        # (e.g. 1920x1080 even when X11 is rotated left/right to 1080x1920).
        try:
            out = subprocess.check_output(["tvservice", "-s"], stderr=subprocess.DEVNULL, timeout=5).decode("utf-8", errors="ignore")
            m = re.search(r"(\d{3,4})x(\d{3,4})", out)
            if m:
                return int(m.group(1)), int(m.group(2))
        except Exception:
            pass
        try:
            env = dict(os.environ)
            env.setdefault("DISPLAY", str(self.cfg.get("display") or ":0"))
            out = subprocess.check_output(["xrandr", "--current"], env=env, stderr=subprocess.DEVNULL, timeout=4).decode("utf-8", errors="ignore")
            m_mode = re.search(r"^\s+(\d{3,4})x(\d{3,4})\s+.*\*", out, re.MULTILINE)
            if m_mode:
                return int(m_mode.group(1)), int(m_mode.group(2))
        except Exception:
            pass
        cfg_res = str(self.cfg.get("resolution") or "").strip().lower()
        m_cfg = re.match(r"^(\d{3,4})x(\d{3,4})$", cfg_res)
        if m_cfg:
            w, h = int(m_cfg.group(1)), int(m_cfg.group(2))
            if w < h:
                w, h = h, w
            return w, h
        return 1920, 1080

    def _detect_orientation(self):
        rot = str(self.cfg.get("rotation") or "").strip().lower()
        if rot in self.ROTATION_DEG:
            return self.ROTATION_DEG[rot]
        try:
            if os.path.isfile("/root/.fix_mode.sh"):
                with open("/root/.fix_mode.sh", "r") as f:
                    txt = f.read()
                m = re.search(r"--rotate\s+(normal|left|right|inverted)", txt)
                if m:
                    return self.ROTATION_DEG.get(m.group(1), 0)
        except Exception:
            pass
        return 0

    def capabilities(self):
        return {
            "hw_video": self.backend,
            "width": self.width,
            "height": self.height,
            "orientation": self.orientation,
        }

    def build_command(self, file_path, fit="fit", mute=False, loop=False, duration=-1):
        fit_low = str(fit or "fit").lower()
        if fit_low in ("crop", "cover"):
            aspect = "fill"
        elif fit_low in ("stretch", "fill"):
            aspect = "stretch"
        else:
            aspect = "letterbox"
        cmd = [
            self.omx_bin or "/usr/bin/omxplayer",
            "-o", "hdmi",
            "--layer", "4",
            "--no-osd",
            "--blank",
            "--aspect-mode", aspect,
            "--win", "0 0 %d %d" % (self.width, self.height),
            "--orientation", str(self.orientation),
            "--vol", "-6000" if mute else "0",
        ]
        if loop and not (duration and duration > 0):
            cmd.append("--loop")
        cmd.append(file_path)
        return cmd

    def _kill_proc_group(self, proc):
        if proc is None:
            return
        try:
            pgid = os.getpgid(proc.pid)
        except Exception:
            pgid = None
        try:
            if pgid is not None:
                os.killpg(pgid, signal.SIGTERM)
            else:
                proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.5)
        except Exception:
            try:
                if pgid is not None:
                    os.killpg(pgid, signal.SIGKILL)
                else:
                    proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass

    def stop(self):
        with self._lock:
            self._play_gen += 1
            proc = self._proc
            self._proc = None
        self._kill_proc_group(proc)
        return {"status": "stopped"}

    def play(self, local_path, duration=-1, fit="fit", mute=False, loop=False):
        if not self.backend:
            return {"status": "error", "error": "hardware decoder unavailable", "rc": -1}
        try:
            fp = self.state.asset_path(local_path)
        except Exception as exc:
            return {"status": "error", "error": str(exc), "rc": -1}
        if not os.path.isfile(fp):
            return {"status": "error", "error": "cached file missing: %s" % local_path, "rc": -1}

        try:
            dur = float(duration) if duration is not None else -1.0
        except Exception:
            dur = -1.0

        with self._lock:
            self._play_gen += 1
            my_gen = self._play_gen
            prev_proc = self._proc
            self._proc = None
        self._kill_proc_group(prev_proc)

        effective_mute = bool(self.cfg.get("mute_audio", True)) or bool(mute)
        self.width, self.height = self._detect_dimensions()
        cmd = self.build_command(fp, fit=fit, mute=effective_mute, loop=bool(loop), duration=dur)
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:
            log.error("omxplayer launch failed for %s: %s", local_path, exc)
            return {"status": "error", "error": str(exc), "rc": -1}

        with self._lock:
            if my_gen != self._play_gen:
                aborted = True
            else:
                self._proc = proc
                aborted = False
        if aborted:
            self._kill_proc_group(proc)
            return {"status": "stopped", "rc": 0}

        deadline = (time.monotonic() + dur) if dur > 0 else None
        status = "ended"
        rc = 0
        while True:
            ret = proc.poll()
            if ret is not None:
                rc = ret
                with self._lock:
                    if my_gen != self._play_gen:
                        status = "stopped"
                    elif self._proc is proc:
                        self._proc = None
                break
            with self._lock:
                if my_gen != self._play_gen:
                    status = "stopped"
                    break
            if deadline is not None and time.monotonic() >= deadline:
                status = "timeout"
                break
            time.sleep(0.1)

        if status in ("stopped", "timeout"):
            with self._lock:
                if self._proc is proc:
                    self._proc = None
            self._kill_proc_group(proc)

        return {"status": status, "rc": rc}


def _is_http_url(url):
    return isinstance(url, str) and (url.startswith("http://") or url.startswith("https://"))


def extract_standalone_url(manifest):
    """Return an http(s) URL when the manifest should open top-level in Chromium."""
    if not isinstance(manifest, dict):
        return None
    mode = manifest.get("mode")
    regions = manifest.get("regions") or []
    if mode == "alert":
        alert = manifest.get("alert") or {}
        if _is_http_url(alert.get("url")):
            return alert["url"]
        if len(regions) == 1 and regions[0].get("kind") == "url" and _is_http_url(regions[0].get("url")):
            return regions[0]["url"]
        return None
    if mode == "show" and len(regions) == 1:
        r0 = regions[0] or {}
        kind = r0.get("kind")
        if kind == "url" and _is_http_url(r0.get("url")):
            return r0["url"]
        if kind == "playlist":
            items = r0.get("items") or []
            if len(items) == 1 and (items[0] or {}).get("type") == "url" and _is_http_url(items[0].get("url")):
                return items[0]["url"]
    return None


def _ws_encode_client_frame(payload_bytes, opcode=0x1):
    """Encode a single RFC 6455 masked client WebSocket frame (Python 3.7+ stdlib)."""
    if isinstance(payload_bytes, str):
        payload_bytes = payload_bytes.encode("utf-8")
    length = len(payload_bytes)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    mask = os.urandom(4)
    header.extend(mask)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload_bytes))
    return bytes(header) + masked


_MAX_WS_MSG_BYTES = 16 * 1024 * 1024


class _BufferedSockReader(object):
    def __init__(self, sock, initial=b""):
        self.sock = sock
        self.buf = bytearray(initial)

    def read_exact(self, n, deadline=None):
        while len(self.buf) < n:
            if deadline is not None:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise socket.timeout("WebSocket read timed out")
                self.sock.settimeout(max(0.1, rem))
            chunk = self.sock.recv(max(4096, min(65536, n - len(self.buf))))
            if not chunk:
                raise ConnectionError("WebSocket closed unexpectedly")
            self.buf.extend(chunk)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out


def _ws_read_frame(reader, deadline=None):
    """Read one RFC 6455 frame from _BufferedSockReader; return (fin, opcode, payload_bytes)."""
    b0, b1 = reader.read_exact(2, deadline=deadline)
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack("!H", reader.read_exact(2, deadline=deadline))[0]
    elif length == 127:
        length = struct.unpack("!Q", reader.read_exact(8, deadline=deadline))[0]
    if length > _MAX_WS_MSG_BYTES:
        raise ValueError("WebSocket frame exceeds 16 MB limit")
    mask = reader.read_exact(4, deadline=deadline) if masked else None
    payload = reader.read_exact(length, deadline=deadline) if length > 0 else b""
    if mask is not None:
        payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return fin, opcode, payload


VALID_TRANSITIONS = ("none", "fade", "dip_to_black", "slide_left", "slide_right", "slide_up", "zoom")


def _norm_transition(obj, default_type="none", default_ms=0):
    if not isinstance(obj, dict):
        t = str(default_type or "none").strip().lower()
        ms = int(default_ms or 0)
    else:
        t = str(obj.get("type") or default_type or "none").strip().lower()
        try:
            ms = int(obj.get("duration_ms") if obj.get("duration_ms") is not None else (default_ms or 0))
        except Exception:
            ms = int(default_ms or 0)
    if t not in VALID_TRANSITIONS:
        t = "fade"
    if t == "none" or ms <= 0:
        return {"type": "none", "duration_ms": 0}
    return {"type": t, "duration_ms": max(120, min(5000, ms))}


def _append_enter_transition(url, trans):
    nt = _norm_transition(trans)
    if nt["type"] == "none" or nt["duration_ms"] <= 0:
        return url
    half_ms = max(120, nt["duration_ms"] // 2)
    sep = "&" if "?" in url else "?"
    return "%s%senter_transition=%s&enter_ms=%d" % (
        url, sep, urllib.parse.quote(nt["type"]), half_ms
    )


def _manifest_key(manifest):
    if not isinstance(manifest, dict):
        return ""
    try:
        al = manifest.get("alert") or {}
        sh = manifest.get("show") or {}
        regs = []
        for r in manifest.get("regions") or []:
            regs.append({
                "k": r.get("kind"),
                "u": r.get("url"),
                "p": r.get("playlist_id"),
                "i": [(it.get("media_id"), it.get("duration"), it.get("url")) for it in (r.get("items") or [])],
            })
        return json.dumps({
            "m": manifest.get("mode"),
            "a": (al.get("id"), al.get("url")),
            "s": sh.get("id"),
            "r": regs,
        }, sort_keys=True)
    except Exception:
        return ""


def _build_exit_js(trans):
    nt = _norm_transition(trans)
    if nt["type"] == "none" or nt["duration_ms"] <= 0:
        return None
    half_ms = max(120, nt["duration_ms"] // 2)
    t = nt["type"]
    transform = ""
    if t == "slide_left":
        transform = "translateX(-100%)"
    elif t == "slide_right":
        transform = "translateX(100%)"
    elif t == "slide_up":
        transform = "translateY(-100%)"
    elif t == "zoom":
        transform = "scale(1.08)"
    body_style = ""
    if transform:
        body_style = (
            "try{if(document.body){document.body.style.transition='transform %dms ease';"
            "document.body.style.transform='%s';}}catch(e){}"
        ) % (half_ms, transform)
    return (
        "(function(){try{"
        "var id='__ondeck_exit_curtain';"
        "var c=document.getElementById(id);"
        "var host=document.documentElement||document.body;"
        "if(!c){c=document.createElement('div');c.id=id;"
        "c.style.cssText='position:fixed;top:0;left:0;right:0;bottom:0;width:100vw;height:100vh;background:#000;opacity:0;z-index:2147483647;pointer-events:none;transition:opacity %dms ease;will-change:opacity;';"
        "if(host)host.appendChild(c);}"
        "else if(document.documentElement&&c.parentNode!==document.documentElement){document.documentElement.appendChild(c);}"
        "requestAnimationFrame(function(){requestAnimationFrame(function(){"
        "%s"
        "c.style.opacity='1';"
        "});});"
        "}catch(e){}})();"
    ) % (half_ms, body_style)


def _build_enter_reveal_js(trans, expires_ms):
    nt = _norm_transition(trans)
    if nt["type"] == "none" or nt["duration_ms"] <= 0:
        return None
    half_ms = max(120, nt["duration_ms"] // 2)
    t = nt["type"]
    token = os.urandom(6).hex()
    if t == "slide_left":
        reveal_anim_js = (
            "c.style.transition='transform %dms ease, opacity %dms ease';"
            "c.style.transform='translateX(-100%%)';"
            "c.style.opacity='0';"
        ) % (half_ms, half_ms)
    elif t == "slide_right":
        reveal_anim_js = (
            "c.style.transition='transform %dms ease, opacity %dms ease';"
            "c.style.transform='translateX(100%%)';"
            "c.style.opacity='0';"
        ) % (half_ms, half_ms)
    elif t == "slide_up":
        reveal_anim_js = (
            "c.style.transition='transform %dms ease, opacity %dms ease';"
            "c.style.transform='translateY(-100%%)';"
            "c.style.opacity='0';"
        ) % (half_ms, half_ms)
    else:
        reveal_anim_js = (
            "c.style.transition='opacity %dms ease';"
            "c.style.opacity='0';"
        ) % half_ms

    return (
        "(function(){try{"
        "if(Date.now()>%d||window.__ondeckTransToken==='%s')return;"
        "window.__ondeckTransToken='%s';"
        "var done=false,startAt=Date.now(),lastMut=startAt,loaded=(document.readyState==='complete'),loadAt=loaded?startAt:0,readySince=0;"
        "var obs=null,poll=null,ceilTimer=null;"
        "var st=document.createElement('style');"
        "st.id='__ondeck_enter_style';"
        "st.textContent='html{background:#000!important;}';"
        "var c=document.createElement('div');"
        "c.id='__ondeck_enter_curtain';"
        "c.style.cssText='position:fixed;top:0;left:0;right:0;bottom:0;width:100vw;height:100vh;background:#000;opacity:1;z-index:2147483647;pointer-events:none;will-change:opacity,transform;';"
        "function attach(){try{"
        "var root=document.documentElement;if(!root)return;"
        "if(!st.parentNode)root.appendChild(st);"
        "if(!c.parentNode)root.appendChild(c);"
        "}catch(e){}}"
        "function hasLaunchBtn(){try{"
        "var btns=document.querySelectorAll('button');"
        "for(var i=0;i<btns.length;i++){var b=btns[i];"
        "if(b&&b.offsetWidth>0&&b.offsetHeight>0&&String(b.textContent||'').trim().toUpperCase()==='LAUNCH')return true;}"
        "}catch(e){}return false;}"
        "function allImgsLoaded(){try{"
        "var imgs=document.images||[];"
        "for(var i=0;i<imgs.length;i++){if(!imgs[i].complete)return false;}"
        "}catch(e){}return true;}"
        "function hasContent(){try{"
        "if(document.body&&(document.body.innerText||'').trim().length>=5)return true;"
        "var imgs=document.images||[];"
        "for(var i=0;i<imgs.length;i++){if(imgs[i].naturalWidth>0&&imgs[i].offsetWidth>0)return true;}"
        "var els=document.querySelectorAll('canvas,svg,video');"
        "for(var j=0;j<els.length;j++){var rc=els[j].getBoundingClientRect();if(rc&&rc.width>20&&rc.height>20)return true;}"
        "}catch(e){}return false;}"
        "function reveal(){if(done)return;done=true;"
        "try{if(obs)obs.disconnect();}catch(e){}"
        "try{if(poll)clearInterval(poll);}catch(e){}"
        "try{if(ceilTimer)clearTimeout(ceilTimer);}catch(e){}"
        "attach();"
        "requestAnimationFrame(function(){requestAnimationFrame(function(){try{"
        "%s"
        "}catch(e){}"
        "setTimeout(function(){try{if(c.parentNode)c.parentNode.removeChild(c);}catch(e){}"
        "try{if(st.parentNode)st.parentNode.removeChild(st);}catch(e){}},%d);"
        "});});}"
        "attach();"
        "try{obs=new MutationObserver(function(muts){"
        "if(done)return;attach();"
        "for(var i=0;i<muts.length;i++){var t=muts[i].target;"
        "if(t===c||t===st)continue;lastMut=Date.now();break;}"
        "});"
        "obs.observe(document,{childList:true,subtree:true});}catch(e){}"
        "if(!loaded){window.addEventListener('load',function(){loaded=true;loadAt=Date.now();attach();},{once:true});}"
        "poll=setInterval(function(){"
        "if(done)return;attach();"
        "var now=Date.now();"
        "if(loaded&&loadAt&&now-loadAt>=3500){reveal();return;}"
        "if(now-startAt>=5000){reveal();return;}"
        "if(loaded&&!hasLaunchBtn()&&allImgsLoaded()&&hasContent()){"
        "if(!readySince)readySince=now;"
        "if((now-lastMut>=450)||(now-readySince>=1100)){reveal();}"
        "}else{readySince=0;}"
        "},100);"
        "ceilTimer=setTimeout(reveal,5100);"
        "}catch(e){}})();"
    ) % (int(expires_ms), token, token, reveal_anim_js, half_ms + 220)


def _cdp_get_page_ws_url(cdp_port, timeout=4.0):
    port = int(cdp_port)
    list_url = "http://127.0.0.1:%d/json/list" % port
    try:
        with urllib.request.urlopen(list_url, timeout=timeout) as resp:
            targets = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return None, "json/list failed: %s" % exc
    for t in targets or []:
        if not isinstance(t, dict) or t.get("type") != "page":
            continue
        t_url = str(t.get("url") or "")
        if t_url.startswith("devtools://"):
            continue
        cand = t.get("webSocketDebuggerUrl")
        if cand:
            return str(cand), ""
    return None, "no CDP page target found"


def _cdp_send_commands(cdp_port, commands, timeout=4.0):
    """Send sequential CDP commands on a single loopback WebSocket."""
    ws_url, err = _cdp_get_page_ws_url(cdp_port, timeout=timeout)
    if not ws_url:
        return False, err

    parsed = urllib.parse.urlparse(ws_url)
    ws_port = parsed.port or int(cdp_port)
    ws_path = parsed.path or "/"
    if parsed.query:
        ws_path = ws_path + "?" + parsed.query

    sock = None
    try:
        sock = socket.create_connection(("127.0.0.1", ws_port), timeout=timeout)
        sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            "GET %s HTTP/1.1\r\n"
            "Host: 127.0.0.1:%d\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        ) % (ws_path, ws_port, key)
        sock.sendall(req.encode("ascii"))

        hdr_buf = b""
        while b"\r\n\r\n" not in hdr_buf:
            chunk = sock.recv(4096)
            if not chunk:
                return False, "CDP handshake closed"
            hdr_buf += chunk
            if len(hdr_buf) > 16384:
                return False, "CDP handshake header too large"
        hdr_raw, rest = hdr_buf.split(b"\r\n\r\n", 1)
        status_line = hdr_raw.split(b"\r\n", 1)[0].decode("ascii", errors="ignore")
        if " 101 " not in status_line:
            return False, "CDP upgrade rejected: %s" % status_line

        reader = _BufferedSockReader(sock, rest)
        results = []
        for idx, (method, params) in enumerate(commands, 1):
            cmd = json.dumps({"id": idx, "method": method, "params": params or {}})
            sock.sendall(_ws_encode_client_frame(cmd, opcode=0x1))
            deadline = time.monotonic() + timeout
            matched = None
            frag_opcode = None
            frag_buf = bytearray()
            while time.monotonic() < deadline:
                fin, opcode, payload = _ws_read_frame(reader, deadline=deadline)
                if opcode == 0x8:
                    return False, "CDP socket closed by peer"
                if opcode == 0x9:
                    sock.sendall(_ws_encode_client_frame(payload, opcode=0xA))
                    continue
                if opcode == 0xA:
                    continue
                if opcode == 0x0:
                    if frag_opcode is None:
                        continue
                    frag_buf.extend(payload)
                    if len(frag_buf) > _MAX_WS_MSG_BYTES:
                        return False, "CDP message too large"
                    if not fin:
                        continue
                    opcode = frag_opcode
                    payload = bytes(frag_buf)
                    frag_opcode = None
                    frag_buf.clear()
                elif not fin:
                    frag_opcode = opcode
                    frag_buf = bytearray(payload)
                    if len(frag_buf) > _MAX_WS_MSG_BYTES:
                        return False, "CDP message too large"
                    continue
                if opcode != 0x1:
                    continue
                try:
                    msg = json.loads(payload.decode("utf-8", errors="ignore"))
                except Exception:
                    continue
                if msg.get("id") == idx:
                    matched = msg
                    break
            if matched is None:
                return False, "CDP command timed out: %s" % method
            results.append(matched)
        return True, results
    except Exception as exc:
        return False, "CDP request failed: %s" % exc
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def cdp_run_exit_transition(cdp_port, trans, timeout=3.0):
    """Best-effort exit transition overlay on the active top-level Chromium page."""
    nt = _norm_transition(trans)
    js = _build_exit_js(nt)
    if not js:
        return False
    ok, _ = _cdp_send_commands(
        cdp_port,
        [("Runtime.evaluate", {"expression": js, "returnByValue": False})],
        timeout=timeout,
    )
    if ok:
        half_ms = max(120, nt["duration_ms"] // 2)
        time.sleep((half_ms + 80) / 1000.0)
    return ok


def cdp_navigate_with_transition(cdp_port, target_url, timeout=4.0, enter_transition=None, prev_script_id=None):
    """Navigate Chromium via loopback CDP, preventing white flashes and optionally installing a one-shot reveal curtain."""
    nt = _norm_transition(enter_transition)
    commands = []
    idx_add = None
    # Force black default compositor background so cross-origin swaps never flash white
    commands.append(("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 1}}))
    if prev_script_id:
        commands.append(("Page.removeScriptToEvaluateOnNewDocument", {"identifier": str(prev_script_id)}))
    new_script_id = None
    is_local_player = isinstance(target_url, str) and target_url.startswith("http://127.0.0.1:")
    reveal_js = None if is_local_player else _build_enter_reveal_js(nt, int((time.time() + 10.0) * 1000))
    if reveal_js:
        commands.append(("Page.enable", {}))
        idx_add = len(commands)
        commands.append(("Page.addScriptToEvaluateOnNewDocument", {"source": reveal_js}))
    idx_nav = len(commands)
    commands.append(("Page.navigate", {"url": target_url}))

    ok, res = _cdp_send_commands(cdp_port, commands, timeout=timeout)
    if not ok:
        return False, str(res), None
    nav_msg = res[idx_nav] if idx_nav < len(res) else {}
    if nav_msg.get("error"):
        return False, "CDP error: %s" % nav_msg["error"], None
    nav_err_text = (nav_msg.get("result") or {}).get("errorText")
    if nav_err_text:
        return False, "CDP navigate errorText: %s" % nav_err_text, None
    if idx_add is not None and idx_add < len(res):
        add_res = res[idx_add].get("result") or {}
        if add_res.get("identifier"):
            new_script_id = str(add_res["identifier"])
    return True, "ok", new_script_id


def cdp_navigate(cdp_port, target_url, timeout=4.0):
    """Navigate the primary Chromium page tab via loopback DevTools Protocol."""
    ok, detail, _ = cdp_navigate_with_transition(cdp_port, target_url, timeout=timeout)
    return ok, detail


class AgentState(object):
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self._sync_lock = threading.Lock()
        self._bg_sync_lock = threading.Lock()
        self._bg_sync_running = False
        self._bg_sync_pending = False
        self.local_token = os.urandom(16).hex()
        self.manifest = None
        self._manifest_gen = 0
        self.resume_state = None
        self.current_playing = "initializing"
        self.hw = None
        self.kiosk = None
        self.cache_dir = cfg["cache_dir"]
        os.makedirs(self.cache_dir, exist_ok=True)
        self.ui_cache_dir = os.path.join(self.cache_dir, "_ui")
        os.makedirs(self.ui_cache_dir, exist_ok=True)
        self._hash_memo = {}
        self.manifest_file = os.path.join(self.cache_dir, "manifest.json")
        if os.path.exists(self.manifest_file):
            try:
                with open(self.manifest_file, "r") as f:
                    self.manifest = json.load(f)
            except Exception:
                self.manifest = None

    def _sha256_cached(self, path):
        st = os.stat(path)
        sig = (st.st_size, st.st_mtime_ns)
        hit = self._hash_memo.get(path)
        if hit and hit[0] == sig:
            return hit[1]
        digest = sha256_file(path)
        self._hash_memo[path] = (sig, digest)
        return digest

    def asset_path(self, local_rel):
        if not isinstance(local_rel, str) or "\x00" in local_rel:
            raise ValueError("Invalid asset path")
        norm = os.path.normpath(local_rel.replace("\\", "/")).lstrip("/")
        if not norm or norm == "." or norm.startswith("..") or "/../" in ("/" + norm):
            raise ValueError("Invalid asset path: %s" % local_rel)
        root_real = os.path.realpath(self.cache_dir)
        full_real = os.path.realpath(os.path.join(root_real, norm))
        if full_real == root_real or not full_real.startswith(root_real + os.sep):
            raise ValueError("Asset path escapes cache_dir: %s" % local_rel)
        return full_real

    def _prune_orphaned_cache(self, valid_rels):
        keep_abs = set()
        for rel in valid_rels:
            try:
                keep_abs.add(self.asset_path(rel))
            except Exception:
                continue
        skip_top = {"_ui", "manifest.json", "update_state.json", "boot_health.json"}
        for dirpath, dirnames, filenames in os.walk(self.cache_dir):
            if os.path.realpath(dirpath) == os.path.realpath(self.cache_dir):
                dirnames[:] = [d for d in dirnames if d not in skip_top]
            for fn in filenames:
                if fn in skip_top and os.path.realpath(dirpath) == os.path.realpath(self.cache_dir):
                    continue
                if fn.endswith(".tmp"):
                    continue
                fp = os.path.realpath(os.path.join(dirpath, fn))
                if fp not in keep_abs:
                    try:
                        os.unlink(fp)
                        self._hash_memo.pop(fp, None)
                    except Exception:
                        pass

    def _fetch_raw_manifest(self):
        url = "%s/api/player/%s/manifest" % (
            self.cfg["server_url"],
            urllib.parse.quote(str(self.cfg["screen_id"])),
        )
        req = urllib.request.Request(url, headers=_auth_headers(self.cfg))
        last_exc = None
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=12) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(2.0)
        raise last_exc

    def _download_asset_resumable(self, dl_url, dest, expected_sha=None, expected_bytes=None, max_attempts=4):
        """Download asset with HTTP Range resume and exponential backoff retries.

        Preserves the .tmp partial file across transient network failures so lossy
        Wi-Fi links can finish caching large videos incrementally.
        """
        tmp = dest + ".tmp"
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        # Drop stale (>6h) or oversized temp files before resuming
        if os.path.exists(tmp):
            try:
                st_tmp = os.stat(tmp)
                age = time.time() - st_tmp.st_mtime
                if age > 6 * 3600 or (expected_bytes and st_tmp.st_size > int(expected_bytes)):
                    os.unlink(tmp)
            except Exception:
                pass

        last_err = None
        for attempt in range(1, max_attempts + 1):
            existing = 0
            if os.path.exists(tmp):
                try:
                    existing = os.path.getsize(tmp)
                except Exception:
                    existing = 0

            headers = dict(_auth_headers(self.cfg))
            if existing > 0:
                headers["Range"] = "bytes=%d-" % existing
                log.info("Resuming asset %s from byte %d (attempt %d/%d)", dl_url, existing, attempt, max_attempts)
            else:
                log.info("Downloading asset %s -> %s (attempt %d/%d)", dl_url, dest, attempt, max_attempts)

            got_416 = False
            try:
                dl_req = urllib.request.Request(dl_url, headers=headers)
                with urllib.request.urlopen(dl_req, timeout=45) as dr:
                    status = getattr(dr, "status", None)
                    if status is None:
                        status = dr.getcode()
                    mode = "ab" if (status == 206 and existing > 0) else "wb"
                    cl_hdr = dr.headers.get("Content-Length") if hasattr(dr, "headers") else None
                    expected_chunk_len = None
                    if cl_hdr is not None:
                        try:
                            expected_chunk_len = int(cl_hdr)
                        except (TypeError, ValueError):
                            expected_chunk_len = None
                    got_bytes = 0
                    with open(tmp, mode) as out:
                        while True:
                            chunk = dr.read(64 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                            got_bytes += len(chunk)
                        out.flush()
                        os.fsync(out.fileno())
                    if expected_chunk_len is not None and got_bytes < expected_chunk_len:
                        raise IOError(
                            "Incomplete read (%d/%d bytes)" % (got_bytes, expected_chunk_len)
                        )
            except urllib.error.HTTPError as exc:
                if exc.code == 416 and existing > 0:
                    got_416 = True
                else:
                    last_err = exc
                    if attempt < max_attempts:
                        time.sleep(min(15.0, (2 ** attempt) + random.uniform(0.0, 1.5)))
                        continue
                    raise
            except Exception as exc:
                # Keep .tmp intact so the next attempt / sync cycle resumes from last flushed byte
                last_err = exc
                if attempt < max_attempts:
                    delay = min(15.0, (2 ** attempt) + random.uniform(0.0, 1.5))
                    log.warning("Transient download error for %s (keeping partial): %s (retry in %.1fs)", dest, exc, delay)
                    time.sleep(delay)
                    continue
                raise

            # Verify full-file SHA-256 (streaming in 256 KB blocks)
            actual = sha256_file(tmp)
            if expected_sha and actual != expected_sha:
                try:
                    os.unlink(tmp)
                except Exception:
                    pass
                last_err = ValueError("SHA-256 mismatch for %s" % os.path.basename(dest))
                if got_416:
                    log.warning("416 partial file failed SHA-256 for %s; restarting from byte 0", dest)
                else:
                    log.warning("SHA-256 mismatch for %s; restarting from byte 0", dest)
                if attempt < max_attempts:
                    time.sleep(min(10.0, 1.5 * attempt))
                    continue
                raise last_err

            os.replace(tmp, dest)
            st = os.stat(dest)
            self._hash_memo[dest] = ((st.st_size, st.st_mtime_ns), actual)
            return actual

        if last_err:
            raise last_err

    def _has_missing_assets(self, raw):
        for asset in raw.get("assets") or []:
            rel = asset.get("local_path")
            if not rel:
                continue
            try:
                dest = self.asset_path(rel)
            except ValueError:
                continue
            expected_sha = asset.get("sha256")
            if not os.path.exists(dest):
                return True
            if expected_sha:
                try:
                    if self._sha256_cached(dest) != expected_sha:
                        return True
                except Exception:
                    return True
        return False

    def _publish_manifest(self, raw, allow_uncached_remote=False):
        local_manifest = json.loads(json.dumps(raw))
        local_manifest["poll_interval_sec"] = 5
        srv_base = str(self.cfg.get("server_url") or "").rstrip("/")
        for reg in local_manifest.get("regions") or []:
            if reg.get("kind") == "playlist":
                for it in reg.get("items") or []:
                    if it.get("type") in ("video", "image") and it.get("local_path"):
                        lp = it["local_path"]
                        is_cached = False
                        try:
                            is_cached = os.path.isfile(self.asset_path(lp))
                        except ValueError:
                            is_cached = False
                        if is_cached or not allow_uncached_remote:
                            it["url"] = "/cache/" + lp.lstrip("/")
                        else:
                            orig_url = str(it.get("url") or "")
                            if orig_url.startswith("/"):
                                it["url"] = srv_base + orig_url
                            it.pop("local_path", None)

        mode = local_manifest.get("mode")
        standalone_url = extract_standalone_url(local_manifest)
        if (mode == "alert" or standalone_url) and self.hw is not None:
            try:
                self.hw.stop()
            except Exception:
                pass
        if mode == "alert" and local_manifest.get("alert"):
            playing = "ALERT: " + str(local_manifest["alert"].get("headline") or "")
        elif local_manifest.get("show"):
            playing = str(local_manifest["show"].get("name") or "")
        else:
            playing = "idle"

        with self.lock:
            self._manifest_gen += 1
            my_gen = self._manifest_gen
            self.manifest = local_manifest
            self.current_playing = playing

        _atomic_write_bytes(self.manifest_file, json.dumps(local_manifest).encode("utf-8"))
        log.info(
            "Synced manifest: mode=%s playing=%s assets=%d external_url=%s",
            mode, playing, len(raw.get("assets") or []), standalone_url or "-",
        )
        if self.kiosk is not None:
            try:
                self.kiosk.reconcile(local_manifest, manifest_gen=my_gen)
            except Exception as exc:
                log.warning("Kiosk reconcile error: %s", exc)
        return local_manifest, my_gen

    def sync_manifest_fast(self):
        """Fetch and publish manifest immediately without blocking on media downloads."""
        raw = self._fetch_raw_manifest()
        self._publish_manifest(raw, allow_uncached_remote=True)
        return self._has_missing_assets(raw)

    def trigger_background_sync(self):
        """Start (or coalesce into) a single-flight daemon worker to cache missing assets."""
        with self._bg_sync_lock:
            if self._bg_sync_running:
                self._bg_sync_pending = True
                return
            self._bg_sync_running = True
            self._bg_sync_pending = False

        def _worker():
            try:
                while True:
                    try:
                        self.sync_once()
                    except Exception as exc:
                        log.warning("Background asset sync failed: %s", exc)
                    with self._bg_sync_lock:
                        if self._bg_sync_pending:
                            self._bg_sync_pending = False
                            continue
                        self._bg_sync_running = False
                        break
            except Exception:
                with self._bg_sync_lock:
                    self._bg_sync_running = False

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

    def sync_once(self):
        re_needs_bg = False
        with self._sync_lock:
            with self.lock:
                pre_gen = self._manifest_gen
            raw = self._fetch_raw_manifest()

            # Download & verify any missing assets; isolate per-asset failures
            valid_rels = set()
            for asset in raw.get("assets") or []:
                rel = asset.get("local_path")
                if not rel:
                    continue
                try:
                    dest = self.asset_path(rel)
                except ValueError as exc:
                    log.warning("Skipping unsafe asset path %r: %s", rel, exc)
                    continue
                valid_rels.add(rel)
                expected_sha = asset.get("sha256")
                if os.path.exists(dest):
                    try:
                        if not expected_sha or self._sha256_cached(dest) == expected_sha:
                            continue
                    except Exception:
                        pass
                dl_url = self.cfg["server_url"] + asset["url"]
                try:
                    self._download_asset_resumable(
                        dl_url,
                        dest,
                        expected_sha=expected_sha,
                        expected_bytes=asset.get("bytes"),
                    )
                except Exception as exc:
                    log.warning("Asset sync failed for %s (partial preserved if network error): %s", rel, exc)

            # If a newer manifest (e.g. emergency alert) arrived mid-download, re-fetch before publishing
            with self.lock:
                gen_changed = (self._manifest_gen != pre_gen)
            if gen_changed:
                try:
                    raw = self._fetch_raw_manifest()
                except Exception as exc:
                    log.warning("Manifest re-fetch after download failed: %s", exc)
                for asset in raw.get("assets") or []:
                    rel = asset.get("local_path")
                    if rel:
                        valid_rels.add(rel)
                re_needs_bg = self._has_missing_assets(raw)

            self._publish_manifest(raw, allow_uncached_remote=re_needs_bg)
            if valid_rels or (raw.get("mode") == "idle"):
                self._prune_orphaned_cache(valid_rels)

        if re_needs_bg:
            with self._bg_sync_lock:
                self._bg_sync_pending = True

    def send_heartbeat(self, agent_version_label=None):
        with self.lock:
            playing = self.current_playing
        payload = json.dumps({
            "ip": get_local_ip(self.cfg.get("server_url")),
            "uptime": get_uptime_sec(),
            "current_playing": playing,
            "player_mode": "ondeck",
            "agent_version": agent_version_label or AGENT_VERSION,
            "telemetry": collect_telemetry(),
        }).encode("utf-8")
        url = "%s/api/player/%s/heartbeat" % (
            self.cfg["server_url"],
            urllib.parse.quote(str(self.cfg["screen_id"])),
        )
        req = urllib.request.Request(
            url,
            data=payload,
            headers=_auth_headers(self.cfg, {"Content-Type": "application/json"}),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
        try:
            return json.loads(raw) if raw else {}
        except Exception:
            return {}


_MAX_LOCAL_POST_BYTES = 64 * 1024


def make_handler(state, hw):
    class LocalPlayerHandler(http.server.BaseHTTPRequestHandler):
        timeout = 15

        def log_message(self, fmt, *args):
            pass

        def _is_loopback_host(self):
            host = (self.headers.get("Host") or "").strip().lower()
            if not host:
                return False
            if host.startswith("["):
                addr = host.split("]", 1)[0] + "]"
            else:
                addr = host.split(":", 1)[0]
            return addr in ("127.0.0.1", "localhost", "[::1]")

        def _check_local_post_auth(self):
            if not self._is_loopback_host():
                self.send_error(403, "Forbidden host")
                return False
            ct = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ct != "application/json":
                self.send_error(415, "Content-Type must be application/json")
                return False
            tok = (self.headers.get("X-OnDeck-Local-Token") or "").strip()
            if not tok or not hmac.compare_digest(tok, state.local_token):
                self.send_error(403, "Invalid local token")
                return False
            return True

        def _read_json_body(self):
            raw_len = (self.headers.get("Content-Length") or "0").strip()
            try:
                length = int(raw_len)
            except ValueError:
                self.send_error(400, "Invalid Content-Length")
                return None
            if length < 0 or length > _MAX_LOCAL_POST_BYTES:
                self.send_error(413, "Request body too large")
                return None
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                self.send_error(400, "Invalid JSON")
                return None

        def do_HEAD(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path == "/health":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                return
            if path.startswith("/cache/"):
                rel = urllib.parse.unquote(path[len("/cache/"):])
                try:
                    fp = state.asset_path(rel)
                except ValueError:
                    self.send_error(403)
                    return
                if not os.path.isfile(fp):
                    self.send_error(404)
                    return
                self._serve_file(fp, head_only=True)
                return
            self.send_error(404)

        def do_POST(self):
            if not self._check_local_post_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path == "/local/hwstop":
                self._send_json(hw.stop())
                return
            if path == "/local/sync":
                try:
                    needs_bg = state.sync_manifest_fast()
                    if needs_bg:
                        state.trigger_background_sync()
                    with state.lock:
                        ext = extract_standalone_url(state.manifest)
                    self._send_json({"status": "ok", "external_url": ext})
                except Exception as exc:
                    body = json.dumps({"status": "error", "error": str(exc)}).encode("utf-8")
                    try:
                        self.send_response(502)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                return
            if path == "/local/play-url":
                body = self._read_json_body()
                if body is None:
                    return
                target_url = body.get("url") or ""
                if not _is_http_url(target_url):
                    self._send_json({"status": "error", "error": "invalid url"})
                    return
                duration = body.get("duration", 15)
                transition = _norm_transition(body.get("transition"))
                resume = body.get("resume")
                if isinstance(resume, dict):
                    with state.lock:
                        state.resume_state = resume
                if state.kiosk is None:
                    self._send_json({"status": "error", "error": "kiosk unavailable"})
                    return
                ok, detail = state.kiosk.play_temporary_url(target_url, duration, transition=transition)
                self._send_json({"status": "ok" if ok else "rejected", "detail": detail})
                return
            if path == "/local/hwplay":
                body = self._read_json_body()
                if body is None:
                    return
                res = hw.play(
                    body.get("local_path") or "",
                    duration=body.get("duration", -1),
                    fit=body.get("fit", "fit"),
                    mute=bool(body.get("mute", False)),
                    loop=bool(body.get("loop", False)),
                )
                self._send_json(res)
                return
            self.send_error(404)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/health":
                self._send_json({"status": "ok", "agent_version": AGENT_VERSION, "screen_id": state.cfg["screen_id"]})
                return

            if path == "/local/capabilities":
                self._send_json(hw.capabilities())
                return

            if path == "/local/manifest":
                with state.lock:
                    data = state.manifest or {"mode": "idle", "regions": [], "poll_interval_sec": 5}
                self._send_json(data)
                return

            if path == "/local/weather":
                qs = parsed.query
                safe_key = hashlib.sha256(qs.encode("utf-8")).hexdigest()[:16]
                cache_fp = os.path.join(state.ui_cache_dir, "weather_%s.json" % safe_key)
                body = None
                try:
                    url = "%s/api/widgets/weather%s" % (state.cfg["server_url"], ("?" + qs) if qs else "")
                    req = urllib.request.Request(url, headers=_auth_headers(state.cfg))
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        body = resp.read()
                    try:
                        _atomic_write_bytes(cache_fp, body)
                    except Exception:
                        pass
                except Exception:
                    if os.path.isfile(cache_fp):
                        try:
                            with open(cache_fp, "rb") as f:
                                body = f.read()
                        except Exception:
                            body = None
                if body is None:
                    self.send_error(502, "Weather unavailable")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/local/resume":
                qs = urllib.parse.parse_qs(parsed.query)
                consume = (qs.get("consume", ["0"])[0] == "1")
                with state.lock:
                    data = state.resume_state
                    if consume:
                        state.resume_state = None
                self._send_json(data or {})
                return

            if path.startswith("/cache/"):
                rel = urllib.parse.unquote(path[len("/cache/"):])
                try:
                    fp = state.asset_path(rel)
                except ValueError:
                    self.send_error(403)
                    return
                if not os.path.isfile(fp):
                    self.send_error(404)
                    return
                self._serve_file(fp)
                return

            if path in ("/", "/player"):
                cached_html = os.path.join(state.ui_cache_dir, "player.html")
                body = None
                try:
                    url = "%s/player/%s" % (state.cfg["server_url"], urllib.parse.quote(str(state.cfg["screen_id"])))
                    with urllib.request.urlopen(url, timeout=10) as resp:
                        body = resp.read()
                    try:
                        _atomic_write_bytes(cached_html, body)
                    except Exception:
                        pass
                except Exception:
                    if os.path.isfile(cached_html):
                        try:
                            with open(cached_html, "rb") as f:
                                body = f.read()
                        except Exception:
                            body = None
                if body is None:
                    body = b"<html><head><meta http-equiv='refresh' content='15'></head><body style='background:#000;color:#fff;font-family:sans-serif;text-align:center;padding-top:40vh'><h1>Signage Server Offline</h1></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/static/"):
                rel = urllib.parse.unquote(path[len("/static/"):])
                if "\x00" in rel or rel.startswith("/") or rel.startswith("\\"):
                    self.send_error(403)
                    return
                norm_rel = os.path.normpath(rel.replace("\\", "/"))
                if norm_rel.startswith("..") or "/../" in ("/" + norm_rel):
                    self.send_error(403)
                    return
                ui_root = os.path.realpath(state.ui_cache_dir)
                cached_fp = os.path.realpath(os.path.join(ui_root, "static", norm_rel))
                if not cached_fp.startswith(ui_root + os.sep):
                    self.send_error(403)
                    return
                meta_fp = cached_fp + ".ct"
                body = None
                ct = "application/octet-stream"
                try:
                    url = state.cfg["server_url"] + "/static/" + urllib.parse.quote(norm_rel)
                    with urllib.request.urlopen(url, timeout=10) as resp:
                        body = resp.read()
                        ct = resp.headers.get("Content-Type", "application/octet-stream")
                    try:
                        _atomic_write_bytes(cached_fp, body)
                        _atomic_write_bytes(meta_fp, ct.encode("utf-8"))
                    except Exception:
                        pass
                except Exception:
                    if os.path.isfile(cached_fp):
                        try:
                            with open(cached_fp, "rb") as f:
                                body = f.read()
                            if os.path.isfile(meta_fp):
                                with open(meta_fp, "r") as f:
                                    ct = f.read().strip() or ct
                        except Exception:
                            body = None
                if body is None:
                    self.send_error(502)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ct)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            self.send_error(404)

        def _send_json(self, obj):
            body = json.dumps(obj).encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def _serve_file(self, fp, head_only=False):
            size = os.path.getsize(fp)
            ext = os.path.splitext(fp)[1].lower()
            ct = {
                ".mp4": "video/mp4",
                ".webm": "video/webm",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
                ".gif": "image/gif",
            }.get(ext, "application/octet-stream")
            try:
                rng = self.headers.get("Range")
                if rng and rng.startswith("bytes="):
                    spec = rng[6:].split(",")[0].strip()
                    parts = spec.split("-", 1)
                    try:
                        if len(parts) != 2 or (not parts[0] and not parts[1]):
                            raise ValueError("bad range")
                        if not parts[0]:
                            suffix = int(parts[1])
                            if suffix <= 0 or size == 0:
                                raise ValueError("bad suffix")
                            start = max(0, size - suffix)
                            end = size - 1
                        else:
                            start = int(parts[0])
                            end = int(parts[1]) if parts[1] else size - 1
                    except ValueError:
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.end_headers()
                        return
                    end = min(end, size - 1)
                    if start >= size or start > end:
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.end_headers()
                        return
                    length = end - start + 1
                    self.send_response(206)
                    self.send_header("Content-Type", ct)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
                    self.send_header("Content-Length", str(length))
                    self.end_headers()
                    if head_only:
                        return
                    with open(fp, "rb") as f:
                        f.seek(start)
                        rem = length
                        while rem > 0:
                            chunk = f.read(min(256 * 1024, rem))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            rem -= len(chunk)
                    return

                self.send_response(200)
                self.send_header("Content-Type", ct)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(size))
                self.end_headers()
                if head_only:
                    return
                with open(fp, "rb") as f:
                    shutil.copyfileobj(f, self.wfile, 256 * 1024)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    return LocalPlayerHandler


class ThreadedHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _cleanup_stale_xlock():
    try:
        rc = subprocess.call(["pgrep", "-x", "Xorg"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if rc != 0:
            for p in ("/tmp/.X0-lock", "/tmp/.X11-unix/X0"):
                try:
                    if os.path.exists(p):
                        os.unlink(p)
                except Exception:
                    pass
    except Exception:
        pass


def _clear_saved_window_placement(profile_dir):
    prefs_path = os.path.join(profile_dir, "Default", "Preferences")
    if not os.path.isfile(prefs_path):
        return
    try:
        with open(prefs_path, "r") as f:
            prefs = json.load(f)
        browser = prefs.get("browser")
        if isinstance(browser, dict) and "window_placement" in browser:
            browser.pop("window_placement", None)
            with open(prefs_path, "w") as f:
                json.dump(prefs, f)
    except Exception:
        pass


def _clear_chromium_singletons(profile_dir):
    for fn in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        p = os.path.join(profile_dir, fn)
        try:
            if os.path.lexists(p):
                os.unlink(p)
        except Exception:
            pass


def _write_kiosk_xinit_script(chromium, profile_dir, player_url, vt_num, rotation="", resolution="", cdp_port=9222, script_path=None):
    os.makedirs(profile_dir, exist_ok=True)
    xdg_cache = os.path.join(profile_dir, "xdg-cache")
    xdg_config = os.path.join(profile_dir, "xdg-config")
    os.makedirs(xdg_cache, exist_ok=True)
    os.makedirs(xdg_config, exist_ok=True)

    res = (resolution or "").strip().lower()
    m_res = re.match(r"^(\d{3,4})x(\d{3,4})$", res)
    explicit_mode = m_res.group(0) if m_res else ""
    auto_4k = (res == "auto-4k")

    if explicit_mode:
        mode_block = """REQ_MODE=%s
apply_mode() {
  local out="$1" rot="$2"
  local rot_arg=()
  if [[ -n "$rot" ]]; then rot_arg=(--rotate "$rot"); fi
  xrandr --output "$out" --primary --mode "$REQ_MODE" --rate 60 "${rot_arg[@]}" 2>/dev/null || \\
    xrandr --output "$out" --primary --mode "$REQ_MODE" "${rot_arg[@]}" 2>/dev/null || \\
    xrandr --output "$out" --primary --auto "${rot_arg[@]}" 2>/dev/null || true
}""" % shlex.quote(explicit_mode)
    elif auto_4k:
        mode_block = """apply_mode() {
  local out="$1" rot="$2"
  local rot_arg=()
  if [[ -n "$rot" ]]; then rot_arg=(--rotate "$rot"); fi
  xrandr --output "$out" --primary --auto "${rot_arg[@]}" 2>/dev/null || true
}"""
    else:
        # Default / auto-1080p: cap 4K TVs at smooth 1920x1080@60Hz unless explicitly set to 3840x2160 or auto-4k
        mode_block = """apply_mode() {
  local out="$1" rot="$2"
  local rot_arg=()
  if [[ -n "$rot" ]]; then rot_arg=(--rotate "$rot"); fi
  local cur_w=""
  cur_w="$(xrandr 2>/dev/null | awk '/ connected/{for(i=1;i<=NF;i++) if($i ~ /^[0-9]+x[0-9]+\\+/){split($i,a,"x"); print a[1]; exit}}')"
  if [[ -n "$cur_w" && "$cur_w" -gt 1920 ]] && xrandr 2>/dev/null | grep -qE '^ +1920x1080 '; then
    xrandr --output "$out" --primary --mode 1920x1080 --rate 60 "${rot_arg[@]}" 2>/dev/null || \\
      xrandr --output "$out" --primary --mode 1920x1080 "${rot_arg[@]}" 2>/dev/null || \\
      xrandr --output "$out" --primary --auto "${rot_arg[@]}" 2>/dev/null || true
  else
    xrandr --output "$out" --primary --auto "${rot_arg[@]}" 2>/dev/null || true
  fi
}"""

    rot = (rotation or "").strip().lower()
    if rot in ("normal", "left", "right", "inverted"):
        rotate_block = """%s
OUT="$(xrandr 2>/dev/null | awk '/ connected/{print $1; exit}')"
if [[ -n "$OUT" ]]; then
  apply_mode "$OUT" %s
fi""" % (mode_block, shlex.quote(rot))
    else:
        rotate_block = """# Preserve HDMI rotation configured by Yodeck (normal/left/right/inverted) and honor configured resolution
%s
OUT="$(xrandr 2>/dev/null | awk '/ connected/{print $1; exit}')"
ROT=""
if [[ -f /root/.fix_mode.sh ]]; then
  ROT="$(grep -oE -- '--rotate[[:space:]]+(normal|left|right|inverted)' /root/.fix_mode.sh 2>/dev/null | head -n1 | awk '{print $2}')"
fi
if [[ -n "$OUT" ]]; then
  apply_mode "$OUT" "$ROT"
fi""" % mode_block

    if not script_path:
        script_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "kiosk-xinit.sh")
    os.makedirs(os.path.dirname(script_path), exist_ok=True)
    content = """#!/usr/bin/env bash
export XDG_CACHE_HOME=%s
export XDG_CONFIG_HOME=%s

xsetroot -solid Black 2>/dev/null || true
xset -dpms s off s noblank 2>/dev/null || true
chvt %s 2>/dev/null || true

%s

SCREEN_DIM="$(xrandr 2>/dev/null | awk '/current/{for(i=1;i<=NF;i++) if($i=="current"){gsub(",","",$(i+3)); print $(i+1)","$(i+3); exit}}')"
SCREEN_W="${SCREEN_DIM%%,*}"
SCREEN_H="${SCREEN_DIM#*,}"
SCREEN_W="${SCREEN_W:-1920}"
SCREEN_H="${SCREEN_H:-1080}"

xdotool mousemove 3000 3000 2>/dev/null || true

# Enforce exact fullscreen window geometry under bare xinit (no window manager)
(
  for _ in $(seq 1 30); do
    WID="$(xdotool search --onlyvisible --class chromium 2>/dev/null | tail -n1 || true)"
    if [[ -n "$WID" ]]; then
      xdotool windowmove "$WID" 0 0 windowsize "$SCREEN_W" "$SCREEN_H" 2>/dev/null || true
      break
    fi
    sleep 0.5
  done
) &

exec %s \\
  --no-sandbox \\
  --test-type \\
  --kiosk \\
  --start-fullscreen \\
  --start-maximized \\
  --window-position=0,0 \\
  --window-size="${SCREEN_W},${SCREEN_H}" \\
  --ignore-gpu-blocklist \\
  --enable-gpu-rasterization \\
  --enable-zero-copy \\
  --no-first-run \\
  --noerrdialogs \\
  --disable-infobars \\
  --disable-session-crashed-bubble \\
  --disable-translate \\
  --disable-dev-shm-usage \\
  --autoplay-policy=no-user-gesture-required \\
  --remote-debugging-port=%d \\
  --check-for-update-interval=31536000 \\
  --user-data-dir=%s \\
  %s
""" % (
        shlex.quote(xdg_cache),
        shlex.quote(xdg_config),
        shlex.quote(str(vt_num)),
        rotate_block,
        shlex.quote(chromium),
        int(cdp_port),
        shlex.quote(profile_dir),
        shlex.quote(player_url),
    )
    _atomic_write_bytes(script_path, content.encode("utf-8"), mode=0o755)
    return script_path


def _resolve_chromium_bin(preferred):
    candidates = []
    if preferred:
        candidates.append(preferred)
    for c in ("/usr/bin/chromium-browser", "/usr/bin/chromium"):
        if c not in candidates:
            candidates.append(c)
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def _resolve_cage_bin():
    for c in ("/usr/bin/cage", "/usr/local/bin/cage"):
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def _write_kiosk_wayland_script(chromium, profile_dir, player_url, vt_num, rotation="", resolution="", cdp_port=9222, cage_bin="/usr/bin/cage", script_path=None):
    os.makedirs(profile_dir, exist_ok=True)
    xdg_cache = os.path.join(profile_dir, "xdg-cache")
    xdg_config = os.path.join(profile_dir, "xdg-config")
    os.makedirs(xdg_cache, exist_ok=True)
    os.makedirs(xdg_config, exist_ok=True)

    rot_map = {
        "normal": "normal",
        "right": "90",
        "inverted": "180",
        "left": "270",
    }
    rot = (rotation or "").strip().lower()
    wl_transform = rot_map.get(rot, "normal")
    res = (resolution or "").strip().lower()
    m_res = re.match(r"^(\d{3,4})x(\d{3,4})$", res)
    explicit_mode = m_res.group(0) if m_res else ""

    rotate_block = ""
    if wl_transform != "normal" or explicit_mode:
        wlr_args = ""
        if explicit_mode:
            wlr_args += " --mode " + shlex.quote(explicit_mode)
        if wl_transform != "normal":
            wlr_args += " --transform " + shlex.quote(wl_transform)
        rotate_block = """# Apply display mode/rotation once Wayland socket is ready
if command -v wlr-randr >/dev/null 2>&1; then
  (
    for _ in $(seq 1 30); do
      SOCK="$(ls -1 "$XDG_RUNTIME_DIR"/wayland-* 2>/dev/null | grep -v '\\.lock$' | head -n1 || true)"
      if [ -n "$SOCK" ] && [ -S "$SOCK" ]; then
        WLD="$(basename "$SOCK")"
        OUTS="$(WAYLAND_DISPLAY="$WLD" wlr-randr 2>/dev/null | awk '/^[^[:space:]]/{print $1}')"
        if [ -n "$OUTS" ]; then
          for OUT in $OUTS; do
            WAYLAND_DISPLAY="$WLD" wlr-randr --output "$OUT"%s 2>/dev/null || true
          done
          break
        fi
      fi
      sleep 0.5
    done
  ) &
fi""" % wlr_args

    seatd_line = ""
    if os.path.exists("/run/seatd.sock"):
        seatd_line = "export LIBSEAT_BACKEND=seatd"

    if not script_path:
        script_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "kiosk-wayland.sh")
    os.makedirs(os.path.dirname(script_path), exist_ok=True)
    content = """#!/usr/bin/env bash
export XDG_RUNTIME_DIR=/run/ondeck-wayland
mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
rm -f "$XDG_RUNTIME_DIR"/wayland-* 2>/dev/null || true
export XDG_CACHE_HOME=%s
export XDG_CONFIG_HOME=%s
export WLR_LIBINPUT_NO_DEVICES=1
%s

chvt %s 2>/dev/null || true

%s

exec %s -s -- %s \\
  --ozone-platform=wayland \\
  --enable-features=UseOzonePlatform,AcceleratedVideoDecodeLinuxGL,AcceleratedVideoDecodeLinuxZeroCopyGL \\
  --use-gl=angle \\
  --use-angle=gles \\
  --ignore-gpu-blocklist \\
  --enable-gpu-rasterization \\
  --enable-zero-copy \\
  --no-sandbox \\
  --test-type \\
  --kiosk \\
  --start-fullscreen \\
  --no-first-run \\
  --noerrdialogs \\
  --disable-infobars \\
  --disable-session-crashed-bubble \\
  --disable-translate \\
  --disable-dev-shm-usage \\
  --autoplay-policy=no-user-gesture-required \\
  --remote-debugging-port=%d \\
  --check-for-update-interval=31536000 \\
  --user-data-dir=%s \\
  %s
""" % (
        shlex.quote(xdg_cache),
        shlex.quote(xdg_config),
        seatd_line,
        shlex.quote(str(vt_num)),
        rotate_block,
        shlex.quote(cage_bin),
        shlex.quote(chromium),
        int(cdp_port),
        shlex.quote(profile_dir),
        shlex.quote(player_url),
    )
    _atomic_write_bytes(script_path, content.encode("utf-8"), mode=0o755)
    return script_path


class KioskController(object):
    """Supervises Chromium kiosk and navigates top-level standalone URLs via loopback CDP."""

    def __init__(self, cfg, state, stop_event):
        self.cfg = cfg
        self.state = state
        self.stop_event = stop_event
        self.cdp_port = int(cfg.get("cdp_port", 9222))
        port = int(cfg.get("local_port", 8787))
        ws_base = cfg["server_url"].replace("https://", "wss://").replace("http://", "ws://")
        ws_url = "%s/ws/player/%s" % (ws_base, urllib.parse.quote(str(cfg["screen_id"])))
        dev_tok = str(cfg.get("device_token") or "").strip()
        local_tok = getattr(state, "local_token", "") if state is not None else ""
        self.player_url = "http://127.0.0.1:%d/player?screen_id=%s&manifest_url=/local/manifest&ws_url=%s&local_token=%s" % (
            port,
            urllib.parse.quote(str(cfg["screen_id"])),
            urllib.parse.quote(ws_url, safe=""),
            urllib.parse.quote(local_tok, safe=""),
        )
        if dev_tok:
            self.player_url += "&ws_token=" + urllib.parse.quote(dev_tok, safe="")
        self._lock = threading.Lock()
        self._nav_lock = threading.Lock()
        self._nav_gen = 0
        self._last_reconcile_gen = 0
        self.desired_external_url = None
        self.active_url = None
        self.active_exit_transition = None
        self.temp_url = None
        self.temp_deadline = 0.0
        self.temp_transition = None
        self.last_enter_script_id = None
        self._last_manifest_key = ""
        self._proc = None
        self._restart_requested = threading.Event()

    def _script_dir(self):
        ag = self.cfg.get("agent_path") or os.path.realpath(__file__)
        cand = os.path.dirname(os.path.realpath(ag))
        if cand and os.access(cand, os.W_OK):
            return cand
        return self.cfg.get("cache_dir") or cand

    def desired_url(self):
        with self._lock:
            return self.desired_external_url or self.temp_url or self.player_url

    def is_external_active(self):
        with self._lock:
            return bool(self.desired_external_url or self.temp_url)

    def _navigate_to(self, nav_url, logical_url, exit_transition=None, enter_transition=None, run_exit=False):
        with self._lock:
            self._nav_gen += 1
            my_nav = self._nav_gen
        with self._nav_lock:
            with self._lock:
                if my_nav != self._nav_gen:
                    return False, "superseded"
            if run_exit and exit_transition:
                cdp_run_exit_transition(self.cdp_port, exit_transition, timeout=3.0)
            with self._lock:
                if my_nav != self._nav_gen:
                    return False, "superseded"
                prev_sid = self.last_enter_script_id
            last_err = ""
            for attempt in range(3):
                with self._lock:
                    if my_nav != self._nav_gen:
                        return False, "superseded"
                ok, detail, new_sid = cdp_navigate_with_transition(
                    self.cdp_port,
                    nav_url,
                    timeout=4.0,
                    enter_transition=enter_transition,
                    prev_script_id=prev_sid if attempt == 0 else None,
                )
                if ok:
                    with self._lock:
                        self.active_url = logical_url
                        self.last_enter_script_id = new_sid
                    log.info("Navigated Chromium top-level -> %s", logical_url)
                    return True, "ok"
                last_err = detail
                if attempt < 2:
                    time.sleep(0.5)
            log.warning("CDP navigate to %s failed (%s); restarting kiosk directly at target URL.", logical_url, last_err)
            self._restart_requested.set()
            return False, last_err

    def play_temporary_url(self, url, duration_sec, transition=None):
        if not _is_http_url(url):
            return False, "invalid url"
        try:
            dur = max(3.0, min(86400.0, float(duration_sec or 15)))
        except Exception:
            dur = 15.0
        nt = _norm_transition(transition)
        with self._lock:
            if self.desired_external_url:
                return False, "preempted by alert/standalone"
            proc = self._proc
            running = proc is not None and proc.poll() is None
            self.temp_url = url
            self.temp_deadline = time.monotonic() + dur
            self.temp_transition = nt
        if self.state is not None and getattr(self.state, "hw", None) is not None:
            try:
                self.state.hw.stop()
            except Exception:
                pass
        if not running:
            return True, "queued_for_launch"
        # player.js already ran exit animation on #stage; apply enter curtain on target URL
        ok, detail = self._navigate_to(
            url, url, enter_transition=nt, run_exit=False
        )
        return ok, detail

    def tick(self):
        with self._lock:
            if not self.temp_url or self.desired_external_url:
                return
            if time.monotonic() < self.temp_deadline:
                return
            trans = self.temp_transition
            finished_url = self.temp_url
            self.temp_url = None
            self.temp_deadline = 0.0
            self.temp_transition = None
            proc = self._proc
            running = proc is not None and proc.poll() is None
        log.info("Temporary playlist URL finished (%s); returning to player", finished_url)
        if not running:
            return
        nav_url = _append_enter_transition(self.player_url, trans)
        self._navigate_to(nav_url, self.player_url, exit_transition=trans, run_exit=True)

    def reconcile(self, manifest, manifest_gen=None):
        ext = extract_standalone_url(manifest)
        mkey = _manifest_key(manifest)
        alert = (manifest.get("alert") or {}) if isinstance(manifest, dict) else {}
        alert_enter = _norm_transition(alert.get("enter_transition")) if manifest.get("mode") == "alert" else None
        alert_exit = _norm_transition(alert.get("exit_transition")) if manifest.get("mode") == "alert" else None

        with self._lock:
            if manifest_gen is not None:
                if manifest_gen < self._last_reconcile_gen:
                    return
                self._last_reconcile_gen = manifest_gen
            prev_mkey = self._last_manifest_key
            self._last_manifest_key = mkey
            prev_ext = self.desired_external_url
            prev_exit_t = self.active_exit_transition
            had_temp = bool(self.temp_url)
            # If entering alert/standalone OR manifest changed while playing a temp URL, cancel temp URL
            cancel_temp = False
            if ext:
                self.temp_url = None
                self.temp_deadline = 0.0
                self.temp_transition = None
            elif had_temp and prev_mkey and mkey != prev_mkey:
                cancel_temp = True
                self.temp_url = None
                self.temp_deadline = 0.0
                self.temp_transition = None
            elif had_temp and not ext:
                # Let tick() cleanly finish the active playlist URL item
                return

            self.desired_external_url = ext
            if ext:
                self.active_exit_transition = alert_exit
                target = ext
            else:
                self.active_exit_transition = None
                target = self.player_url

            if target == self.active_url and not cancel_temp:
                return
            proc = self._proc
            running = proc is not None and proc.poll() is None

        if not running:
            return

        if ext:
            self._navigate_to(
                ext, ext,
                exit_transition=alert_enter if prev_ext != ext else None,
                enter_transition=alert_enter,
                run_exit=bool(alert_enter and alert_enter["type"] != "none"),
            )
        else:
            exit_t = prev_exit_t if prev_ext else None
            nav_url = _append_enter_transition(self.player_url, exit_t)
            self._navigate_to(nav_url, self.player_url, exit_transition=exit_t, run_exit=bool(exit_t and exit_t["type"] != "none"))

    def run(self):
        chromium = _resolve_chromium_bin(self.cfg.get("chromium_bin"))
        if not chromium:
            log.warning("Chromium binary not found; skipping kiosk launch.")
            return
        display = self.cfg.get("display", ":0")
        vt = self.cfg.get("vt", "vt3")
        vt_num = vt[2:] if str(vt).startswith("vt") and str(vt)[2:].isdigit() else "3"
        rotation = (self.cfg.get("rotation") or "").strip().lower()
        default_root = "/ds_storage/ondeck" if os.path.isdir("/ds_storage") else "/var/lib/ondeck"
        profile_dir = self.cfg.get("chromium_profile_dir") or os.path.join(default_root, "chromium")
        has_omx = bool(self.state and getattr(self.state, "hw", None) and self.state.hw.backend == "omxplayer")
        wayland_fast_fails = 0

        while not self.stop_event.is_set():
            self._restart_requested.clear()
            launch_url = self.desired_url()
            cage_bin = _resolve_cage_bin()
            backend = str(self.cfg.get("display_backend") or "auto").strip().lower()
            use_wayland = bool(
                cage_bin and (
                    backend == "wayland" or (
                        backend == "auto" and os.path.exists("/run/seatd.sock") and not has_omx and wayland_fast_fails < 2
                    )
                )
            )

            _clear_saved_window_placement(profile_dir)
            _clear_chromium_singletons(profile_dir)
            sdir = self._script_dir()
            resolution = str(self.cfg.get("resolution") or "").strip().lower()
            if use_wayland:
                wl_script = _write_kiosk_wayland_script(
                    chromium, profile_dir, launch_url, vt_num, rotation=rotation, resolution=resolution, cdp_port=self.cdp_port,
                    cage_bin=cage_bin, script_path=os.path.join(sdir, "kiosk-wayland.sh"),
                )
                launch_cmd = ["/bin/bash", wl_script]
                log.info("Starting kiosk (Wayland/cage): %s", launch_url)
            else:
                xinit_script = _write_kiosk_xinit_script(
                    chromium, profile_dir, launch_url, vt_num, rotation=rotation, resolution=resolution, cdp_port=self.cdp_port,
                    script_path=os.path.join(sdir, "kiosk-xinit.sh"),
                )
                launch_cmd = [
                    "xinit",
                    xinit_script,
                    "--",
                    display,
                    vt,
                    "-nolisten",
                    "tcp",
                    "-nocursor",
                ]
                _cleanup_stale_xlock()
                log.info("Starting kiosk (Xorg/xinit): %s", launch_url)

            started_at = time.monotonic()
            try:
                proc = subprocess.Popen(launch_cmd, start_new_session=True)
                with self._lock:
                    self._proc = proc
                    self.active_url = launch_url
                while proc.poll() is None and not self.stop_event.is_set() and not self._restart_requested.is_set():
                    time.sleep(0.5)
                if (self.stop_event.is_set() or self._restart_requested.is_set()) and proc.poll() is None:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                    except Exception:
                        proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                        except Exception:
                            proc.kill()
                        try:
                            proc.wait(timeout=2)
                        except Exception:
                            pass
                elif use_wayland and not self.stop_event.is_set() and not self._restart_requested.is_set():
                    elapsed = time.monotonic() - started_at
                    if elapsed < 8.0:
                        wayland_fast_fails += 1
                        log.warning(
                            "Wayland kiosk exited after %.1fs (rc=%s, failure %d/2); will fall back to Xorg after 2 failures.",
                            elapsed, proc.returncode, wayland_fast_fails,
                        )
                    else:
                        wayland_fast_fails = 0
            except Exception as exc:
                log.error("Kiosk launch error: %s", exc)
                if use_wayland:
                    wayland_fast_fails += 1
            finally:
                with self._lock:
                    self._proc = None
            if not self.stop_event.is_set():
                time.sleep(0.5 if self._restart_requested.is_set() else 3.0)


def kiosk_supervisor(cfg, stop_event, kiosk=None):
    ctrl = kiosk if kiosk is not None else KioskController(cfg, None, stop_event)
    ctrl.run()


def main():
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CONFIG_PATH
    cfg = load_config(cfg_path)
    if cfg.get("mute_audio", True):
        _mute_alsa_audio()
    state = AgentState(cfg)
    updater = SelfUpdater(cfg)
    if cfg.get("auto_update", True) and updater.record_boot_and_check_rollback():
        sys.exit(1)
    hw = HardwareVideoPlayer(state)
    state.hw = hw
    stop_event = threading.Event()

    def handle_sig(signum, frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)

    kiosk = KioskController(cfg, state, stop_event)
    state.kiosk = kiosk

    port = int(cfg.get("local_port", 8787))
    server = ThreadedHTTPServer(("127.0.0.1", port), make_handler(state, hw))
    http_thread = threading.Thread(target=server.serve_forever, daemon=True)
    http_thread.start()
    log.info(
        "Local cache proxy listening on http://127.0.0.1:%d (ver=%s, hw_video=%s, %dx%d rot=%d, cdp=%d, auto_update=%s)",
        port, updater.local_build_label(), hw.backend, hw.width, hw.height, hw.orientation, kiosk.cdp_port, bool(cfg.get("auto_update", True)),
    )

    # Fast initial manifest sync BEFORE starting kiosk so active alerts open directly top-level
    # without blocking Xorg/kiosk launch on multi-minute video downloads.
    initial_needs_bg = False
    try:
        initial_needs_bg = state.sync_manifest_fast()
    except Exception as exc:
        log.warning("Initial sync failed (will retry): %s", exc)

    kiosk_thread = None
    if cfg.get("launch_kiosk", True):
        kiosk_thread = threading.Thread(target=kiosk.run, daemon=True)
        kiosk_thread.start()

    if initial_needs_bg:
        state.trigger_background_sync()

    sync_int = max(5, int(cfg.get("sync_interval_sec", 30)))
    hb_int = max(10, int(cfg.get("heartbeat_interval_sec", 30)))
    upd_int = max(60, int(cfg.get("update_check_interval_sec", 300)))
    boot_at = time.monotonic()
    boot_reset_done = False
    next_sync = boot_at + (3 if kiosk.is_external_active() else sync_int)
    next_hb = boot_at + hb_int
    next_upd = boot_at + upd_int
    next_wh = boot_at + 15.0
    last_wh_power = None

    while not stop_event.is_set():
        now = time.monotonic()
        if not boot_reset_done and (now - boot_at) >= 60.0:
            updater.reset_boot_counter()
            boot_reset_done = True
        if now >= next_wh:
            next_wh = now + 30.0
            try:
                with state.lock:
                    cur_m = state.manifest
                if isinstance(cur_m, dict):
                    desired_on = None
                    if cur_m.get("mode") == "alert":
                        desired_on = True
                    else:
                        desired_on = _eval_working_hours_local(cur_m.get("working_hours"))
                    if desired_on is not None and desired_on != last_wh_power:
                        _set_local_display_power(desired_on)
                        last_wh_power = desired_on
                    elif desired_on is None:
                        last_wh_power = None
            except Exception as exc:
                log.warning("Working hours check failed: %s", exc)
        eff_sync_int = 3 if kiosk.is_external_active() else sync_int
        if next_sync > now + eff_sync_int:
            next_sync = now + eff_sync_int
        if now >= next_sync:
            try:
                needs_bg = state.sync_manifest_fast()
                if needs_bg:
                    state.trigger_background_sync()
            except Exception as exc:
                log.warning("Sync failed: %s", exc)
            eff_sync_int = 3 if kiosk.is_external_active() else sync_int
            next_sync = now + eff_sync_int
        if now >= next_hb:
            hb_resp = None
            try:
                hb_resp = state.send_heartbeat(updater.local_build_label())
            except Exception as exc:
                log.warning("Heartbeat failed: %s", exc)
            next_hb = now + hb_int
            if hb_resp and updater.needs_check(hb_resp):
                if updater.check_and_apply(hint_meta=hb_resp):
                    stop_event.set()
                    break
                next_upd = now + upd_int
        if now >= next_upd:
            if updater.check_and_apply():
                stop_event.set()
                break
            next_upd = now + upd_int
        kiosk.tick()
        time.sleep(0.25)

    hw.stop()
    server.shutdown()
    server.server_close()
    if kiosk_thread:
        kiosk_thread.join(timeout=12)


if __name__ == "__main__":
    main()
