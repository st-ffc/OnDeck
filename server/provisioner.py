"""Zero-touch Raspberry Pi provisioning bundle generator for Windows SD card flashing."""

import base64
import base64
import ipaddress
import io
import json
import re
import secrets
import shlex
import subprocess
import uuid
import zipfile
from typing import Any, Dict, Optional

from . import config, sanitize

# Pi 4B BCM43455 Wi-Fi/BT NVRAM firmware configuration
FIRMWARE_B64 = """
IyBTUERYLUxpY2Vuc2UtSWRlbnRpZmllcjogR1BMLTIuMCsKIyAoQykgQ29weXJpZ2h0IDIwMTgg
UmFzcGJlcnJ5IFBpIChUcmFkaW5nKSBMdGQuCiMgTlZSQU0gY29uZmlnIGZpbGUgZm9yIHRoZSBC
Q000MzQ1NSBXaUZpL0JUIGNoaXAgYXMgZm91bmQgb24gdGhlCiMgUmFzcGJlcnJ5IFBpIDQgTW9k
ZWwgQgphYTJnPTEKYWE1Zz0xCkF2Vm1pZF9jMD0xLDE2NSwyLDEwMCwyLDEwMCwyLDEwMCwyLDEw
MApib2FyZGZsYWdzPTB4MDA0ODAyMDEKYm9hcmRmbGFnczI9MHg0MDgwMDAwMApib2FyZGZsYWdz
Mz0weDQ0MjAwMTAwCmJvYXJkcmV2PTB4MTMwNApib2FyZHR5cGU9MHg2ZTQKYnRjX21vZGU9MQpi
dGNfcGFyYW1zMT0weDc1MzAKYnRjX3BhcmFyczg9MHg0ZTIwCmJ0Y19wYXJhbXM1MD0weDk3MmMK
Y2JmaWx0dHlwZT0xCmNja1B3cklkeENvcnI9MwpjY2tUc3NpRGVsYXk9MTUwCmRlYWRtYW5fdG89
NDgxNTAwMDAwCmRldmlkPTB4NDNhYgpkb3QxMWFnb2ZkbWhyYncxMjAyZ3BvPTB4NDQ0Mgpkb3Qx
MWJfb3B0cz0weDNhYTg1CmVkX3RocmVzaDJnPS01NAplZF90aHJlc2g1Zz0tNTQKZXVfZWR0aHJl
c2gyZz0tNTQKZXVfZWR0aHJlc2g1Zz0tNTQKZXh0cGFnYWluMmc9MgpleHRwYWdhaW41Zz0yCmZk
c3NsZXZlbF9jaDExPTYKZmVtY3RybD0wCml0cnN3PTEKbGRvMT00Cmx0ZWN4Zm5zZWw9MHgyMgps
dGVjeGdjaWdwaW89MHgzMgpsdGVjeG11eD0wCmx0ZWN4cGFkbnVtPTB4MDUwNAptYWNhZGRyPWI4
OjI3OmViOjc0OmYyOjZjCm1hbmZpZD0weDJkMAptYXhwMmdhMD04MAptYXhwNWdhMD04Miw4Miw4
Miw4MgptY3NidzIwMmdwbz0weDk4NDQ0NDIyCm1jc2J3MjA1Z2hwbz0weGI5NTU1MDAwCm1jc2J3
MjA1Z2xwbz0weGI5NTU1MDAwCm1jc2J3MjA1Z21wbz0weGI5NTU1MDAwCm1jc2J3NDAyZ3BvPTB4
OTg0NDQ0MjIKbWNzYnc0MDVnaHBvPTB4Yjk1NTUwMDAKbWNzYnc0MDVnbHBvPTB4Yjk1NTUwMDAK
bWNzYnc0MDVnbXBvPTB4Yjk1NTUwMDAKbWNzYnc4MDVnaHBvPTB4Yjk1NTUwMDAKbWNzYnc4MDVn
bHBvPTB4Yjk1NTUwMDAKbWNzYnc4MDVnbXBvPTB4Yjk1NTUwMDAKbm9jcmM9MQpvZmRtbHJidzIw
Mmdwbz0weDAwMjIKb2ZkbVRzc2lEZWxheT0xNTAKcGEyZ2EwPS0xMjksNjUyNSwtNzE4CnBhMmdh
MT0tMTQ5LDQ0MDgsLTYwMQpwYTVnYTA9LTE4NSw2ODM2LC04MTUsLTE4Niw2ODM4LC04MTUsLTE4
NCw2ODU5LC04MTUsLTE4NCw2ODgyLC04MTgKcGE1Z2ExPS0yMDIsNDI4NSwtNTc0LC0yMDEsNDMx
MiwtNTc4LC0xOTYsNDM5MSwtNTg2LC0yMDEsNDI5NCwtNTc1CnBkb2Zmc2V0Mmc0MG1hMD0xNgpw
ZG9mZnNldDJncGVyY2hhbj0wLC0yLDEsMCwxLDAsMSwxLDEsMCwwLC0xLC0xLDAKcGRvZmZzZXQ0
MG1hMD0weDg4ODgKcGRvZmZzZXQ4MG1hMD0weDg4ODgKcGRvZmZzZXRjY2ttYTA9MgpwaHljYWxf
dGVtcGRlbHRhPTE1CnByb2RpZD0weDA2ZTQKcmF3dGVtcHNlbnNlPTB4MWZmCnJ4Y2hhaW49MQpz
cm9tcmV2PTExCnN3Y3RybG1hcF8yZz0weDAwMDAwMDAwLDB4MDAwMDAwMDAsMHgwMDAwMDAwMCww
eDAxMDAwMCwweDNmZgpzd2N0cmxtYXBfNWc9MHgwMDEwMDAxMCwweDAwMjAwMDIwLDB4MDAyMDAw
MjAsMHgwMTAwMDAsMHgzZmUKc3djdHJsbWFwZXh0XzJnPTB4MDAwMDAwMDAsMHgwMDAwMDAwMCww
eDAwMDAwMDAwLDB4MDAwMDAwLDB4Mwpzd2N0cmxtYXBleHRfNWc9MHgwMDEwMDAwMCwweDAwMDAw
MDAwLDB4MDAwMDAwMDAsMHgwMDAwMDAsMHgzCnRzc2lwb3MyZz0xCnRzc2lwb3M1Zz0xCnR3b3Jh
bmdldHNzaTJnPTEKdHdvcmFuZ2V0c3NpNWc9MQp0eGNoYWluPTEKdHhwd3IyZ0FkY1NjYWxlPTEK
dHhwd3I1Z0FkY1NjYWxlPTEKdmNvZGl2bW9kZT0xCnZlbmRpZD0weDE0ZTQKeHRhbGZyZXE9Mzc0
MDAK
"""

