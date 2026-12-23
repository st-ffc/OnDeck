#!/usr/bin/env python3
"""Sign and verify OnDeck player release files using offline ECDSA P-256 (SHA-256).

Usage:
  python3 scripts/sign_player_release.py               # sign player/agent.py and player/ondeck-switch
  python3 scripts/sign_player_release.py --verify-only # verify player/release_sigs.json against pubkey
"""

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PLAYER_DIR = ROOT_DIR / "player"
DEFAULT_KEY = Path(os.environ.get("ONDECK_SIGNING_KEY_PATH") or "/home/mis/.config/ondeck/update-signing-key.pem")
DEFAULT_PUB = PLAYER_DIR / "update_signing_pub.pem"
DEFAULT_OUT = PLAYER_DIR / "release_sigs.json"
RELEASE_FILES = ("agent.py", "ondeck-switch", "ondeck-wifi-watchdog")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(256 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sign_file(file_path: Path, key_path: Path) -> str:
    with tempfile.NamedTemporaryFile(delete=False) as sig_tmp:
        sig_path = sig_tmp.name
    try:
        subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(key_path), "-out", sig_path, str(file_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return base64.b64encode(Path(sig_path).read_bytes()).decode("ascii")
    finally:
        try:
            os.unlink(sig_path)
        except OSError:
            pass


def verify_file(file_path: Path, pub_path: Path, sig_b64: str) -> None:
    sig_bytes = base64.b64decode(sig_b64, validate=True)
    with tempfile.NamedTemporaryFile(delete=False) as sig_tmp:
        sig_tmp.write(sig_bytes)
        sig_path = sig_tmp.name
    try:
        proc = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(pub_path), "-signature", sig_path, str(file_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0 or "Verified OK" not in (proc.stdout or ""):
            raise ValueError(f"Signature verification failed for {file_path.name}: {proc.stdout.strip()} {proc.stderr.strip()}")
    finally:
        try:
            os.unlink(sig_path)
        except OSError:
            pass


def verify_manifest(pub_path: Path, sigs_path: Path) -> None:
    if not pub_path.is_file():
        raise FileNotFoundError(f"Public key not found: {pub_path}")
    if not sigs_path.is_file():
        raise FileNotFoundError(f"Signature manifest not found: {sigs_path}")
    data = json.loads(sigs_path.read_text(encoding="utf-8"))
    if data.get("algorithm") != "ecdsa-sha256":
        raise ValueError(f"Unsupported algorithm: {data.get('algorithm')!r}")
    files = data.get("files") or {}
    for fn in RELEASE_FILES:
        fp = PLAYER_DIR / fn
        if not fp.is_file():
            raise FileNotFoundError(f"Release file missing: {fp}")
        entry = files.get(fn)
        if not isinstance(entry, dict):
            raise ValueError(f"Missing signature entry for {fn}")
        actual_sha = sha256_file(fp)
        if entry.get("sha256") != actual_sha:
            raise ValueError(f"SHA-256 mismatch for {fn} (manifest={entry.get('sha256')}, actual={actual_sha})")
        verify_file(fp, pub_path, str(entry.get("sig_b64") or ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="Sign or verify OnDeck player release files.")
    parser.add_argument("--key", type=Path, default=DEFAULT_KEY, help="Offline ECDSA P-256 private key PEM.")
    parser.add_argument("--pub", type=Path, default=DEFAULT_PUB, help="ECDSA P-256 public key PEM.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Signature manifest JSON output path.")
    parser.add_argument("--verify-only", action="store_true", help="Verify existing release_sigs.json without signing.")
    parser.add_argument("--force", action="store_true", help="Re-sign all release files even if unchanged.")
    args = parser.parse_args()

    if args.verify_only:
        verify_manifest(args.pub, args.out)
        print(f"[OK] Verified ECDSA P-256 signatures in {args.out}")
        return 0

    if not args.key.is_file():
        print(f"Error: signing key not found: {args.key}", file=sys.stderr)
        return 1
    if not args.pub.is_file():
        print(f"Error: public key not found: {args.pub}", file=sys.stderr)
        return 1

    existing_files = {}
    if not args.force and args.out.is_file():
        try:
            old_data = json.loads(args.out.read_text(encoding="utf-8"))
            if old_data.get("algorithm") == "ecdsa-sha256" and isinstance(old_data.get("files"), dict):
                existing_files = old_data["files"]
        except Exception:
            existing_files = {}

    entries = {}
    resigned = []
    for fn in RELEASE_FILES:
        fp = PLAYER_DIR / fn
        if not fp.is_file():
            print(f"Error: missing release file: {fp}", file=sys.stderr)
            return 1
        sha = sha256_file(fp)
        prev = existing_files.get(fn)
        reused = False
        if not args.force and isinstance(prev, dict) and prev.get("sha256") == sha and prev.get("sig_b64"):
            try:
                verify_file(fp, args.pub, str(prev["sig_b64"]))
                entries[fn] = {"sha256": sha, "sig_b64": str(prev["sig_b64"])}
                reused = True
            except Exception:
                reused = False
        if not reused:
            sig_b64 = sign_file(fp, args.key)
            verify_file(fp, args.pub, sig_b64)
            entries[fn] = {"sha256": sha, "sig_b64": sig_b64}
            resigned.append(fn)

    if not resigned and set(existing_files.keys()) == set(entries.keys()):
        print(f"[OK] All release signatures already up to date in {args.out}")
        return 0

    manifest = {"algorithm": "ecdsa-sha256", "files": entries}
    tmp = args.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, args.out)
    print(f"[OK] Signed {len(resigned)} changed file(s) ({', '.join(resigned) or 'manifest synced'}) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
