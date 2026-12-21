"""Schedule, dayparting, media validity, and emergency alert resolution engine."""

import sqlite3
from datetime import datetime, time
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from . import config, db

TZ = ZoneInfo(config.TIMEZONE)


def parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    txt = str(val).strip()
    if txt.endswith("PST"):
        txt = txt[:-3] + "-08:00"
    elif txt.endswith("PDT"):
        txt = txt[:-3] + "-07:00"
    elif txt.endswith("UTC"):
        txt = txt[:-3] + "+00:00"
    elif txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt.astimezone(TZ)
    except ValueError:
        return None


def _parse_hhmm(val: str) -> time:
    parts = [int(p) for p in val.strip().split(":")]
    h = parts[0]
    m = parts[1] if len(parts) > 1 else 0
    s = parts[2] if len(parts) > 2 else 0
    return time(hour=h, minute=m, second=s)


def is_media_active(media_obj: Dict[str, Any], local_now: datetime) -> bool:
    """Check valid_after, valid_before, and valid_slots (days_of_week + local time)."""
    va = parse_dt(media_obj.get("valid_after"))
    if va and local_now < va:
        return False
    vb = parse_dt(media_obj.get("valid_before"))
    if vb and local_now > vb:
        return False

    slots = media_obj.get("valid_slots")
    if not slots:
        return True

    # Yodeck days_of_week is a 7-char bitstring starting Monday=0..Sunday=6.
    weekday_idx = local_now.weekday()
    cur_t = local_now.time()
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        dow = str(slot.get("days_of_week") or "1111111")
        if len(dow) >= 7 and dow[weekday_idx] != "1":
            continue
        st = _parse_hhmm(slot.get("start") or "00:00:00")
        en = _parse_hhmm(slot.get("end") or "23:59:59")
        if st <= en:
            if st <= cur_t <= en:
                return True
        else:
            # Overnight wrap window
            if cur_t >= st or cur_t <= en:
                return True
    return False


def get_active_alerts(conn: sqlite3.Connection, now_dt: datetime) -> List[Dict[str, Any]]:
    """Return active non-expired emergency alerts; auto-expire stale rows."""
    rows = conn.execute("SELECT * FROM emergency_alerts WHERE active = 1").fetchall()
    active = []
    expired_ids = []
    for r in rows:
        a = db.row_to_alert(r)
        end_dt = parse_dt(a.get("end_time"))
        if end_dt and now_dt >= end_dt:
            expired_ids.append(a["id"])
        else:
            active.append(a)
    if expired_ids:
        for aid in expired_ids:
            conn.execute(
                "UPDATE emergency_alerts SET active = 0, active_group_id = NULL, start_time = NULL, end_time = NULL WHERE id = ?",
                (aid,),
            )
        conn.commit()
    return active


def alert_targets_screen(conn: sqlite3.Connection, alert: Dict[str, Any], screen: Dict[str, Any]) -> bool:
    sid = str(screen["id"])
    ysid = str(screen["yodeck_screen_id"]) if screen.get("yodeck_screen_id") is not None else None
    target_ids = {str(x) for x in (alert.get("target_screen_ids") or [])}
    if sid in target_ids or (ysid and ysid in target_ids):
        return True
    gid = alert.get("active_group_id") or alert.get("target_group_id")
    if gid is not None:
        members = {str(x) for x in db.get_group_screen_ids(conn, int(gid))}
        if sid in members or (ysid and ysid in members):
            return True
    return False


def _rule_matches_now(rule: Dict[str, Any], local_now: datetime) -> bool:
    if not rule.get("enabled", True):
        return False
    rtype = rule.get("rule_type")
    if rtype == "once":
        st = parse_dt(rule.get("start_at"))
        en = parse_dt(rule.get("end_at"))
        if not st:
            return False
        if local_now < st:
            return False
        if en and local_now >= en:
            return False
        return True
    if rtype == "weekly":
        days = rule.get("days_of_week") or []
        if local_now.weekday() not in days:
            return False
        st = _parse_hhmm(rule.get("start_time") or "00:00")
        en = _parse_hhmm(rule.get("end_time") or "23:59")
        cur_t = local_now.time()
        if st <= en:
            return st <= cur_t < en
        return cur_t >= st or cur_t < en
    return False