SYSCTL_CONFIG = """# OnDeck Signage Media Streamer Network Tuning
net.core.rmem_max = 4194304
net.core.wmem_max = 4194304
net.ipv4.tcp_rmem = 4096 87380 4194304
net.ipv4.tcp_wmem = 4096 65536 4194304
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
"""

_FIVE_GHZ_FREQS = (
    "5180 5200 5220 5240 5260 5280 5300 5320 5500 5520 5540 5560 "
    "5580 5600 5660 5680 5700 5745 5765 5785 5805 5825 2412 2437 2462"
)


def _to_lf_bytes(text: str) -> bytes:
    """Encode strictly as UTF-8 without BOM using Unix LF line endings."""
    return text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def slugify_hostname(name: str) -> str:
    raw = re.sub(r"[^a-zA-Z0-9-]+", "-", (name or "player").strip().lower()).strip("-")
    raw = re.sub(r"-{2,}", "-", raw)
    if not raw:
        raw = "player"
    if not raw.startswith("ondeck-"):
        raw = f"ondeck-{raw}"
    return raw[:32].rstrip("-") or "ondeck-player"


def validate_hostname(hostname: str) -> str:
    clean = (hostname or "").strip().lower()
    if not clean or len(clean) > 63 or not re.match(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", clean):
        raise ValueError(f"Invalid hostname: {hostname!r}")
    return clean


def validate_admin_user(username: str) -> str:
    clean = (username or "ondeck").strip()
    if not re.match(r"^[a-z_][a-z0-9_-]{0,31}$", clean):
        raise ValueError(f"Invalid Linux username: {username!r}")
    return clean


def hash_linux_password(password: str) -> str:
    """Hash a Linux password with SHA-512 crypt via openssl stdin (never in argv)."""
    if not password:
        raise ValueError("Password cannot be empty")
    proc = subprocess.run(
        ["openssl", "passwd", "-6", "-stdin"],
        input=password,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    hashed = (proc.stdout or "").strip()
    if not hashed.startswith("$6$"):
        raise RuntimeError("openssl returned unexpected password hash format")
    return hashed


def _build_wpa_supplicant(ssid: str, psk: str) -> str:
    safe_ssid = ssid.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "")
    safe_psk = psk.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "")
    return (
        "country=US\n"
        "ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev\n"
        "update_config=0\n"
        "network={\n"
        f'    ssid="{safe_ssid}"\n'
        f'    psk="{safe_psk}"\n'
        f"    freq_list={_FIVE_GHZ_FREQS}\n"
        "}\n"
    )


_SCREEN_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TZ_RE = re.compile(r"^[A-Za-z0-9_/+.-]{1,64}$")


def _b64_text(txt: str) -> str:
    return base64.b64encode(txt.encode("utf-8")).decode("ascii")


def _no_ctrl(val: str, field: str, max_len: int = 256) -> str:
    s = str(val or "")
    if any(ord(c) < 32 or ord(c) == 127 for c in s):
        raise ValueError(f"{field} must not contain control characters or newlines")
    if len(s) > max_len:
        raise ValueError(f"{field} is too long (max {max_len} chars)")
    return s


def _validate_screen_id(sid: str) -> str:
    s = str(sid or "").strip()
    if not _SCREEN_ID_RE.match(s):
        raise ValueError("Invalid screen_id (use letters, digits, ., _, -)")
    return s


def _validate_ip_or_cidr(val: str, field: str, allow_cidr: bool = False) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    if allow_cidr and "/" in s:
        ipaddress.ip_network(s, strict=False)
        return s
    ipaddress.ip_address(s)
    return s


def _validate_dns_list(val: str) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    parts = [p.strip() for p in re.split(r"[,;\s]+", s) if p.strip()]
    for p in parts:
        ipaddress.ip_address(p)
    return ";".join(parts) + ";"


