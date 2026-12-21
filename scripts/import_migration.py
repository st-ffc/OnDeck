#!/usr/bin/env python3
"""Idempotently seed data/ondeck.db from migration/catalog.json."""

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from server import config, db  # noqa: E402

CATALOG_PATH = ROOT_DIR / "migration" / "catalog.json"


def import_catalog(
    catalog_path: Path = CATALOG_PATH,
    db_path: Path = config.DB_PATH,
    replace_schedules: bool = False,
) -> dict:
    if not catalog_path.exists():
        raise FileNotFoundError(f"Catalog file not found: {catalog_path}")

    catalog = json.loads(catalog_path.read_text())
    db.init_db(db_path)
    conn = db.get_conn(db_path)
    try:
        # Groups (preserve existing records on conflict)
        for g in catalog.get("screen_groups", []):
            key = str(g.get("key") or g["name"].lower().replace(" ", "_"))
            conn.execute(
                """INSERT INTO screen_groups (key, id, name, description, screen_ids_json)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET
                       name = excluded.name,
                       description = excluded.description,
                       screen_ids_json = excluded.screen_ids_json""",
                (key, int(g["id"]), g["name"], g.get("description", ""), json.dumps(g.get("screen_ids", []))),
            )

        # Media
        for m in catalog.get("media", []):
            conn.execute(
                """INSERT INTO media
                   (id, type, name, file_id, local_path, url, width, height, duration,
                    valid_after, valid_before, valid_slots_json, sha256, bytes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                       type = excluded.type,
                       name = excluded.name,
                       file_id = COALESCE(excluded.file_id, media.file_id),
                       local_path = COALESCE(excluded.local_path, media.local_path),
                       url = COALESCE(excluded.url, media.url),
                       width = COALESCE(excluded.width, media.width),
                       height = COALESCE(excluded.height, media.height),
                       duration = COALESCE(excluded.duration, media.duration),
                       valid_after = COALESCE(excluded.valid_after, media.valid_after),
                       valid_before = COALESCE(excluded.valid_before, media.valid_before),
                       valid_slots_json = COALESCE(excluded.valid_slots_json, media.valid_slots_json),
                       sha256 = COALESCE(excluded.sha256, media.sha256),
                       bytes = COALESCE(excluded.bytes, media.bytes)""",
                (
                    m["id"], m["type"], m["name"], m.get("file_id"), m.get("local_path"),
                    m.get("url"), m.get("width"), m.get("height"), m.get("duration"),
                    m.get("valid_after"), m.get("valid_before"),
                    json.dumps(m["valid_slots"]) if m.get("valid_slots") else None,
                    m.get("sha256"), m.get("bytes"),
                ),
            )

        # Playlists (preserve transition settings on existing rows)
        for p in catalog.get("playlists", []):
            conn.execute(
                """INSERT INTO playlists (id, name, shuffle, type, items_json)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                       name = excluded.name,
                       shuffle = excluded.shuffle,
                       type = excluded.type,
                       items_json = excluded.items_json""",
                (p["id"], p["name"], 1 if p.get("shuffle") else 0, p.get("type", "mixed"), json.dumps(p.get("items", []))),
            )

        # Shows (preserve background_color on existing rows)
        for sh in catalog.get("shows", []):
            conn.execute(
                """INSERT INTO shows (id, name, canvas_width, canvas_height, regions_json)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                       name = excluded.name,
                       canvas_width = excluded.canvas_width,
                       canvas_height = excluded.canvas_height,
                       regions_json = excluded.regions_json""",
                (sh["id"], sh["name"], sh.get("canvas_width"), sh.get("canvas_height"), json.dumps(sh.get("regions", []))),
            )

        # Screens (preserve live status, player_mode, audio, network, and rotation settings)
        for s in catalog.get("screens", []):
            conn.execute(
                """INSERT INTO screens
                   (id, yodeck_screen_id, name, ip, tags_json, groups_json, resolution, orientation,
                    default_show_id, online_at_export, player_mode, status, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'offline', ?)
                   ON CONFLICT(id) DO UPDATE SET
                       yodeck_screen_id = COALESCE(excluded.yodeck_screen_id, screens.yodeck_screen_id),
                       name = excluded.name,
                       ip = COALESCE(screens.ip, excluded.ip),
                       tags_json = excluded.tags_json,
                       groups_json = excluded.groups_json,
                       resolution = excluded.resolution,
                       orientation = excluded.orientation,
                       default_show_id = COALESCE(screens.default_show_id, excluded.default_show_id),
                       online_at_export = excluded.online_at_export""",
                (
                    s["id"], s.get("yodeck_screen_id"), s["name"], s.get("ip"),
                    json.dumps(s.get("tags", [])), json.dumps(s.get("groups", [])),
                    s.get("resolution", "1920x1080"), s.get("orientation", "landscape"),
                    s.get("default_show_id"), 1 if s.get("online_at_export") else 0,
                    s.get("player_mode", "yodeck"), s.get("last_seen"),
                ),
            )

        # Schedule rules (only wipe if replace_schedules=True; otherwise skip exact duplicates)
        if replace_schedules:
            conn.execute("DELETE FROM schedule_rules")
        for r in catalog.get("schedule_rules", []):
            dow_json = json.dumps(r["days_of_week"]) if r.get("days_of_week") is not None else None
            if not replace_schedules:
                dup = conn.execute(
                    """SELECT 1 FROM schedule_rules
                       WHERE screen_id = ? AND name = ? AND rule_type = ? AND show_id = ?
                         AND COALESCE(start_time,'') = COALESCE(?,'')
                         AND COALESCE(start_at,'') = COALESCE(?,'')""",
                    (r["screen_id"], r["name"], r["rule_type"], r["show_id"], r.get("start_time"), r.get("start_at")),
                ).fetchone()
                if dup:
                    continue
            conn.execute(
                """INSERT INTO schedule_rules
                   (screen_id, name, rule_type, days_of_week_json, start_time, end_time,
                    start_at, end_at, show_id, priority, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    r["screen_id"], r["name"], r["rule_type"], dow_json,
                    r.get("start_time"), r.get("end_time"),
                    r.get("start_at"), r.get("end_at"),
                    r["show_id"], int(r.get("priority", 10)),
                ),
            )

        # Emergency alerts (preserve active state & transition settings)
        for a in catalog.get("emergency_alerts", []):
            conn.execute(
                """INSERT INTO emergency_alerts
                   (id, name, headline, target_type, target_group_id, target_screen_ids_json,
                    default_url, screen_url_overrides_json, default_duration, active)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                   ON CONFLICT(id) DO UPDATE SET
                       name = excluded.name,
                       headline = excluded.headline,
                       target_type = excluded.target_type,
                       target_group_id = excluded.target_group_id,
                       target_screen_ids_json = excluded.target_screen_ids_json,
                       default_url = excluded.default_url,
                       screen_url_overrides_json = excluded.screen_url_overrides_json,
                       default_duration = excluded.default_duration""",
                (
                    int(a["id"]), a["name"], a["headline"], a["target_type"],
                    a.get("target_group_id"), json.dumps(a.get("target_screen_ids", [])),
                    a["default_url"], json.dumps(a.get("screen_url_overrides", {})),
                    int(a.get("default_duration", 14400)),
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
