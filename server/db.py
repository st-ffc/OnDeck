"""SQLite (WAL mode) persistence layer for the signage server."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS screen_groups (
    key TEXT PRIMARY KEY,
    id INTEGER UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    screen_ids_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS media (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,              -- video | image | url
    name TEXT NOT NULL,
    file_id TEXT,
    local_path TEXT,
    url TEXT,
    width INTEGER,
    height INTEGER,
    duration REAL,
    valid_after TEXT,
    valid_before TEXT,
    valid_slots_json TEXT,           -- JSON list of {days_of_week: "1111111", start: "06:00:00", end: "11:00:00"}
    sha256 TEXT,
    bytes INTEGER,
    created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS playlists (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    shuffle INTEGER NOT NULL DEFAULT 0,
    type TEXT NOT NULL DEFAULT 'mixed',
    items_json TEXT NOT NULL DEFAULT '[]'  -- [{order, media_id, type, duration}]
);

CREATE TABLE IF NOT EXISTS shows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    canvas_width INTEGER,
    canvas_height INTEGER,
    regions_json TEXT NOT NULL DEFAULT '[]' -- [{kind: 'playlist'|'html', ...}]
);

CREATE TABLE IF NOT EXISTS screens (
    id TEXT PRIMARY KEY,
    yodeck_screen_id INTEGER,
    name TEXT NOT NULL,
    ip TEXT,
    tags_json TEXT NOT NULL DEFAULT '[]',
    groups_json TEXT NOT NULL DEFAULT '[]',
    resolution TEXT NOT NULL DEFAULT '1920x1080',
    orientation TEXT NOT NULL DEFAULT 'landscape',
    default_show_id TEXT,
    online_at_export INTEGER NOT NULL DEFAULT 1,
    player_mode TEXT NOT NULL DEFAULT 'yodeck', -- yodeck | selfhosted
    status TEXT NOT NULL DEFAULT 'offline',
    last_seen TEXT,
    last_pushed TEXT,
    current_playing TEXT,
    uptime INTEGER,
    agent_version TEXT
);

CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    filler_show_id TEXT,
    created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS schedule_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    screen_id TEXT NOT NULL,
    schedule_id TEXT,
    name TEXT NOT NULL,
    rule_type TEXT NOT NULL,         -- weekly | once
    days_of_week_json TEXT,          -- [0..6] where 0=Mon, 6=Sun (for weekly)
    start_time TEXT,                 -- HH:MM (for weekly)
    end_time TEXT,                   -- HH:MM (for weekly)
    start_at TEXT,                   -- ISO-8601 (for once)
    end_at TEXT,                     -- ISO-8601 (for once)
    skip_dates_json TEXT,            -- JSON list of YYYY-MM-DD exception dates (for weekly)
    show_id TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 10,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS emergency_alerts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    headline TEXT NOT NULL,
    target_type TEXT NOT NULL,       -- group | screens
    target_group_id INTEGER,
    target_screen_ids_json TEXT NOT NULL DEFAULT '[]',
    default_url TEXT NOT NULL,
    screen_url_overrides_json TEXT NOT NULL DEFAULT '{}',
    default_duration INTEGER NOT NULL DEFAULT 14400,
    active INTEGER NOT NULL DEFAULT 0,
    active_group_id INTEGER,
    start_time TEXT,
    end_time TEXT
);

CREATE TABLE IF NOT EXISTS kv_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    actor TEXT NOT NULL DEFAULT 'MIS Admin',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    details TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS revoked_sessions (
    jti TEXT PRIMARY KEY,
    exp INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS media_folders (
    name TEXT PRIMARY KEY,
    created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS screen_takeovers (
    id TEXT PRIMARY KEY,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    content_type TEXT NOT NULL,
    content_id TEXT,
    url TEXT,
    message_title TEXT,
    message_body TEXT,
    message_bg TEXT DEFAULT '#0f172a',
    message_fg TEXT DEFAULT '#ffffff',
    created_by TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_schedule_rules_screen ON schedule_rules(screen_id);
CREATE INDEX IF NOT EXISTS idx_screens_yodeck_id ON screens(yodeck_screen_id);
CREATE INDEX IF NOT EXISTS idx_screens_ip ON screens(ip);
CREATE INDEX IF NOT EXISTS idx_activity_created ON activity_log(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_takeovers_active ON screen_takeovers(active, expires_at);
"""