def resolve_screen_state(
    conn: sqlite3.Connection,
    screen_ref: str,
    now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """
    Resolve the exact playback manifest for a screen at `now` (America/Los_Angeles).
    Precedence:
      1. Active non-expired emergency alert targeting this screen or its group
      2. Highest-priority active schedule rule (`once` beats `weekly` at equal priority)
      3. Screen `default_show_id`
    """
    screen = db.find_screen(conn, screen_ref)
    if not screen:
        return None

    local_now = now.astimezone(TZ) if now else datetime.now(TZ)
    if now and now.tzinfo is None:
        local_now = now.replace(tzinfo=TZ)

    base = {
        "screen": {
            "id": screen["id"],
            "yodeck_screen_id": screen["yodeck_screen_id"],
            "name": screen["name"],
            "ip": screen["ip"],
            "resolution": screen["resolution"],
            "orientation": screen["orientation"],
            "player_mode": screen["player_mode"],
        },
        "generated_at": local_now.isoformat(),
        "timezone": config.TIMEZONE,
        "poll_interval_sec": 30,
    }

    # 1. Check emergency alerts
    alerts = get_active_alerts(conn, local_now)
    for alert in sorted(alerts, key=lambda a: a.get("start_time") or "", reverse=True):
        if alert_targets_screen(conn, alert, screen):
            overrides = alert.get("screen_url_overrides") or {}
            sid = str(screen["id"])
            ysid = str(screen["yodeck_screen_id"]) if screen.get("yodeck_screen_id") is not None else ""
            target_url = overrides.get(sid) or overrides.get(ysid) or alert["default_url"]
            base.update({
                "mode": "alert",
                "alert": {
                    "id": alert["id"],
                    "name": alert["name"],
                    "headline": alert["headline"],
                    "url": target_url,
                    "start_time": alert["start_time"],
                    "end_time": alert["end_time"],
                    "enter_transition": {
                        "type": alert.get("enter_transition_type") or "fade",
                        "duration_ms": int(alert.get("enter_transition_ms") if alert.get("enter_transition_ms") is not None else 600),
                    },
                    "exit_transition": {
                        "type": alert.get("exit_transition_type") or "fade",
                        "duration_ms": int(alert.get("exit_transition_ms") if alert.get("exit_transition_ms") is not None else 600),
                    },
                },
                "show": None,
                "regions": [{
                    "kind": "url",
                    "left": 0, "top": 0, "width": 0, "height": 0, "zindex": 100,
                    "url": target_url,
                    "fit": "fit",
                    "transparent": False,
                }],
                "assets": [],
            })
            return base

    # 2. Check schedule rules
    rule_rows = conn.execute(
        "SELECT * FROM schedule_rules WHERE screen_id = ? AND enabled = 1",
        (screen["id"],),
    ).fetchall()
    matching_rules = [db.row_to_schedule(r) for r in rule_rows if _rule_matches_now(db.row_to_schedule(r), local_now)]
    active_rule = None
    if matching_rules:
        matching_rules.sort(key=lambda r: (r["priority"], 1 if r["rule_type"] == "once" else 0, r["id"]), reverse=True)
        active_rule = matching_rules[0]
        show_id = active_rule["show_id"]
    else:
        show_id = screen.get("default_show_id")

    if not show_id:
        base.update({
            "mode": "idle",
            "alert": None,
            "active_rule": None,
            "show": None,
            "regions": [],
            "assets": [],
        })
        return base

    show_row = conn.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone()
    if not show_row:
        base.update({"mode": "idle", "alert": None, "active_rule": active_rule, "show": None, "regions": [], "assets": []})
        return base

    show = db.row_to_show(show_row)
    all_media = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
    all_playlists = {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}

    resolved_regions = []
    assets_by_id = {}

    for reg in show["regions"]:
        if reg.get("kind") == "html":
            resolved_regions.append(dict(reg))
            continue

        pl_id = reg.get("playlist_id")
        pl = all_playlists.get(pl_id)
        if not pl:
            continue

        resolved_items = []
        for it in sorted(pl.get("items") or [], key=lambda x: x.get("order", 0)):
            mid = it.get("media_id")
            mobj = all_media.get(mid)
            if not mobj:
                continue
            if not is_media_active(mobj, local_now):
                continue

            item_dict = {
                "media_id": mobj["id"],
                "name": mobj["name"],
                "type": mobj["type"],
                "duration": it.get("duration", -1),
                "url": mobj["url"] if mobj["type"] == "url" else f"/media/{mobj['id']}",
                "local_path": mobj.get("local_path"),
                "sha256": mobj.get("sha256"),
                "bytes": mobj.get("bytes"),
            }
            resolved_items.append(item_dict)
            if mobj["type"] in ("video", "image") and mobj.get("local_path"):
                assets_by_id[mobj["id"]] = {
                    "media_id": mobj["id"],
                    "file_id": mobj.get("file_id"),
                    "type": mobj["type"],
                    "local_path": mobj["local_path"],
                    "url": f"/media/{mobj['id']}",
                    "sha256": mobj.get("sha256"),
                    "bytes": mobj.get("bytes"),
                }

        resolved_regions.append({
            "kind": "playlist",
            "playlist_id": pl["id"],
            "playlist_name": pl["name"],
            "shuffle": pl["shuffle"],
            "left": reg.get("left", 0),
            "top": reg.get("top", 0),
            "width": reg.get("width", 0),
            "height": reg.get("height", 0),
            "zindex": reg.get("zindex", 0),
            "transparent": reg.get("transparent", False),
            "fit": reg.get("fit", "fit"),
            "mute": reg.get("mute", False),
            "gapless": reg.get("gapless", True),
            "transition": {
                "type": pl.get("transition_type") or "fade",
                "duration_ms": int(pl.get("transition_duration_ms") if pl.get("transition_duration_ms") is not None else 500),
            },
            "items": resolved_items,
        })

    base.update({
        "mode": "show",
        "alert": None,
        "active_rule": {
            "id": active_rule["id"],
            "name": active_rule["name"],
            "rule_type": active_rule["rule_type"],
        } if active_rule else None,
        "show": {
            "id": show["id"],
            "name": show["name"],
            "canvas_width": show["canvas_width"],
            "canvas_height": show["canvas_height"],
            "background_color": show.get("background_color") or "#000000",
        },
        "regions": resolved_regions,
        "assets": list(assets_by_id.values()),
    })
    return base
