"""Schedule, dayparting, media validity, and emergency alert resolution engine."""

import hashlib
import json
import sqlite3
from datetime import datetime, time, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from . import config, db, sanitize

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


def _parse_hhmm(val: str) -> Optional[time]:
    if not val or not isinstance(val, str):
        return None
    try:
        parts = [int(p) for p in val.strip().split(":")]
        h = parts[0]
        m = parts[1] if len(parts) > 1 else 0
        s = parts[2] if len(parts) > 2 else 0
        if h == 24 and m == 0 and s == 0:
            return time(hour=23, minute=59, second=59)
        return time(hour=h, minute=m, second=s)
    except (ValueError, IndexError):
        return None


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

    # days_of_week is a 7-char bitstring starting Monday=0..Sunday=6.
    today = local_now.weekday()
    yesterday = (today - 1) % 7
    cur_t = local_now.time()
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        dow = str(slot.get("days_of_week") or "1111111")
        st = _parse_hhmm(slot.get("start") or "00:00:00")
        en = _parse_hhmm(slot.get("end") or "23:59:59")
        if st is None or en is None:
            continue
        today_ok = len(dow) < 7 or dow[today] == "1"
        yest_ok = len(dow) < 7 or dow[yesterday] == "1"
        if st <= en:
            if today_ok and st <= cur_t <= en:
                return True
        else:
            # Overnight wrap window: started today >= st, or started yesterday and still <= en
            if (today_ok and cur_t >= st) or (yest_ok and cur_t <= en):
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


def alert_targets_screen(
    conn: sqlite3.Connection,
    alert: Dict[str, Any],
    screen: Dict[str, Any],
    group_members: Optional[Dict[int, set]] = None,
) -> bool:
    sid = str(screen["id"])
    ysid = str(screen["yodeck_screen_id"]) if screen.get("yodeck_screen_id") is not None else None
    target_ids = {str(x) for x in (alert.get("target_screen_ids") or [])}
    if sid in target_ids or (ysid and ysid in target_ids):
        return True
    gid = alert.get("active_group_id") if alert.get("active_group_id") is not None else alert.get("target_group_id")
    if gid is not None:
        gid_int = int(gid)
        if group_members is not None and gid_int in group_members:
            members = group_members[gid_int]
        else:
            members = {str(x) for x in db.get_group_screen_ids(conn, gid_int)}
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
        days = set(rule.get("days_of_week") or [])
        skip_dates = set(rule.get("skip_dates") or [])
        st = _parse_hhmm(rule.get("start_time") or "00:00")
        en = _parse_hhmm(rule.get("end_time") or "23:59")
        if st is None or en is None:
            return False
        cur_t = local_now.time()
        today = local_now.weekday()
        yesterday = (today - 1) % 7
        today_iso = local_now.date().isoformat()
        yesterday_iso = (local_now.date() - timedelta(days=1)).isoformat()
        if st <= en:
            return today in days and st <= cur_t < en and today_iso not in skip_dates
        return (
            (today in days and cur_t >= st and today_iso not in skip_dates)
            or (yesterday in days and cur_t < en and yesterday_iso not in skip_dates)
        )
    return False


def describe_content_target(
    target_id: Optional[str],
    shows: Dict[str, Dict[str, Any]],
    playlists: Dict[str, Dict[str, Any]],
    media: Dict[str, Dict[str, Any]],
    named_schedules: Optional[Dict[str, Dict[str, Any]]] = None,
) -> tuple[Optional[str], Optional[str]]:
    """Return (display_name, content_type) for a Schedule, Layout, Playlist, or Media ID."""
    if not target_id:
        return None, None
    if named_schedules and target_id in named_schedules:
        return named_schedules[target_id].get("name"), "schedule"
    sh = shows.get(target_id)
    if sh:
        return sh.get("name"), "layout"
    pl = playlists.get(target_id)
    if pl:
        return pl.get("name"), "playlist"
    mobj = media.get(target_id)
    if mobj:
        mtype = str(mobj.get("type") or "").lower()
        return mobj.get("name"), mtype if mtype in ("image", "video", "url") else "media"
    return None, None