def _build_nmconnection_wifi(ssid: str, psk: str, static_ip: str = "", gateway: str = "", dns: str = "") -> str:
    clean_ssid = _no_ctrl(ssid, "wifi_ssid", 64)
    clean_psk = _no_ctrl(psk, "wifi_psk", 128)
    conn_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"ondeck-wifi-{clean_ssid}"))
    ipv4_block = "[ipv4]\nmethod=auto\n"
    if static_ip:
        addr = _validate_ip_or_cidr(static_ip, "static_ip", allow_cidr=True)
        addr_line = addr if "/" in addr else f"{addr}/24"
        gw = _validate_ip_or_cidr(gateway, "gateway", allow_cidr=False)
        dns_line = _validate_dns_list(dns)
        ipv4_block = f"[ipv4]\nmethod=manual\naddress1={addr_line}" + (f",{gw}" if gw else "") + "\n"
        if dns_line:
            ipv4_block += f"dns={dns_line}\n"
    return (
        "[connection]\n"
        "id=ondeck-wifi\n"
        f"uuid={conn_uuid}\n"
        "type=wifi\n"
        "interface-name=wlan0\n"
        "autoconnect=true\n"
        "autoconnect-priority=100\n\n"
        "[wifi]\n"
        "mode=infrastructure\n"
        f"ssid={clean_ssid}\n"
        "band=a\n\n"
        "[wifi-security]\n"
        "key-mgmt=wpa-psk\n"
        f"psk={clean_psk}\n\n"
        f"{ipv4_block}\n"
        "[ipv6]\n"
        "method=auto\n"
    )


def _build_nmconnection_eth(static_ip: str, gateway: str, dns: str) -> str:
    addr = _validate_ip_or_cidr(static_ip, "static_ip", allow_cidr=True)
    gw = _validate_ip_or_cidr(gateway, "gateway", allow_cidr=False)
    dns_line = _validate_dns_list(dns)
    conn_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"ondeck-eth-{addr}"))
    addr_line = addr if "/" in addr else f"{addr}/24"
    return (
        "[connection]\n"
        "id=ondeck-eth\n"
        f"uuid={conn_uuid}\n"
        "type=ethernet\n"
        "interface-name=eth0\n"
        "autoconnect=true\n"
        "autoconnect-priority=100\n\n"
        "[ipv4]\n"
        "method=manual\n"
        f"address1={addr_line}" + (f",{gw}" if gw else "") + "\n"
        + (f"dns={dns_line}\n" if dns_line else "")
        + "\n[ipv6]\n"
        "method=auto\n"
    )


def _build_snmpd_conf(location: str, sys_name: str, community: str = "", allow_cidr: str = "default") -> str:
    clean_loc = location.replace('"', "").replace("\r", " ").replace("\n", " ").strip()
    clean_name = sys_name.replace('"', "").replace("\r", " ").replace("\n", " ").strip()
    lines = [
        "agentAddress udp:161,udp6:[::]:161",
        f'sysLocation "{clean_loc}"',
        f'sysName "{clean_name}"',
        "sysContact IT Support",
        "view systemonly included .1.3.6.1.2.1.1",
        "view systemonly included .1.3.6.1.2.1.25.1",
    ]
    comm = _no_ctrl(community, "snmp_community", 64).strip() if community else ""
    src = _no_ctrl(allow_cidr or "default", "snmp_allow_cidr", 64).strip()
    if comm:
        lines.append(f"rocommunity {comm} {src}")
        lines.append(f"rocommunity6 {comm} {src} -V systemonly")
    return "\n".join(lines) + "\n"


