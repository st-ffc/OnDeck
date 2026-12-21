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
import ipaddress
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PLAYER_DIR = ROOT_DIR / "player"
CATALOG_PATH = ROOT_DIR / "migration" / "catalog.json"
DEFAULT_JUMP_HOST = os.environ.get("ONDECK_JUMP_HOST", "").strip()
DEFAULT_KNOWN_HOSTS = os.environ.get("ONDECK_SSH_KNOWN_HOSTS", "").strip()

REMOTE_EXEC = r'''
import base64, json, os, shlex, subprocess, sys

payload = globals().get("SWITCH_PAYLOAD")
if payload is None:
    payload = json.load(sys.stdin)
action = payload["action"]
targets = payload["targets"]
opts = payload.get("opts") or {}
known_hosts = (payload.get("known_hosts") or "").strip()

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
        out = subprocess.check_output(["php", artisan, "tinker", "--execute", php], text=True, timeout=20)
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

PWS = None

def run_on_pi(ip, cmd, stdin_data=None, timeout=60):
    global PWS
    wrapped_cmd = f"LC_ALL=C bash -c {shlex.quote(cmd)}"
    ssh_opts = ["ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=5"]
    if known_hosts:
        ssh_opts.extend(["-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}"])
    else:
        ssh_opts.extend(["-o", "StrictHostKeyChecking=accept-new", "-o", "UserKnownHostsFile=/dev/null"])
    ssh_opts.extend(["--", f"root@{ip}", wrapped_cmd])
    try:
        r = subprocess.run(ssh_opts, input=stdin_data, capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0:
            return True, "root_key", r.stdout.strip()
        err = (r.stderr or r.stdout).strip()
        if not (r.returncode == 255 and ("Permission denied" in err or "publickey" in err)):
            return False, "root_key", err[-300:]
    except Exception as e:
        return False, "root_key", str(e)

    if PWS is None:
        PWS = load_notes_passwords()
    pw = PWS.get(ip)
    if not pw:
        return False, "no_pw", "Permission denied and no password found in inventory notes"
    try:
        import paramiko
    except ImportError:
        return False, "no_paramiko", "Permission denied on SSH key and paramiko is not installed"

    c = paramiko.SSHClient()
    if known_hosts and os.path.isfile(known_hosts):
        c.load_host_keys(known_hosts)
        c.set_missing_host_key_policy(paramiko.RejectPolicy())
    else:
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(ip, username="user", password=pw, timeout=6, look_for_keys=False, allow_agent=False)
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
                remote_exec_cmd = f"sudo -S -p '' env LC_ALL=C bash -c {shlex.quote(cmd)} < {shlex.quote(tmp_in)}"
            else:
                remote_exec_cmd = f"sudo -S -p '' env LC_ALL=C bash -c {shlex.quote(cmd)}"
            si, so, se = c.exec_command(remote_exec_cmd, timeout=timeout)
            si.write(pw + "\n")
            si.flush()
            si.channel.shutdown_write()
            out = so.read().decode("utf-8", errors="replace").strip()
            serr = se.read().decode("utf-8", errors="replace").strip()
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
    return False, "user_sudo", (serr or out)[-300:]

results = []
for ip in targets:
    if action == "status":
        cmd = (
            'if [ -x /usr/local/bin/ondeck-switch ]; then '
            '/usr/local/bin/ondeck-switch status; '
            'else '
            'DS=$(systemctl is-active digital-signage.service 2>/dev/null) || DS=inactive; '
            'WD=$(systemctl is-active yodeckwdg.service 2>/dev/null) || WD=inactive; '
            'CB=$(systemctl is-active cb_daemon.service 2>/dev/null) || CB=inactive; '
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
            "        if safe in ('install.sh', 'ondeck-switch', 'agent.py'):\n"
            "            os.chmod(dest, 0o755)\n"
            "    cmd = [os.path.join(tmp, 'install.sh'), '--server', p['server_url']]\n"
            "    if p.get('screen_id'):\n"
            "        cmd.extend(['--screen-id', p['screen_id']])\n"
            "    if p.get('activate'):\n"
            "        cmd.append('--activate')\n"
            "    r = subprocess.run(cmd)\n"
            "    raise SystemExit(r.returncode)\n"
            "finally:\n"
            "    shutil.rmtree(tmp, ignore_errors=True)\n"
        )
        inst_b64 = base64.b64encode(installer_py.encode("utf-8")).decode("ascii")
        ok, auth, out = run_on_pi(
            ip,
            f"python3 -c 'import base64; exec(base64.b64decode(\"{inst_b64}\").decode())'",
            stdin_data=json.dumps(opts) + "\n",
            timeout=90,
        )
    elif action == "switch":
        mode = opts["mode"]
        if mode not in ("yodeck", "ondeck", "selfhosted"):
            ok, auth, out = False, "none", f"Invalid mode: {mode}"
        else:
            ok, auth, out = run_on_pi(ip, f"/usr/local/bin/ondeck-switch {shlex.quote(mode)}")
    else:
        ok, auth, out = False, "none", f"Unknown action: {action}"
    results.append({"ip": ip, "ok": ok, "auth": auth, "output": out})

print(json.dumps(results, indent=2))
'''


