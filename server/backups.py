"""Online SQLite + SSH known_hosts backup archive manager for OnDeck."""

import io
import json
import os
import re
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config, db

_SAFE_BACKUP_RE = re.compile(r"^ondeck-backup-\d{8}-\d{6}(?:-[a-f0-9]{4,8})?\.tar\.gz$")


def backups_dir() -> Path:
    d = config.DATA_DIR / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_backup_settings(conn: sqlite3.Connection) -> Dict[str, Any]:
    defaults = {
        "auto_daily": True,
        "retain_count": 14,
        "last_run": None,
    }
    raw = db.get_kv_json(conn, "backup_settings", defaults)
    out = dict(defaults)
    if isinstance(raw, dict):
        out["auto_daily"] = bool(raw.get("auto_daily", True))
        try:
            out["retain_count"] = max(1, min(90, int(raw.get("retain_count", 14))))
        except (TypeError, ValueError):
            out["retain_count"] = 14
        out["last_run"] = raw.get("last_run")
    return out


def save_backup_settings(conn: sqlite3.Connection, updates: Dict[str, Any]) -> Dict[str, Any]:
    cur = get_backup_settings(conn)
    if "auto_daily" in updates and updates["auto_daily"] is not None:
        cur["auto_daily"] = bool(updates["auto_daily"])
    if "retain_count" in updates and updates["retain_count"] is not None:
        try:
            cur["retain_count"] = max(1, min(90, int(updates["retain_count"])))
        except (TypeError, ValueError):
            raise ValueError("retain_count must be an integer between 1 and 90")
    if "last_run" in updates:
        cur["last_run"] = updates["last_run"]
    db.set_kv_json(conn, "backup_settings", cur)
    return cur


def create_backup_archive(dest_path: Optional[Path] = None) -> bytes | Path:
    """Create a consistent WAL-safe .tar.gz containing ondeck.db, ssh_known_hosts, and manifest.json."""
    now_iso = datetime.now(timezone.utc).isoformat()
    tmp_db_fd, tmp_db_str = tempfile.mkstemp(prefix="ondeck-bkp-", suffix=".db")
    os.close(tmp_db_fd)
    tmp_db = Path(tmp_db_str)

    try:
        src = db.get_conn()
        dst = sqlite3.connect(str(tmp_db))
        try:
            src.backup(dst)
            tables = [
                r[0]
                for r in dst.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            screen_count = dst.execute("SELECT COUNT(*) FROM screens").fetchone()[0] if "screens" in tables else 0
            media_count = dst.execute("SELECT COUNT(*) FROM media").fetchone()[0] if "media" in tables else 0
        finally:
            dst.close()
            src.close()

        manifest = {
            "created_at": now_iso,
            "ondeck_version": "2.0.0",
            "schema_tables": tables,
            "screen_count": int(screen_count),
            "media_count": int(media_count),
            "includes_known_hosts": False,
        }

        kh_path: Optional[Path] = None
        if config.SSH_KNOWN_HOSTS:
            cand = Path(config.SSH_KNOWN_HOSTS)
            if cand.is_file():
                kh_path = cand
                manifest["includes_known_hosts"] = True

        def _populate_tar(tf: tarfile.TarFile) -> None:
            tf.add(str(tmp_db), arcname="ondeck.db")
            if kh_path is not None:
                tf.add(str(kh_path), arcname="ssh_known_hosts")
            mbytes = json.dumps(manifest, indent=2).encode("utf-8")
            ti = tarfile.TarInfo(name="manifest.json")
            ti.size = len(mbytes)
            ti.mtime = int(datetime.now(timezone.utc).timestamp())
            tf.addfile(ti, io.BytesIO(mbytes))

        if dest_path is not None:
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_tar = dest_path.with_suffix(dest_path.suffix + ".tmp")
            with tarfile.open(str(tmp_tar), mode="w:gz") as tf:
                _populate_tar(tf)
            os.chmod(tmp_tar, 0o600)
            os.replace(tmp_tar, dest_path)
            return dest_path

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            _populate_tar(tf)
        return buf.getvalue()
    finally:
        try:
            tmp_db.unlink(missing_ok=True)
        except Exception:
            pass


def save_snapshot(retain: int = 14) -> Dict[str, Any]:
    """Write a timestamped snapshot into DATA_DIR/backups and prune old files beyond `retain`."""
    d = backups_dir()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"ondeck-backup-{stamp}.tar.gz"
    dest = d / filename
    if dest.exists():
        import secrets
        filename = f"ondeck-backup-{stamp}-{secrets.token_hex(2)}.tar.gz"
        dest = d / filename

    create_backup_archive(dest_path=dest)
    prune_snapshots(retain=retain)
    st = dest.stat()
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = db.get_conn()
    try:
        save_backup_settings(conn, {"last_run": now_iso})
        conn.commit()
    finally:
        conn.close()
    return {
        "filename": filename,
        "bytes": st.st_size,
        "created_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
    }


def prune_snapshots(retain: int = 14) -> int:
    d = backups_dir()
    keep = max(1, min(90, int(retain)))
    snaps = sorted(
        (p for p in d.iterdir() if p.is_file() and _SAFE_BACKUP_RE.match(p.name)),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = 0
    for p in snaps[keep:]:
        try:
            p.unlink()
            removed += 1
        except Exception:
            pass
    return removed


def list_snapshots() -> List[Dict[str, Any]]:
    d = backups_dir()
    out: List[Dict[str, Any]] = []
    for p in d.iterdir():
        if not p.is_file() or not _SAFE_BACKUP_RE.match(p.name):
            continue
        st = p.stat()
        out.append({
            "filename": p.name,
            "bytes": st.st_size,
            "created_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
        })
    out.sort(key=lambda x: x["created_at"], reverse=True)
    return out


def get_snapshot_path(filename: str) -> Path:
    name = str(filename or "").strip()
    if not _SAFE_BACKUP_RE.match(name):
        raise ValueError("Invalid backup filename")
    root = backups_dir().resolve()
    cand = (root / name).resolve()
    if root not in cand.parents or not cand.is_file():
        raise FileNotFoundError(f"Backup snapshot not found: {name}")
    return cand