def generate_firstrun_sh(cfg: Dict[str, Any]) -> str:
    hostname = validate_hostname(cfg["hostname"])
    admin_user = validate_admin_user(cfg.get("admin_user") or "ondeck")
    tz = (cfg.get("timezone") or config.TIMEZONE).strip()
    if not _TZ_RE.match(tz):
        raise ValueError("Invalid timezone")
    net_mode = cfg.get("network_mode") or "ethernet"
    pubkey = _no_ctrl((cfg.get("admin_ssh_pubkey") or cfg.get("librenms_ssh_pubkey") or config.ADMIN_SSH_PUBKEY).strip(), "ssh_pubkey", 2048)
    pw_hash = _no_ctrl((cfg.get("admin_password_hash") or "").strip(), "admin_password_hash", 256)
    lock_pw = bool(cfg.get("lock_admin_password"))

    if lock_pw:
        user_pw_block = f"passwd -l {shlex.quote(admin_user)} >/dev/null 2>&1 || true\n"
    elif pw_hash:
        user_pw_block = f"echo {shlex.quote(f'{admin_user}:{pw_hash}')} | chpasswd -e || true\n"
    else:
        user_pw_block = ""

    net_block = ""
    if net_mode == "wifi":
        ssid = _no_ctrl((cfg.get("wifi_ssid") or config.DEFAULT_WIFI_SSID).strip(), "wifi_ssid", 64)
        psk = _no_ctrl(cfg.get("wifi_psk") or "", "wifi_psk", 128)
        nm_wifi = _build_nmconnection_wifi(
            ssid, psk,
            static_ip=(cfg.get("static_ip") or "").strip(),
            gateway=(cfg.get("gateway") or "").strip(),
            dns=(cfg.get("dns") or "").strip(),
        )
        wpa_cfg = _build_wpa_supplicant(ssid, psk)
        net_block = f"""# Configure Wi-Fi (NetworkManager + wpa_supplicant fallback, base64-safe)
if command -v rfkill >/dev/null 2>&1; then
  rfkill unblock wifi || true
fi
mkdir -p /etc/NetworkManager/system-connections
echo {shlex.quote(_b64_text(nm_wifi))} | base64 -d > /etc/NetworkManager/system-connections/ondeck-wifi.nmconnection
chmod 600 /etc/NetworkManager/system-connections/ondeck-wifi.nmconnection
mkdir -p /etc/wpa_supplicant
echo {shlex.quote(_b64_text(wpa_cfg))} | base64 -d > /etc/wpa_supplicant/wpa_supplicant.conf
chmod 600 /etc/wpa_supplicant/wpa_supplicant.conf
if command -v iw >/dev/null 2>&1; then
  iw reg set US || true
fi
if [ -f /etc/default/crda ]; then
  sed -i 's/^REGDOMAIN=.*/REGDOMAIN=US/' /etc/default/crda
else
  echo 'REGDOMAIN=US' > /etc/default/crda
fi
"""
    elif (cfg.get("static_ip") or "").strip():
        nm_eth = _build_nmconnection_eth(
            (cfg.get("static_ip") or "").strip(),
            (cfg.get("gateway") or "").strip(),
            (cfg.get("dns") or "").strip(),
        )
        net_block = f"""# Configure Static Ethernet (NetworkManager, base64-safe)
mkdir -p /etc/NetworkManager/system-connections
echo {shlex.quote(_b64_text(nm_eth))} | base64 -d > /etc/NetworkManager/system-connections/ondeck-eth.nmconnection
chmod 600 /etc/NetworkManager/system-connections/ondeck-eth.nmconnection
"""

    return f"""#!/usr/bin/env bash
set -e
exec > /var/log/ondeck-firstrun.log 2>&1

BOOT_DIR="/boot/firmware"
[ -d "$BOOT_DIR" ] || BOOT_DIR="/boot"

echo "[*] OnDeck Stage 1 firstrun starting (hostname={hostname})..."

# Hostname & hosts
echo {shlex.quote(hostname)} > /etc/hostname
if grep -q '^127\\.0\\.1\\.1' /etc/hosts; then
  sed -i 's/^127\\.0\\.1\\.1.*/127.0.1.1\\t{hostname}/' /etc/hosts
else
  printf '127.0.1.1\\t{hostname}\\n' >> /etc/hosts
fi

# Timezone
if [ -f "/usr/share/zoneinfo/{tz}" ]; then
  ln -sf "/usr/share/zoneinfo/{tz}" /etc/localtime
  echo {shlex.quote(tz)} > /etc/timezone
fi

# Rename default 'pi' user cleanly when possible so userconf-pi never sees duplicate users
if ! id -u {shlex.quote(admin_user)} >/dev/null 2>&1; then
  if [ {shlex.quote(admin_user)} != "pi" ] && id -u pi >/dev/null 2>&1; then
    usermod -l {shlex.quote(admin_user)} -d {shlex.quote(f"/home/{admin_user}")} -m pi || true
    groupmod -n {shlex.quote(admin_user)} pi 2>/dev/null || true
    usermod -aG sudo,video,audio,render,input {shlex.quote(admin_user)} 2>/dev/null || usermod -aG sudo,video,audio,input {shlex.quote(admin_user)} 2>/dev/null || true
  fi
fi
if ! id -u {shlex.quote(admin_user)} >/dev/null 2>&1; then
  useradd -m -s /bin/bash -G sudo,video,audio,render,input {shlex.quote(admin_user)} || useradd -m -s /bin/bash -G sudo,video,audio,input {shlex.quote(admin_user)}
fi
{user_pw_block}
echo {shlex.quote(f"{admin_user} ALL=(ALL) NOPASSWD:ALL")} > /etc/sudoers.d/90-ondeck
chmod 440 /etc/sudoers.d/90-ondeck

# Mask & disable Raspberry Pi OS first-boot interactive user wizards (userconf-pi / piwiz)
rm -f /etc/systemd/system/multi-user.target.wants/userconfig.service
rm -f /etc/systemd/system/getty@tty1.service.d/userconfig.conf
rm -f /etc/systemd/system/getty@tty1.service.d/autologin.conf
ln -sf /dev/null /etc/systemd/system/userconfig.service
rm -f /etc/xdg/autostart/piwiz.desktop

# Authorize admin SSH key for root and admin user
if [ -n {shlex.quote(pubkey)} ]; then
  mkdir -p /root/.ssh
  echo {shlex.quote(pubkey)} >> /root/.ssh/authorized_keys
  sort -u /root/.ssh/authorized_keys -o /root/.ssh/authorized_keys
  chmod 700 /root/.ssh
  chmod 600 /root/.ssh/authorized_keys

  UHOME="$(eval echo ~{shlex.quote(admin_user)})"
  mkdir -p "$UHOME/.ssh"
  echo {shlex.quote(pubkey)} >> "$UHOME/.ssh/authorized_keys"
  sort -u "$UHOME/.ssh/authorized_keys" -o "$UHOME/.ssh/authorized_keys"
  chmod 700 "$UHOME/.ssh"
  chmod 600 "$UHOME/.ssh/authorized_keys"
  chown -R {shlex.quote(admin_user)}:{shlex.quote(admin_user)} "$UHOME/.ssh"
fi

# Enable SSH and allow root key-only login for remote fleet management
mkdir -p /etc/ssh/sshd_config.d
printf 'PermitRootLogin prohibit-password\\nPubkeyAuthentication yes\\n' > /etc/ssh/sshd_config.d/99-ondeck.conf
ln -sf /lib/systemd/system/ssh.service /etc/systemd/system/multi-user.target.wants/ssh.service 2>/dev/null || true
systemctl enable ssh >/dev/null 2>&1 || true

# Skip Raspberry Pi OS userconf interactive prompt
touch "$BOOT_DIR/ssh"

{net_block}

# Disable Bluetooth in config.txt (avoid 2.4 GHz RF interference)
if [ -f "$BOOT_DIR/config.txt" ] && ! grep -q '^dtoverlay=disable-bt' "$BOOT_DIR/config.txt"; then
  printf '\\ndtoverlay=disable-bt\\n' >> "$BOOT_DIR/config.txt"
fi

# Stage Stage 2 payload off FAT32 bootfs into /opt/ondeck-agent/staged
if [ -d "$BOOT_DIR/ondeck" ]; then
  mkdir -p /opt/ondeck-agent/staged
  cp -a "$BOOT_DIR/ondeck/." /opt/ondeck-agent/staged/
  chmod +x /opt/ondeck-agent/staged/firstboot.sh /opt/ondeck-agent/staged/agent.py /opt/ondeck-agent/staged/ondeck-switch 2>/dev/null || true
  if [ -f /opt/ondeck-agent/staged/ondeck-firstboot.service ]; then
    cp /opt/ondeck-agent/staged/ondeck-firstboot.service /etc/systemd/system/ondeck-firstboot.service
    mkdir -p /etc/systemd/system/multi-user.target.wants
    ln -sf /etc/systemd/system/ondeck-firstboot.service /etc/systemd/system/multi-user.target.wants/ondeck-firstboot.service
  fi
fi

# Remove systemd.run hook from cmdline.txt so Stage 1 runs only once
if [ -f "$BOOT_DIR/cmdline.txt" ]; then
  sed -i -E 's|[[:space:]]*systemd\\.run=[^[:space:]]*||g; s|[[:space:]]*systemd\\.run_success_action=[^[:space:]]*||g; s|[[:space:]]*systemd\\.unit=kernel-command-line\\.target||g; s|[[:space:]]+$||' "$BOOT_DIR/cmdline.txt"
fi

# Scrub firstrun.sh and userconf.txt (may contain Wi-Fi PSK / hash) before rebooting into Stage 2
rm -f "$BOOT_DIR/firstrun.sh" "$BOOT_DIR/userconf.txt"
sync
echo "[OK] Stage 1 complete. Rebooting into Stage 2..."
exit 0
"""