def _validate_ip(val: str) -> str:
    s = (val or "").strip()
    ipaddress.ip_address(s)
    return s


def resolve_targets(args):
    if args.host:
        return [_validate_ip(h) for h in args.host.split(",") if h.strip()]
    if not CATALOG_PATH.exists():
        print(f"Catalog not found at {CATALOG_PATH}", file=sys.stderr)
        sys.exit(1)
    cat = json.loads(CATALOG_PATH.read_text())
    if args.group:
        ips = [_validate_ip(s["ip"]) for s in cat["screens"] if args.group in (s.get("groups") or []) and s.get("online_at_export") and s.get("ip")]
        if not ips:
            print(f"No online screens found in group '{args.group}'", file=sys.stderr)
            sys.exit(1)
        return sorted(set(ips))
    if args.all:
        return sorted(_validate_ip(s["ip"]) for s in cat["screens"] if s.get("online_at_export") and s.get("ip"))
    print("Specify --host, --group, or --all", file=sys.stderr)
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Switch Raspberry Pi players between Yodeck & OnDeck modes")
    sub = parser.add_subparsers(dest="action", required=True)

    for name in ("status", "install", "switch"):
        p = sub.add_parser(name)
        p.add_argument("--host", help="Single IP or comma-separated IPs")
        p.add_argument("--group", help="Screen group key from catalog")
        p.add_argument("--all", action="store_true", help="All online screens from catalog")
        p.add_argument("--jump-host", default=DEFAULT_JUMP_HOST, help="SSH jump host (user@host; defaults to ONDECK_JUMP_HOST)")
        p.add_argument("--known-hosts", default=DEFAULT_KNOWN_HOSTS, help="Optional SSH known_hosts path")
        if name == "install":
            p.add_argument("--server", required=True, help="OnDeck server URL (e.g. https://ondeck.example.com)")
            p.add_argument("--screen-id", help="Override screen ID (defaults to Yodeck twin screen_id)")
            p.add_argument("--activate", action="store_true", help="Immediately switch to ondeck after install")
        if name == "switch":
            p.add_argument("--mode", required=True, choices=["yodeck", "ondeck", "selfhosted"])

    args = parser.parse_args()
    jump_host = (args.jump_host or "").strip()
    if not jump_host or jump_host.startswith("-"):
        print("Specify a valid --jump-host user@host or set ONDECK_JUMP_HOST", file=sys.stderr)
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

    envelope = {
        "driver": REMOTE_EXEC,
        "action": args.action,
        "targets": targets,
        "opts": opts,
        "known_hosts": (args.known_hosts or "").strip(),
    }
    remote_cmd = (
        "python3 -c 'import json,sys; p=json.load(sys.stdin); "
        "exec(compile(p[\"driver\"], \"<ondeck-switch>\", \"exec\"), {\"__name__\":\"__main__\",\"SWITCH_PAYLOAD\":p})'"
    )
    ssh_cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
    if args.known_hosts:
        ssh_cmd.extend(["-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={args.known_hosts}"])
    else:
        ssh_cmd.extend(["-o", "StrictHostKeyChecking=accept-new"])
    ssh_cmd.extend(["--", jump_host, remote_cmd])

    proc = subprocess.run(
        ssh_cmd,
        input=json.dumps(envelope),
        capture_output=True, text=True, timeout=180,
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