def _resolve_playlist_items(
    items: List[Dict[str, Any]],
    all_media: Dict[str, Dict[str, Any]],
    local_now: datetime,
    assets_by_id: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    resolved_items: List[Dict[str, Any]] = []
    for it in sorted(items or [], key=lambda x: x.get("order", 0)):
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
    return resolved_items


def _compute_manifest_version(manifest: Dict[str, Any]) -> str:
    stable = {
        "mode": manifest.get("mode"),
        "alert": manifest.get("alert"),
        "show": manifest.get("show"),
        "regions": manifest.get("regions"),
    }
    raw = json.dumps(stable, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def resolve_screen_state(
    conn: sqlite3.Connection,
    screen_ref: str,
    now: Optional[datetime] = None,
    preloaded: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Resolve the exact playback manifest for a screen at `now` (configured timezone).
    Precedence:
      1. Active non-expired emergency alert targeting this screen or its group
      2. Highest-priority active schedule rule (`once` beats `weekly` at equal priority)
      3. Screen `default_show_id`
    """
    screen = None
    if preloaded and isinstance(screen_ref, str) and screen_ref in preloaded.get("screens_by_id", {}):
        screen = preloaded["screens_by_id"][screen_ref]
    if not screen:
        screen = db.find_screen(conn, screen_ref)
    if not screen:
        return None

    local_now = now.astimezone(TZ) if now else datetime.now(TZ)
    if now and now.tzinfo is None:
        local_now = now.replace(tzinfo=TZ)

    base: Dict[str, Any] = {
        "screen": {
            "id": screen["id"],
            "yodeck_screen_id": screen["yodeck_screen_id"],
            "name": screen["name"],
            "ip": screen["ip"] or screen.get("reported_ip"),
            "resolution": screen["resolution"],
            "orientation": screen["orientation"],
            "player_mode": screen["player_mode"],
        },
        "generated_at": local_now.isoformat(),
        "timezone": config.TIMEZONE,
        "poll_interval_sec": 30,
    }

    # 1. Check emergency alerts
    alerts = preloaded["alerts"] if (preloaded and "alerts" in preloaded) else get_active_alerts(conn, local_now)
    group_members = preloaded.get("group_members") if preloaded else None
    for alert in sorted(alerts, key=lambda a: a.get("start_time") or "", reverse=True):
        if alert_targets_screen(conn, alert, screen, group_members=group_members):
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
            base["manifest_version"] = _compute_manifest_version(base)
            return base

    # 2. Check schedule rules
    if preloaded and "rules_by_screen" in preloaded:
        rules_for_screen = preloaded["rules_by_screen"].get(screen["id"], [])
    else:
        rule_rows = conn.execute(
            "SELECT * FROM schedule_rules WHERE screen_id = ? AND enabled = 1 AND (schedule_id IS NULL OR schedule_id = '')",
            (screen["id"],),
        ).fetchall()
        rules_for_screen = [db.row_to_schedule(r) for r in rule_rows]

    matching_rules = [r for r in rules_for_screen if _rule_matches_now(r, local_now)]
    active_rule = None
    named_sched_meta = None
    if matching_rules:
        matching_rules.sort(key=lambda r: (r["priority"], 1 if r["rule_type"] == "once" else 0, r["id"]), reverse=True)
        active_rule = matching_rules[0]
        show_id = active_rule["show_id"]
    else:
        default_id = screen.get("default_show_id")
        named_sched = None
        if default_id:
            if preloaded and "named_schedules" in preloaded:
                named_sched = preloaded["named_schedules"].get(default_id)
            else:
                ns_row = conn.execute("SELECT * FROM schedules WHERE id = ?", (default_id,)).fetchone()
                named_sched = db.row_to_named_schedule(ns_row) if ns_row else None
        if named_sched:
            named_sched_meta = {"id": named_sched["id"], "name": named_sched["name"]}
            if preloaded and "rules_by_schedule" in preloaded:
                ns_rules = preloaded["rules_by_schedule"].get(named_sched["id"], [])
            else:
                ns_rows = conn.execute(
                    "SELECT * FROM schedule_rules WHERE schedule_id = ? AND enabled = 1",
                    (named_sched["id"],),
                ).fetchall()
                ns_rules = [db.row_to_schedule(r) for r in ns_rows]
            ns_matches = [r for r in ns_rules if _rule_matches_now(r, local_now)]
            if ns_matches:
                ns_matches.sort(key=lambda r: (r["priority"], 1 if r["rule_type"] == "once" else 0, r["id"]), reverse=True)
                active_rule = ns_matches[0]
                show_id = active_rule["show_id"]
            else:
                show_id = named_sched.get("filler_show_id")
        else:
            show_id = default_id

    if named_sched_meta:
        base["named_schedule"] = named_sched_meta

    if not show_id:
        base.update({
            "mode": "idle",
            "alert": None,
            "active_rule": None,
            "show": None,
            "regions": [],
            "assets": [],
        })
        base["manifest_version"] = _compute_manifest_version(base)
        return base

    all_media = preloaded["media"] if (preloaded and "media" in preloaded) else {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
    all_playlists = preloaded["playlists"] if (preloaded and "playlists" in preloaded) else {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}

    if preloaded and "shows" in preloaded:
        show = preloaded["shows"].get(show_id)
    else:
        show_row = conn.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone()
        show = db.row_to_show(show_row) if show_row else None

    if not show:
        assets_by_id: Dict[str, Dict[str, Any]] = {}
        pl = all_playlists.get(show_id)
        if pl:
            resolved_items = _resolve_playlist_items(pl.get("items") or [], all_media, local_now, assets_by_id)
            base.update({
                "mode": "show",
                "alert": None,
                "active_rule": {
                    "id": active_rule["id"],
                    "name": active_rule["name"],
                    "rule_type": active_rule["rule_type"],
                } if active_rule else None,
                "show": {
                    "id": pl["id"],
                    "name": pl["name"],
                    "canvas_width": 0,
                    "canvas_height": 0,
                    "background_color": "#000000",
                    "content_type": "playlist",
                },
                "regions": [{
                    "kind": "playlist",
                    "playlist_id": pl["id"],
                    "playlist_name": pl["name"],
                    "shuffle": bool(pl.get("shuffle")),
                    "left": 0,
                    "top": 0,
                    "width": 0,
                    "height": 0,
                    "zindex": 0,
                    "transparent": False,
                    "opacity": 1,
                    "fit": "fit",
                    "mute": False,
                    "gapless": True,
                    "transition": {
                        "type": pl.get("transition_type") or "fade",
                        "duration_ms": int(pl.get("transition_duration_ms") if pl.get("transition_duration_ms") is not None else 500),
                    },
                    "items": resolved_items,
                }],
                "assets": list(assets_by_id.values()),
            })
            base["manifest_version"] = _compute_manifest_version(base)
            return base

        mobj = all_media.get(show_id)
        if mobj and is_media_active(mobj, local_now):
            mtype = str(mobj.get("type") or "").lower()
            if mtype == "url":
                try:
                    safe_url = sanitize.validate_http_url(mobj.get("url"), allow_empty=False)
                except ValueError:
                    base.update({"mode": "idle", "alert": None, "active_rule": active_rule, "show": None, "regions": [], "assets": []})
                    base["manifest_version"] = _compute_manifest_version(base)
                    return base
                base.update({
                    "mode": "show",
                    "alert": None,
                    "active_rule": {
                        "id": active_rule["id"],
                        "name": active_rule["name"],
                        "rule_type": active_rule["rule_type"],
                    } if active_rule else None,
                    "show": {
                        "id": mobj["id"],
                        "name": mobj["name"],
                        "canvas_width": 0,
                        "canvas_height": 0,
                        "background_color": "#000000",
                        "content_type": "url",
                    },
                    "regions": [{
                        "kind": "url",
                        "url": safe_url,
                        "left": 0,
                        "top": 0,
                        "width": 0,
                        "height": 0,
                        "zindex": 0,
                        "transparent": False,
                        "opacity": 1,
                        "fit": "fit",
                    }],
                    "assets": [],
                })
                base["manifest_version"] = _compute_manifest_version(base)
                return base
            if mtype in ("image", "video"):
                resolved_items = _resolve_playlist_items(
                    [{"media_id": mobj["id"], "order": 0, "duration": -1}],
                    all_media,
                    local_now,
                    assets_by_id,
                )
                base.update({
                    "mode": "show",
                    "alert": None,
                    "active_rule": {
                        "id": active_rule["id"],
                        "name": active_rule["name"],
                        "rule_type": active_rule["rule_type"],
                    } if active_rule else None,
                    "show": {
                        "id": mobj["id"],
                        "name": mobj["name"],
                        "canvas_width": 0,
                        "canvas_height": 0,
                        "background_color": "#000000",
                        "content_type": mtype,
                    },
                    "regions": [{
                        "kind": "playlist",
                        "playlist_id": None,
                        "playlist_name": mobj["name"],
                        "shuffle": False,
                        "left": 0,
                        "top": 0,
                        "width": 0,
                        "height": 0,
                        "zindex": 0,
                        "transparent": False,
                        "opacity": 1,
                        "fit": "fit",
                        "mute": False,
                        "gapless": True,
                        "transition": {"type": "none", "duration_ms": 0},
                        "items": resolved_items,
                    }],
                    "assets": list(assets_by_id.values()),
                })
                base["manifest_version"] = _compute_manifest_version(base)
                return base

        base.update({"mode": "idle", "alert": None, "active_rule": active_rule, "show": None, "regions": [], "assets": []})
        base["manifest_version"] = _compute_manifest_version(base)
        return base

    resolved_regions = []
    assets_by_id = {}

    for reg in show["regions"]:
        kind = reg.get("kind")
        if kind == "html":
            resolved_regions.append(sanitize.sanitize_region(reg))
            continue

        if kind == "url":
            try:
                safe_url = sanitize.validate_http_url(reg.get("url"), allow_empty=False)
            except ValueError:
                continue
            resolved_regions.append({
                "kind": "url",
                "url": safe_url,
                "left": reg.get("left", 0),
                "top": reg.get("top", 0),
                "width": reg.get("width", 0),
                "height": reg.get("height", 0),
                "zindex": reg.get("zindex", 0),
                "transparent": bool(reg.get("transparent", False)),
                "opacity": reg.get("opacity", 1),
                "fit": reg.get("fit", "fit"),
            })
            continue

        pl_id = reg.get("playlist_id")
        pl = all_playlists.get(pl_id)
        if not pl:
            continue

        resolved_items = _resolve_playlist_items(pl.get("items") or [], all_media, local_now, assets_by_id)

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
            "opacity": reg.get("opacity", 1),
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
            "content_type": "layout",
        },
        "regions": resolved_regions,
        "assets": list(assets_by_id.values()),
    })
    base["manifest_version"] = _compute_manifest_version(base)
    return base
