#!/usr/bin/env python3
"""
Fleet control CLI to check status, install side-by-side, and switch Raspberry Pi
players cleanly between Yodeck and OnDeck modes via an optional SSH jump box.

Examples:
  python3 scripts/switch_player.py status --host 192.0.2.50 --jump-host ops@jumphost.example.com
  python3 scripts/switch_player.py status --group lobby --jump-host ops@jumphost.example.com
  python3 scripts/switch_player.py install --host 192.0.2.50 --server https://ondeck.example.com --jump-host ops@jumphost.example.com
  python3 scripts/switch_player.py switch --host 192.0.2.50 --mode ondeck --jump-host ops@jumphost.example.com
  python3 scripts/switch_player.py switch --host 192.0.2.50 --mode yodeck --jump-host ops@jumphost.example.com
"""

import argparse
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PLAYER_DIR = ROOT_DIR / "player"
CATALOG_PATH = ROOT_DIR / "migration" / "catalog.json"
DEFAULT_JUMP_HOST = os.environ.get("ONDECK_JUMP_HOST", "").strip()

REMOTE_EXEC = r'''
import base64, json, os, subprocess, sys
import paramiko

action = sys.argv[1]
targets = json.loads(sys.argv[2])
opts = json.loads(sys.argv[3])

def load_notes_passwords():
    artisan = "/opt/librenms/artisan"
    if not os.path.exists(artisan):
        return {}
    php = (
        '$devs = App\\Models\\Device::whereNotNull("notes")'
        '  ->where("notes", "!=", "")'
        '  ->get(["hostname", "notes"]);'
        'echo $devs->toJson();'
    )
    try:
        out = subprocess.check_output(["php", artisan, "tinker", "--execute", php], text=True)
        devs = json.loads(out[out.find("["):])
    except Exception:
        return {}
    pws = {}
    for d in devs:
        notes = d.get("notes") or ""
        lines = [l.strip() for l in notes.replace("\r", "").split("\n") if l.strip()]
        if len(lines) >= 2:
            pws[d["hostname"]] = lines[1]
    return pws

PWS = load_notes_passwords()

def run_on_pi(ip, cmd, stdin_data=None):
    # Try root SSH key first
    try:
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=5", f"root@{ip}", cmd],
            input=stdin_data, capture_output=True, text=True, timeout=45
        )
        if r.returncode == 0:
            return True, "root_key", r.stdout.strip()
        err = (r.stderr or r.stdout).strip()
        if "Permission denied" not in err and "publickey" not in err:
            return False, "root_key", err[-300:]
    except Exception as e:
        err = str(e)
        if "Permission denied" not in err:
            return False, "root_key", err

    pw = PWS.get(ip)
    if not pw:
        return False, "no_pw", "Permission denied and no password found in inventory notes"
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(ip, username="user", password=pw, timeout=6, look_for_keys=False, allow_agent=False)
    si, so, se = c.exec_command(f"sudo -S -p '' bash -c {json.dumps(cmd)}", timeout=45)
    si.write(pw + "\n")
    if stdin_data:
        si.write(stdin_data)
    si.flush()
    si.channel.shutdown_write()
    out = so.read().decode("utf-8", errors="replace").strip()
    serr = se.read().decode("utf-8", errors="replace").strip()
    rc = so.channel.recv_exit_status()
    c.close()
    if rc == 0:
        return True, "user_sudo", out
    return False, "user_sudo", (serr or out)[-300:]

results = []
for ip in targets:
    if action == "status":
        cmd = (
            'if [ -x /usr/local/bin/ondeck-switch ]; then '
            '/usr/local/bin/ondeck-switch status; '
            'else '
            'DS=$(systemctl is-active digital-signage.service 2>/dev/null || echo inactive); '
            'WD=$(systemctl is-active yodeckwdg.service 2>/dev/null || echo inactive); '
            'CB=$(systemctl is-active cb_daemon.service 2>/dev/null || echo inactive); '
            'MODE="stopped"; [ "$DS" = "active" ] && MODE="yodeck"; '
            'echo "MODE=$MODE"; '
            'echo "digital-signage.service=$DS"; '
            'echo "yodeckwdg.service=$WD"; '
            'echo "cb_daemon.service=$CB"; '
            'echo "ondeck-agent.service=not-installed"; '
            'fi'
        )
        ok, auth, out = run_on_pi(ip, cmd)
    elif action == "install":
        files_b64 = opts["files_b64"]
        server_url = opts["server_url"]
        screen_id = opts.get("screen_id") or ""
        activate_flag = "--activate" if opts.get("activate") else ""
        sid_flag = f"--screen-id {screen_id}" if screen_id else ""
        parts = ["rm -rf /tmp/ondeck-install && mkdir -p /tmp/ondeck-install"]
        for fname, b64 in files_b64.items():
            parts.append(f"echo '{b64}' | base64 -d > /tmp/ondeck-install/{fname}")
        parts.append("chmod +x /tmp/ondeck-install/install.sh /tmp/ondeck-install/ondeck-switch /tmp/ondeck-install/agent.py")
        parts.append(f"/tmp/ondeck-install/install.sh --server {server_url} {sid_flag} {activate_flag}")
        parts.append("rm -rf /tmp/ondeck-install")
        ok, auth, out = run_on_pi(ip, " && ".join(parts))
    elif action == "switch":
        mode = opts["mode"]
        ok, auth, out = run_on_pi(ip, f"/usr/local/bin/ondeck-switch {mode}")
    else:
        ok, auth, out = False, "none", f"Unknown action: {action}"
    results.append({"ip": ip, "ok": ok, "auth": auth, "output": out})

print(json.dumps(results, indent=2))
'''