def generate_firstboot_sh(cfg: Dict[str, Any]) -> str:
    server_url = sanitize.validate_http_url(cfg.get("server_url") or config.PUBLIC_URL, allow_empty=False).rstrip("/")
    screen_id = _validate_screen_id(cfg.get("screen_id") or "")
    rotation = (cfg.get("rotation") or "normal").strip().lower()
    if rotation not in ("normal", "left", "right", "inverted"):
        rotation = "normal"
    snmp_loc = (cfg.get("snmp_location") or cfg.get("name") or screen_id).strip()
    snmp_name = (cfg.get("snmp_name") or cfg.get("hostname") or screen_id).strip()
    snmp_comm = (cfg.get("snmp_community") if cfg.get("snmp_community") is not None else config.SNMP_COMMUNITY) or ""
    snmp_allow = (cfg.get("snmp_allow_cidr") or config.SNMP_ALLOW_CIDR or "default").strip()
    firmware_txt = base64.b64decode("".join(FIRMWARE_B64.split())).decode("utf-8")
    snmp_conf = _build_snmpd_conf(snmp_loc, snmp_name, community=snmp_comm, allow_cidr=snmp_allow)

    agent_cfg: Dict[str, Any] = {
        "server_url": server_url,
        "screen_id": screen_id,
        "cache_dir": "/var/lib/ondeck/cache",
        "chromium_profile_dir": "/var/lib/ondeck/chromium",
        "local_port": 8787,
        "sync_interval_sec": 30,
        "heartbeat_interval_sec": 30,
        "auto_update": True,
        "update_check_interval_sec": 300,
        "launch_kiosk": True,
        "vt": "vt3",
        "display": ":0",
        "rotation": rotation,
        "mute_audio": True,
        "sound_output": "muted",
    }
    if cfg.get("device_token"):
        agent_cfg["device_token"] = str(cfg["device_token"])

    return f"""#!/usr/bin/env bash
set -euo pipefail
exec >> /var/log/ondeck-firstboot.log 2>&1

MARKER="/etc/ondeck-agent/.provisioned"
if [ -f "$MARKER" ]; then
  echo "[*] Already provisioned; exiting."
  exit 0
fi

BOOT_DIR="/boot/firmware"
[ -d "$BOOT_DIR" ] || BOOT_DIR="/boot"
PAYLOAD_DIR="/opt/ondeck-agent/staged"
[ -d "$PAYLOAD_DIR" ] || PAYLOAD_DIR="$BOOT_DIR/ondeck"

tty_status() {{
  echo "[OnDeck] $1"
  echo "[OnDeck] $1" > /dev/tty1 2>/dev/null || true
}}

on_exit() {{
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    tty_status "Provisioning failed (exit $rc) - see /var/log/ondeck-firstboot.log"
  fi
}}
trap on_exit EXIT

tty_status "Stage 2 provisioning started ($(date -Is))"

# Wait up to 90s for network & OnDeck server reachability
tty_status "Waiting for network connectivity to {server_url}..."
for i in $(seq 1 30); do
  if curl -fsS --max-time 4 {shlex.quote(server_url + "/healthz")} >/dev/null 2>&1; then
    tty_status "Network ready: reached {server_url}"
    break
  fi
  echo "[*] Waiting for network/server ({server_url})... attempt $i/30"
  sleep 3
done

# Sync system clock before APT (Pi 4B has no hardware RTC)
tty_status "Syncing system clock..."
timedatectl set-ntp true >/dev/null 2>&1 || true
NTP_SYNCED=0
for i in $(seq 1 10); do
  if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || echo no)" = "yes" ]; then
    NTP_SYNCED=1
    break
  fi
  sleep 1
done
if [ "$NTP_SYNCED" -eq 0 ]; then
  HTTP_DATE="$(curl -sI --max-time 5 {shlex.quote(server_url + "/healthz")} 2>/dev/null | sed -n 's/^[Dd][Aa][Tt][Ee]:[[:space:]]*//p' | tr -d '\\r' | head -n1 || true)"
  if [ -n "$HTTP_DATE" ]; then
    date -s "$HTTP_DATE" >/dev/null 2>&1 || true
    echo "[*] Clock synced via HTTP Date header: $(date -Is)"
  fi
else
  echo "[*] Clock synced via NTP: $(date -Is)"
fi

# Pi 4B Broadcom NVRAM Wi-Fi tuning (only on Pi 4B hardware)
if [ -f /proc/device-tree/model ] && grep -qi "Raspberry Pi 4" /proc/device-tree/model; then
  echo "[*] Installing Pi 4B BCM43455 NVRAM firmware..."
  mkdir -p /lib/firmware/brcm
  cat << 'FW_EOF' > /lib/firmware/brcm/brcmfmac43455-sdio.raspberrypi,4-model-b.txt
{firmware_txt.rstrip()}
FW_EOF
  chmod 644 /lib/firmware/brcm/brcmfmac43455-sdio.raspberrypi,4-model-b.txt
fi

# Disable Bluetooth services & cap journald logs
systemctl mask --now bluetooth hciuart >/dev/null 2>&1 || true
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\\nSystemMaxUse=50M\\n' > /etc/systemd/journald.conf.d/00-journal-size.conf
systemctl restart systemd-journald >/dev/null 2>&1 || true

# TCP BBR & 4MB socket buffers
cat << 'SYSCTL_EOF' > /etc/sysctl.d/99-ondeck-network.conf
{SYSCTL_CONFIG.rstrip()}
SYSCTL_EOF
sysctl --system >/dev/null 2>&1 || true

# Install kiosk + SNMP packages
tty_status "Installing Xorg, Chromium kiosk, and SNMP daemon (2-4 minutes)..."
export DEBIAN_FRONTEND=noninteractive
APT_OK=0
for attempt in 1 2 3; do
  if apt-get update -o Acquire::http::Timeout=20 </dev/null; then
    APT_OK=1
    break
  fi
  echo "[*] apt-get update failed (attempt $attempt/3); retrying in 10s..."
  sleep 10
done
if [ "$APT_OK" -ne 1 ]; then
  echo "[!] apt-get update failed after 3 attempts"
  exit 100
fi
CHROMIUM_PKG="chromium"
if ! apt-cache show chromium >/dev/null 2>&1; then
  CHROMIUM_PKG="chromium-browser"
fi
apt-get install -y --no-install-recommends \\
  xserver-xorg xinit x11-xserver-utils xdotool snmpd curl "$CHROMIUM_PKG" </dev/null

# Install tear-free Wayland kiosk stack on Bookworm/Trixie (Xorg remains automatic fallback)
apt-get install -y --no-install-recommends cage wlr-randr grim seatd </dev/null || true
systemctl enable --now seatd >/dev/null 2>&1 || true

CHROMIUM_BIN="/usr/bin/chromium"
[ -x "$CHROMIUM_BIN" ] || CHROMIUM_BIN="/usr/bin/chromium-browser"

# Configure SNMP daemon (base64-safe; community omitted unless explicitly configured)
mkdir -p /etc/snmp
echo {shlex.quote(_b64_text(snmp_conf))} | base64 -d > /etc/snmp/snmpd.conf
chmod 600 /etc/snmp/snmpd.conf
systemctl enable snmpd >/dev/null 2>&1 || true
systemctl restart snmpd >/dev/null 2>&1 || true

# Install OnDeck agent & switcher
mkdir -p /usr/local/bin /opt/ondeck-agent /etc/ondeck-agent /var/lib/ondeck/cache /var/lib/ondeck/chromium
install -D -m 0755 "$PAYLOAD_DIR/agent.py" /opt/ondeck-agent/agent.py
install -D -m 0755 "$PAYLOAD_DIR/ondeck-switch" /usr/local/bin/ondeck-switch
install -D -m 0644 "$PAYLOAD_DIR/ondeck-agent.service" /etc/systemd/system/ondeck-agent.service
if [ -f "$PAYLOAD_DIR/ondeck-wifi-watchdog" ]; then
  install -D -m 0755 "$PAYLOAD_DIR/ondeck-wifi-watchdog" /usr/local/bin/ondeck-wifi-watchdog
  install -D -m 0644 "$PAYLOAD_DIR/ondeck-wifi-watchdog.service" /etc/systemd/system/ondeck-wifi-watchdog.service
  install -D -m 0644 "$PAYLOAD_DIR/ondeck-wifi-watchdog.timer" /etc/systemd/system/ondeck-wifi-watchdog.timer
fi

python3 - "$CHROMIUM_BIN" {shlex.quote(_b64_text(json.dumps(agent_cfg)))} << 'PYEOF'
import base64, json, os, sys
cfg = json.loads(base64.b64decode(sys.argv[2]).decode("utf-8"))
cfg["chromium_bin"] = sys.argv[1]
p = "/etc/ondeck-agent/config.json"
tmp = p + ".tmp"
with open(tmp, "w") as f:
    json.dump(cfg, f, indent=2)
    f.write("\\n")
os.chmod(tmp, 0o600)
os.replace(tmp, p)
PYEOF
# Mute ALSA audio by default (signage plays silent)
amixer sset HDMI 0% mute >/dev/null 2>&1 || amixer sset PCM 0% mute >/dev/null 2>&1 || true

# Start OnDeck agent & mark provisioning complete
tty_status "Starting OnDeck kiosk player..."
systemctl daemon-reload
systemctl enable ondeck-agent.service
systemctl start ondeck-agent.service
if [ -f /etc/systemd/system/ondeck-wifi-watchdog.timer ]; then
  systemctl enable --now ondeck-wifi-watchdog.timer >/dev/null 2>&1 || true
fi

touch "$MARKER"
systemctl disable ondeck-firstboot.service >/dev/null 2>&1 || true

# Scrub bootfs & staged payloads (remove any staged files/configs)
rm -rf /opt/ondeck-agent/staged "$BOOT_DIR/ondeck" "$BOOT_DIR/userconf.txt"
apt-get clean
journalctl --vacuum-time=7d >/dev/null 2>&1 || true
tty_status "Provisioning complete!"
"""