def get_conn(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA foreign_keys=OFF")
    return conn


def begin_immediate(conn: sqlite3.Connection) -> None:
    """Upgrade transaction cleanly to a write lock before reading under WAL."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


def is_recently_seen(last_seen_iso: Optional[str], timeout_sec: Optional[int] = None) -> bool:
    """Return True if last_seen_iso is within timeout_sec of now."""
    if not last_seen_iso:
        return False
    limit = int(timeout_sec if timeout_sec is not None else config.ONLINE_TIMEOUT_SEC)
    try:
        txt = str(last_seen_iso).strip()
        if txt.endswith("Z"):
            txt = txt[:-1] + "+00:00"
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds()
        return age <= limit
    except Exception:
        return False


def init_db(db_path: Optional[Path] = None) -> None:
    conn = get_conn(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA_SQL)
        # Safe idempotent additive column migrations for existing deployments
        existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(screens)").fetchall()}
        add_cols = [
            ("description", "TEXT DEFAULT ''"),
            ("rotation", "TEXT DEFAULT 'normal'"),
            ("sound_output", "TEXT DEFAULT 'muted'"),
            ("volume", "INTEGER DEFAULT 0"),
            ("muted", "INTEGER DEFAULT 1"),
            ("overscan_json", "TEXT DEFAULT '{}'"),
            ("network_config_json", "TEXT DEFAULT '{}'"),
            ("reported_ip", "TEXT"),
            ("device_token_hash", "TEXT"),
            ("telemetry_json", "TEXT DEFAULT '{}'"),
            ("telemetry_updated_at", "TEXT"),
            ("working_hours_json", "TEXT DEFAULT '{}'"),
            ("watchdog_allow_reboot", "INTEGER DEFAULT 0"),
        ]
        for col, col_def in add_cols:
            if col not in existing_cols:
                conn.execute(f"ALTER TABLE screens ADD COLUMN {col} {col_def}")

        # Idempotent backfill: portrait screens imported before the rotation column existed
        # defaulted to rotation='normal' (and some had orientation overwritten to 'landscape').
        conn.execute(
            """UPDATE screens
                  SET rotation = 'left',
                      orientation = 'portrait'
                WHERE (orientation = 'portrait' OR resolution IN ('1080x1920', '2160x3840', '720x1280'))
                  AND COALESCE(NULLIF(rotation, ''), 'normal') = 'normal'"""
        )

        pl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()}
        for col, col_def in [
            ("transition_type", "TEXT NOT NULL DEFAULT 'fade'"),
            ("transition_duration_ms", "INTEGER NOT NULL DEFAULT 500"),
        ]:
            if col not in pl_cols:
                conn.execute(f"ALTER TABLE playlists ADD COLUMN {col} {col_def}")

        al_cols = {r["name"] for r in conn.execute("PRAGMA table_info(emergency_alerts)").fetchall()}
        for col, col_def in [
            ("enter_transition_type", "TEXT NOT NULL DEFAULT 'fade'"),
            ("enter_transition_ms", "INTEGER NOT NULL DEFAULT 600"),
            ("exit_transition_type", "TEXT NOT NULL DEFAULT 'fade'"),
            ("exit_transition_ms", "INTEGER NOT NULL DEFAULT 600"),
        ]:
            if col not in al_cols:
                conn.execute(f"ALTER TABLE emergency_alerts ADD COLUMN {col} {col_def}")

        sh_cols = {r["name"] for r in conn.execute("PRAGMA table_info(shows)").fetchall()}
        if "background_color" not in sh_cols:
            conn.execute("ALTER TABLE shows ADD COLUMN background_color TEXT DEFAULT '#000000'")

        sr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(schedule_rules)").fetchall()}
        if "schedule_id" not in sr_cols:
            conn.execute("ALTER TABLE schedule_rules ADD COLUMN schedule_id TEXT")
        if "skip_dates_json" not in sr_cols:
            conn.execute("ALTER TABLE schedule_rules ADD COLUMN skip_dates_json TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_schedule_rules_sched ON schedule_rules(schedule_id)")

        grp_cols = {r["name"] for r in conn.execute("PRAGMA table_info(screen_groups)").fetchall()}
        if "working_hours_json" not in grp_cols:
            conn.execute("ALTER TABLE screen_groups ADD COLUMN working_hours_json TEXT DEFAULT '{}'")

        med_cols = {r["name"] for r in conn.execute("PRAGMA table_info(media)").fetchall()}
        if "folder" not in med_cols:
            conn.execute("ALTER TABLE media ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
        if "tags_json" not in med_cols:
            conn.execute("ALTER TABLE media ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
        conn.commit()
    finally:
        conn.close()


def _loads(val: Optional[str], default: Any) -> Any:
    if not val:
        return default
    try:
        return json.loads(val)
    except Exception:
        return default


def row_to_screen(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "yodeck_screen_id": row["yodeck_screen_id"],
        "name": row["name"],
        "ip": row["ip"],
        "reported_ip": row["reported_ip"] if "reported_ip" in keys else None,
        "description": (row["description"] or "") if "description" in keys else "",
        "tags": _loads(row["tags_json"], []),
        "groups": _loads(row["groups_json"], []),
        "resolution": row["resolution"],
        "orientation": row["orientation"],
        "rotation": (row["rotation"] or "normal") if "rotation" in keys else "normal",
        "sound_output": (row["sound_output"] or "muted") if "sound_output" in keys else "muted",
        "volume": int(row["volume"]) if ("volume" in keys and row["volume"] is not None) else 0,
        "muted": bool(row["muted"]) if ("muted" in keys and row["muted"] is not None) else True,
        "overscan": _loads(row["overscan_json"], {}) if "overscan_json" in keys else {},
        "network_config": _loads(row["network_config_json"], {}) if "network_config_json" in keys else {},
        "default_show_id": row["default_show_id"],
        "online_at_export": bool(row["online_at_export"]),
        "player_mode": row["player_mode"],
        "status": row["status"],
        "last_seen": row["last_seen"],
        "last_pushed": row["last_pushed"],
        "current_playing": row["current_playing"],
        "uptime": row["uptime"],
        "agent_version": row["agent_version"],
        "telemetry": _loads(row["telemetry_json"], {}) if "telemetry_json" in keys else {},
        "telemetry_updated_at": row["telemetry_updated_at"] if "telemetry_updated_at" in keys else None,
        "working_hours": _loads(row["working_hours_json"], {}) if "working_hours_json" in keys else {},
        "watchdog_allow_reboot": bool(row["watchdog_allow_reboot"]) if ("watchdog_allow_reboot" in keys and row["watchdog_allow_reboot"] is not None) else False,
    }


def row_to_group(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "key": row["key"],
        "id": row["id"],
        "name": row["name"],
        "description": row["description"] or "",
        "screen_ids": _loads(row["screen_ids_json"], []),
        "working_hours": _loads(row["working_hours_json"], {}) if "working_hours_json" in keys else {},
    }


def row_to_media(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "type": row["type"],
        "name": row["name"],
        "file_id": row["file_id"],
        "local_path": row["local_path"],
        "url": row["url"],
        "width": row["width"],
        "height": row["height"],
        "duration": row["duration"],
        "valid_after": row["valid_after"],
        "valid_before": row["valid_before"],
        "valid_slots": _loads(row["valid_slots_json"], None),
        "sha256": row["sha256"],
        "bytes": row["bytes"],
        "folder": (row["folder"] or "") if "folder" in keys else "",
        "tags": _loads(row["tags_json"], []) if "tags_json" in keys else [],
        "created_at": row["created_at"],
    }


def row_to_takeover(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "content_type": row["content_type"],
        "content_id": row["content_id"],
        "url": row["url"],
        "message_title": row["message_title"] or "",
        "message_body": row["message_body"] or "",
        "message_bg": row["message_bg"] or "#0f172a",
        "message_fg": row["message_fg"] or "#ffffff",
        "created_by": row["created_by"] or "",
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "active": bool(row["active"]),
    }


def row_to_playlist(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "name": row["name"],
        "shuffle": bool(row["shuffle"]),
        "type": row["type"],
        "transition_type": (row["transition_type"] or "fade") if "transition_type" in keys else "fade",
        "transition_duration_ms": int(row["transition_duration_ms"]) if ("transition_duration_ms" in keys and row["transition_duration_ms"] is not None) else 500,
        "items": _loads(row["items_json"], []),
    }


def row_to_show(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "name": row["name"],
        "canvas_width": row["canvas_width"],
        "canvas_height": row["canvas_height"],
        "background_color": (row["background_color"] or "#000000") if "background_color" in keys else "#000000",
        "regions": _loads(row["regions_json"], []),
    }


def row_to_named_schedule(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "filler_show_id": row["filler_show_id"],
        "created_at": row["created_at"],
    }


def row_to_schedule(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "screen_id": row["screen_id"],
        "schedule_id": row["schedule_id"] if "schedule_id" in keys else None,
        "name": row["name"],
        "rule_type": row["rule_type"],
        "days_of_week": _loads(row["days_of_week_json"], None),
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "start_at": row["start_at"],
        "end_at": row["end_at"],
        "skip_dates": _loads(row["skip_dates_json"], []) if "skip_dates_json" in keys else [],
        "show_id": row["show_id"],
        "priority": row["priority"],
        "enabled": bool(row["enabled"]),
    }


def row_to_alert(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "name": row["name"],
        "headline": row["headline"],
        "target_type": row["target_type"],
        "target_group_id": row["target_group_id"],
        "target_screen_ids": _loads(row["target_screen_ids_json"], []),
        "default_url": row["default_url"],
        "screen_url_overrides": _loads(row["screen_url_overrides_json"], {}),
        "default_duration": row["default_duration"],
        "active": bool(row["active"]),
        "active_group_id": row["active_group_id"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "enter_transition_type": (row["enter_transition_type"] or "fade") if "enter_transition_type" in keys else "fade",
        "enter_transition_ms": int(row["enter_transition_ms"]) if ("enter_transition_ms" in keys and row["enter_transition_ms"] is not None) else 600,
        "exit_transition_type": (row["exit_transition_type"] or "fade") if "exit_transition_type" in keys else "fade",
        "exit_transition_ms": int(row["exit_transition_ms"]) if ("exit_transition_ms" in keys and row["exit_transition_ms"] is not None) else 600,
    }


def find_screen(conn: sqlite3.Connection, screen_ref: str) -> Optional[Dict[str, Any]]:
    """Lookup screen by primary id, yodeck_screen_id, or IP."""
    ref = str(screen_ref).strip()
    row = conn.execute("SELECT * FROM screens WHERE id = ?", (ref,)).fetchone()
    if not row and ref.isdigit():
        row = conn.execute("SELECT * FROM screens WHERE yodeck_screen_id = ?", (int(ref),)).fetchone()
    if not row:
        row = conn.execute("SELECT * FROM screens WHERE ip = ?", (ref,)).fetchone()
    return row_to_screen(row) if row else None


def get_group_screen_ids(conn: sqlite3.Connection, group_id: int) -> List[str]:
    row = conn.execute("SELECT screen_ids_json FROM screen_groups WHERE id = ?", (int(group_id),)).fetchone()
    return _loads(row["screen_ids_json"], []) if row else []


def list_all(conn: sqlite3.Connection, table: str, mapper) -> List[Dict[str, Any]]:
    rows = conn.execute(f"SELECT * FROM {table}").fetchall()
    return [mapper(r) for r in rows]


def get_pending_changes(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM kv_state WHERE key = 'pending_changes'").fetchone()
    if not row:
        return 0
    try:
        return int(row["value"])
    except (TypeError, ValueError):
        return 0


def bump_pending_changes(conn: sqlite3.Connection, delta: int = 1) -> int:
    conn.execute(
        """INSERT INTO kv_state (key, value) VALUES ('pending_changes', ?)
           ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + ? AS TEXT)""",
        (str(int(delta)), int(delta)),
    )
    return get_pending_changes(conn)


def reset_pending_changes(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT OR REPLACE INTO kv_state (key, value) VALUES ('pending_changes', '0')")


def get_kv_json(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM kv_state WHERE key = ?", (str(key),)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return default


def set_kv_json(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO kv_state (key, value) VALUES (?, ?)",
        (str(key), json.dumps(value)),
    )


def log_activity(
    conn: sqlite3.Connection,
    action: str,
    entity_type: str,
    entity_name: str,
    details: str = "",
    actor: str = "MIS Admin",
) -> None:
    conn.execute(
        """INSERT INTO activity_log (actor, action, entity_type, entity_name, details)
           VALUES (?, ?, ?, ?, ?)""",
        (actor, action, entity_type, entity_name, details or ""),
    )


def list_activities(conn: sqlite3.Connection, limit: int = 50) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, created_at, actor, action, entity_type, entity_name, details FROM activity_log ORDER BY id DESC LIMIT ?",
        (max(1, min(int(limit), 500)),),
    ).fetchall()
    return [dict(r) for r in rows]
