#!/usr/bin/env python3
"""Idempotently seed data/signage.db from migration/catalog.json."""

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from server import config, db  # noqa: E402

CATALOG_PATH = ROOT_DIR / "migration" / "catalog.json"


def import_catalog(catalog_path: Path = CATALOG_PATH, db_path: Path = config.DB_PATH) -> dict:
    if not catalog_path.exists():
        raise FileNotFoundError(f"Catalog file not found: {catalog_path}")

    catalog = json.loads(catalog_path.read_text())
    db.init_db(db_path)
    conn = db.get_conn(db_path)
    try:
        # Groups
        for g in catalog.get("screen_groups", []):
            key = g["name"].lower().replace(" ", "_")
            if g["id"] == 1848:
                key = "1848"
            conn.execute(
                """INSERT OR REPLACE INTO screen_groups (key, id, name, description, screen_ids_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (key, int(g["id"]), g["name"], g.get("description", ""), json.dumps(g.get("screen_ids", []))),
            )

        # Media
        for m in catalog.get("media", []):
            conn.execute(
                """INSERT OR REPLACE INTO media
                   (id, type, name, file_id, local_path, url, width, height, duration,
                    valid_after, valid_before, valid_slots_json, sha256, bytes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    m["id"], m["type"], m["name"], m.get("file_id"), m.get("local_path"),
                    m.get("url"), m.get("width"), m.get("height"), m.get("duration"),
                    m.get("valid_after"), m.get("valid_before"),
                    json.dumps(m["valid_slots"]) if m.get("valid_slots") else None,
                    m.get("sha256"), m.get("bytes"),
                ),
            )

        # Playlists
        for p in catalog.get("playlists", []):
            conn.execute(
                """INSERT OR REPLACE INTO playlists (id, name, shuffle, type, items_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (p["id"], p["name"], 1 if p.get("shuffle") else 0, p.get("type", "mixed"), json.dumps(p.get("items", []))),
            )

        # Shows
        for sh in catalog.get("shows", []):
            conn.execute(
                """INSERT OR REPLACE INTO shows (id, name, canvas_width, canvas_height, regions_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (sh["id"], sh["name"], sh.get("canvas_width"), sh.get("canvas_height"), json.dumps(sh.get("regions", []))),
            )

        # Screens (preserve live status/player_mode if already present)
        for s in catalog.get("screens", []):
            existing = conn.execute("SELECT status, last_seen, player_mode FROM screens WHERE id = ?", (s["id"],)).fetchone()
            status = existing["status"] if existing else "offline"
            last_seen = existing["last_seen"] if existing else s.get("last_seen")
            pmode = existing["player_mode"] if existing else s.get("player_mode", "yodeck")
            conn.execute(
                """INSERT OR REPLACE INTO screens
                   (id, yodeck_screen_id, name, ip, tags_json, groups_json, resolution, orientation,
                    default_show_id, online_at_export, player_mode, status, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    s["id"], s.get("yodeck_screen_id"), s["name"], s.get("ip"),
                    json.dumps(s.get("tags", [])), json.dumps(s.get("groups", [])),
                    s.get("resolution", "1920x1080"), s.get("orientation", "landscape"),
                    s.get("default_show_id"), 1 if s.get("online_at_export") else 0,
                    pmode, status, last_seen,
                ),
            )

        # Schedule rules (replace cleanly on import to keep idempotent)
        conn.execute("DELETE FROM schedule_rules")
        for r in catalog.get("schedule_rules", []):
            conn.execute(
                """INSERT INTO schedule_rules
                   (screen_id, name, rule_type, days_of_week_json, start_time, end_time,
                    start_at, end_at, show_id, priority, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    r["screen_id"], r["name"], r["rule_type"],
                    json.dumps(r["days_of_week"]) if r.get("days_of_week") is not None else None,
                    r.get("start_time"), r.get("end_time"),
                    r.get("start_at"), r.get("end_at"),
                    r["show_id"], int(r.get("priority", 10)),
                ),
            )

        # Emergency alerts (preserve active state if already active)
        for a in catalog.get("emergency_alerts", []):
            existing = conn.execute(
                "SELECT active, active_group_id, start_time, end_time FROM emergency_alerts WHERE id = ?",
                (int(a["id"]),),
            ).fetchone()
            conn.execute(
                """INSERT OR REPLACE INTO emergency_alerts
                   (id, name, headline, target_type, target_group_id, target_screen_ids_json,
                    default_url, screen_url_overrides_json, default_duration,
                    active, active_group_id, start_time, end_time)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    int(a["id"]), a["name"], a["headline"], a["target_type"],
                    a.get("target_group_id"), json.dumps(a.get("target_screen_ids", [])),
                    a["default_url"], json.dumps(a.get("screen_url_overrides", {})),
                    int(a.get("default_duration", 14400)),
                    existing["active"] if existing else 0,
                    existing["active_group_id"] if existing else None,
                    existing["start_time"] if existing else None,
                    existing["end_time"] if existing else None,
                ),
            )

        conn.commit()
        counts = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("screens", "screen_groups", "playlists", "shows", "schedule_rules", "media", "emergency_alerts")
        }
        return counts
    finally:
        conn.close()


if __name__ == "__main__":
    c = import_catalog()
    print(f"Imported catalog into {config.DB_PATH}: {json.dumps(c)}")