def generate_firstboot_service() -> str:
    return (
        "[Unit]\n"
        "Description=OnDeck Zero-Touch First-Boot Provisioning\n"
        "After=network-online.target time-sync.target\n"
        "Wants=network-online.target time-sync.target\n"
        "ConditionPathExists=!/etc/ondeck-agent/.provisioned\n"
        "StartLimitIntervalSec=300\n"
        "StartLimitBurst=5\n\n"
        "[Service]\n"
        "Type=simple\n"
        "ExecStart=/bin/bash -c 'if [ -x /opt/ondeck-agent/staged/firstboot.sh ]; then exec /bin/bash /opt/ondeck-agent/staged/firstboot.sh; else exec /bin/bash /boot/firmware/ondeck/firstboot.sh; fi'\n"
        "RemainAfterExit=yes\n"
        "Restart=on-failure\n"
        "RestartSec=15\n"
        "TimeoutStartSec=900\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def generate_cloud_init_user_data(cfg: Dict[str, Any]) -> str:
    """cloud-init fallback for Raspberry Pi OS Trixie (cloudinit-rpi)."""
    hostname = validate_hostname(cfg["hostname"])
    admin_user = validate_admin_user(cfg.get("admin_user") or "ondeck")
    tz = (cfg.get("timezone") or config.TIMEZONE).strip()
    if not _TZ_RE.match(tz):
        raise ValueError("Invalid timezone")
    pubkey = _no_ctrl((cfg.get("admin_ssh_pubkey") or cfg.get("librenms_ssh_pubkey") or config.ADMIN_SSH_PUBKEY).strip(), "ssh_pubkey", 2048)
    pw_hash = _no_ctrl((cfg.get("admin_password_hash") or "").strip(), "admin_password_hash", 256)
    lock_pw = bool(cfg.get("lock_admin_password"))

    lines = [
        "#cloud-config",
        f"hostname: {json.dumps(hostname)}",
        f"timezone: {json.dumps(tz)}",
        "ssh_pwauth: false" if lock_pw else "ssh_pwauth: true",
        "users:",
        "  - default",
        f"  - name: {json.dumps(admin_user)}",
        "    groups: [sudo, video, audio, render, input]",
        "    shell: /bin/bash",
        '    sudo: "ALL=(ALL) NOPASSWD:ALL"',
    ]
    if lock_pw:
        lines.append("    lock_passwd: true")
    elif pw_hash:
        lines.append(f"    passwd: {json.dumps(pw_hash)}")
        lines.append("    lock_passwd: false")
    if pubkey:
        lines.append("    ssh_authorized_keys:")
        lines.append(f"      - {json.dumps(pubkey)}")
    lines.extend([
        "runcmd:",
        "  - [bash, -c, 'mkdir -p /root/.ssh && [ -n \"$1\" ] && echo \"$1\" >> /root/.ssh/authorized_keys && sort -u /root/.ssh/authorized_keys -o /root/.ssh/authorized_keys && chmod 700 /root/.ssh && chmod 600 /root/.ssh/authorized_keys', _, " + json.dumps(pubkey) + "]",
        "  - [bash, -c, 'if [ ! -f /etc/ondeck-agent/.provisioned ] && [ -f /boot/firmware/ondeck/firstboot.sh ]; then bash /boot/firmware/ondeck/firstboot.sh; fi']",
    ])
    return "\n".join(lines) + "\n"


def _build_readme(meta: Dict[str, Any]) -> str:
    return (
        "OnDeck Raspberry Pi Zero-Touch Provisioner (Windows)\n"
        "====================================================\n\n"
        f"Screen:   {meta['name']} (ID: {meta['screen_id']})\n"
        f"Hostname: {meta['hostname']}\n"
        f"Network:  {meta['network_summary']}\n"
        f"Display:  {meta['orientation']} (rotation: {meta['rotation']})\n"
        f"Server:   {meta['server_url']}\n\n"
        "How to Use:\n"
        "1. Extract this entire ZIP file to a folder on Windows 10/11.\n"
        "2. Insert your blank microSD card into the Windows machine.\n"
        "3. Double-click Launch-OnDeck-Provisioner.cmd (approve the UAC prompt).\n"
        "4. Pick Raspberry Pi OS Lite 64-bit (Bookworm recommended) and your SD card,\n"
        "   then click 'Flash & Provision SD Card'.\n"
        "5. Insert the ejected SD card into the Raspberry Pi 4B or 5 and power it on.\n"
        "   First boot takes ~2-5 minutes and automatically registers with OnDeck.\n\n"
        "Security Note: This ZIP contains Wi-Fi/account provisioning data.\n"
        "Delete the extracted folder once your SD card has been flashed.\n"
    )


def build_windows_bundle_zip(cfg: Dict[str, Any]) -> bytes:
    """Create the downloadable Windows provisioner ZIP bundle in memory."""
    hostname = validate_hostname(cfg["hostname"])
    admin_user = validate_admin_user(cfg.get("admin_user") or "ondeck")
    net_mode = cfg.get("network_mode") or "ethernet"
    if net_mode == "wifi":
        ssid = (cfg.get("wifi_ssid") or config.DEFAULT_WIFI_SSID).strip()
        net_summary = f"Wi-Fi ({ssid})" + (f" [{cfg['static_ip']}]" if cfg.get("static_ip") else " [DHCP]")
    else:
        net_summary = "Ethernet" + (f" [{cfg['static_ip']}]" if cfg.get("static_ip") else " [DHCP]")

    meta = {
        "screen_id": str(cfg["screen_id"]),
        "name": str(cfg["name"]),
        "hostname": hostname,
        "orientation": str(cfg.get("orientation") or "landscape"),
        "rotation": str(cfg.get("rotation") or "normal"),
        "resolution": str(cfg.get("resolution") or "1920x1080"),
        "network_mode": net_mode,
        "network_summary": net_summary,
        "admin_user": admin_user,
        "server_url": (cfg.get("server_url") or config.PUBLIC_URL).rstrip("/"),
    }

    enriched = dict(cfg)
    enriched["hostname"] = hostname
    enriched["admin_user"] = admin_user
    if cfg.get("admin_password"):
        enriched["admin_password_hash"] = hash_linux_password(cfg["admin_password"])
        enriched["lock_admin_password"] = False
    elif cfg.get("admin_password_hash"):
        enriched["admin_password_hash"] = cfg["admin_password_hash"]
        enriched["lock_admin_password"] = False
    else:
        # Always emit a valid userconf.txt hash to bypass Raspberry Pi OS userconf-pi wizard;
        # firstrun.sh locks the password immediately when no fallback password was requested.
        enriched["admin_password_hash"] = hash_linux_password(secrets.token_urlsafe(24))
        enriched["lock_admin_password"] = True

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # Windows launcher (CRLF enforced) & GUI script (7-bit ASCII)
        cmd_bytes = (config.PROVISION_DIR / "Launch-OnDeck-Provisioner.cmd").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        ps1_bytes = (config.PROVISION_DIR / "OnDeck-Pi-Provisioner.ps1").read_bytes()
        zf.writestr("Launch-OnDeck-Provisioner.cmd", cmd_bytes)
        zf.writestr("OnDeck-Pi-Provisioner.ps1", ps1_bytes)
        zf.writestr("README.txt", _build_readme(meta).replace("\n", "\r\n").encode("utf-8"))
        zf.writestr("payload/provision-config.json", json.dumps(meta, indent=2).encode("utf-8"))

        # Linux bootfs payload — strictly UTF-8 without BOM and Unix LF line endings
        zf.writestr("payload/bootfs/ssh", b"")
        zf.writestr("payload/bootfs/firstrun.sh", _to_lf_bytes(generate_firstrun_sh(enriched)))
        zf.writestr("payload/bootfs/user-data", _to_lf_bytes(generate_cloud_init_user_data(enriched)))
        zf.writestr("payload/bootfs/userconf.txt", _to_lf_bytes(f"{admin_user}:{enriched['admin_password_hash']}\n"))
        zf.writestr("payload/bootfs/ondeck/ondeck-firstboot.service", _to_lf_bytes(generate_firstboot_service()))
        zf.writestr("payload/bootfs/ondeck/firstboot.sh", _to_lf_bytes(generate_firstboot_sh(enriched)))
        zf.writestr("payload/bootfs/ondeck/agent.py", _to_lf_bytes((config.PLAYER_DIR / "agent.py").read_text("utf-8")))
        zf.writestr("payload/bootfs/ondeck/ondeck-switch", _to_lf_bytes((config.PLAYER_DIR / "ondeck-switch").read_text("utf-8")))
        zf.writestr("payload/bootfs/ondeck/ondeck-agent.service", _to_lf_bytes((config.PLAYER_DIR / "ondeck-agent.service").read_text("utf-8")))
        zf.writestr("payload/bootfs/ondeck/ondeck-wifi-watchdog", _to_lf_bytes((config.PLAYER_DIR / "ondeck-wifi-watchdog").read_text("utf-8")))
        zf.writestr("payload/bootfs/ondeck/ondeck-wifi-watchdog.service", _to_lf_bytes((config.PLAYER_DIR / "ondeck-wifi-watchdog.service").read_text("utf-8")))
        zf.writestr("payload/bootfs/ondeck/ondeck-wifi-watchdog.timer", _to_lf_bytes((config.PLAYER_DIR / "ondeck-wifi-watchdog.timer").read_text("utf-8")))

    return buf.getvalue()