def resolve_targets(args):
    if args.host:
        return [h.strip() for h in args.host.split(",") if h.strip()]
    if not CATALOG_PATH.exists():
        print(f"Catalog not found at {CATALOG_PATH}", file=sys.stderr)
        sys.exit(1)
    cat = json.loads(CATALOG_PATH.read_text())
    if args.group:
        ips = [s["ip"] for s in cat["screens"] if args.group in (s.get("groups") or []) and s.get("online_at_export")]
        if not ips:
            print(f"No online screens found in group '{args.group}'", file=sys.stderr)
            sys.exit(1)
        return sorted(set(ips))
    if args.all:
        return sorted(s["ip"] for s in cat["screens"] if s.get("online_at_export"))
    print("Specify --host, --group, or --all", file=sys.stderr)
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Switch Yodeck Pis between Yodeck & Self-Hosted modes")
    sub = parser.add_subparsers(dest="action", required=True)

    for name in ("status", "install", "switch"):
        p = sub.add_parser(name)
        p.add_argument("--host", help="Single IP or comma-separated IPs")
        p.add_argument("--group", help="Screen group key from catalog")
        p.add_argument("--all", action="store_true", help="All online screens from catalog")
        p.add_argument("--jump-host", default=DEFAULT_JUMP_HOST, help="SSH jump host (user@host; defaults to ONDECK_JUMP_HOST)")
        if name == "install":
            p.add_argument("--server", required=True, help="OnDeck server URL (e.g. https://ondeck.example.com)")
            p.add_argument("--screen-id", help="Override screen ID (defaults to Yodeck twin screen_id)")
            p.add_argument("--activate", action="store_true", help="Immediately switch to ondeck after install")
        if name == "switch":
            p.add_argument("--mode", required=True, choices=["yodeck", "ondeck", "selfhosted"])

    args = parser.parse_args()
    jump_host = (args.jump_host or "").strip()
    if not jump_host:
        print("Specify --jump-host user@host or set ONDECK_JUMP_HOST", file=sys.stderr)
        sys.exit(1)
    targets = resolve_targets(args)
    opts = {}
    if args.action == "install":
        files_b64 = {}
        for fn in ("agent.py", "ondeck-agent.service", "ondeck-switch", "install.sh"):
            files_b64[fn] = base64.b64encode((PLAYER_DIR / fn).read_bytes()).decode()
        opts = {
            "files_b64": files_b64,
            "server_url": args.server.rstrip("/"),
            "screen_id": args.screen_id or "",
            "activate": bool(args.activate),
        }
    elif args.action == "switch":
        opts = {"mode": args.mode}

    driver_b64 = base64.b64encode(REMOTE_EXEC.encode()).decode()
    t_b64 = base64.b64encode(json.dumps(targets).encode()).decode()
    o_b64 = base64.b64encode(json.dumps(opts).encode()).decode()
    remote_cmd = (
        f"python3 -c 'import base64,sys; "
        f"sys.argv=[\"sw\", \"{args.action}\", base64.b64decode(\"{t_b64}\").decode(), base64.b64decode(\"{o_b64}\").decode()]; "
        f"exec(base64.b64decode(\"{driver_b64}\").decode())'"
    )
    proc = subprocess.run(
        ["ssh", "-o", "StrictHostKeyChecking=no", jump_host, remote_cmd],
        capture_output=True, text=True, timeout=180
    )
    if proc.returncode != 0:
        print("ERROR:", proc.stderr, file=sys.stderr)
        sys.exit(proc.returncode)

    results = json.loads(proc.stdout)
    ok_count = sum(1 for r in results if r["ok"])
    for r in results:
        tag = "OK" if r["ok"] else "FAIL"
        print(f"=== [{tag}] {r['ip']} (auth={r['auth']}) ===")
        print(r["output"])
    if ok_count != len(results):
        sys.exit(2)


if __name__ == "__main__":
    main()
