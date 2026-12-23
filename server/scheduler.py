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


def is_playlist_item_active(item: Dict[str, Any], local_now: datetime) -> bool:
    """Check optional playlist-slide valid_from / valid_until date or timestamp bounds."""
    vf_raw = str(item.get("valid_from") or "").strip()
    if vf_raw:
        if len(vf_raw) == 10 and vf_raw[4] == "-" and vf_raw[7] == "-":
            vf_raw = vf_raw + "T00:00:00"
        vf = parse_dt(vf_raw)
        if vf and local_now < vf:
            return False
    vu_raw = str(item.get("valid_until") or "").strip()
    if vu_raw:
        if len(vu_raw) == 10 and vu_raw[4] == "-" and vu_raw[7] == "-":
            vu_raw = vu_raw + "T23:59:59"
        vu = parse_dt(vu_raw)
        if vu and local_now > vu:
            return False
    return True


def _eval_working_hours_dict(wh: Optional[Dict[str, Any]], local_now: datetime) -> Optional[bool]:
    """Return True if display should be ON, False if OFF, or None if working hours not enabled."""
    if not isinstance(wh, dict) or not wh.get("enabled"):
        return None
    windows = wh.get("windows") or []
    if not isinstance(windows, list) or not windows:
        return True
    today = local_now.weekday()
    yesterday = (today - 1) % 7
    cur_t = local_now.time()
    for win in windows:
        if not isinstance(win, dict):
            continue
        days = {int(d) for d in (win.get("days") if win.get("days") is not None else win.get("days_of_week") or []) if str(d).isdigit()}
        if not days:
            continue
        st = _parse_hhmm(str(win.get("start") or win.get("on_time") or "00:00"))
        en = _parse_hhmm(str(win.get("end") or win.get("off_time") or "23:59"))
        if st is None or en is None:
            continue
        if st == en:
            if today in days:
                return True
        elif st < en:
            if today in days and st <= cur_t < en:
                return True
        else:
            # Overnight window (e.g. 16:00 -> 02:00)
            if (today in days and cur_t >= st) or (yesterday in days and cur_t < en):
                return True
    return False


def resolve_working_hours(
    conn: sqlite3.Connection,
    screen: Dict[str, Any],
    local_now: datetime,
    groups: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Resolve effective working hours for a screen (screen override, else first enabled group)."""
    own = screen.get("working_hours") if isinstance(screen.get("working_hours"), dict) else {}
    if own.get("enabled"):
        res = _eval_working_hours_dict(own, local_now)
        return {"working_hours": own, "source": "screen", "display_should_be_on": True if res is None else bool(res)}

    # Check if screen explicitly disabled working hours (override group)
    if "enabled" in own and own.get("enabled") is False and own.get("override_group"):
        return {"working_hours": own, "source": "screen", "display_should_be_on": True}

    sid = str(screen["id"])
    ysid = str(screen["yodeck_screen_id"]) if screen.get("yodeck_screen_id") is not None else None
    grp_list = groups if groups is not None else db.list_all(conn, "screen_groups", db.row_to_group)
    for g in grp_list:
        gwh = g.get("working_hours") if isinstance(g.get("working_hours"), dict) else {}
        if not gwh.get("enabled"):
            continue
        members = {str(x) for x in (g.get("screen_ids") or [])}
        sc_groups = {str(x) for x in (screen.get("groups") or [])}
        if sid in members or (ysid and ysid in members) or str(g.get("key")) in sc_groups or str(g.get("id")) in sc_groups:
            res = _eval_working_hours_dict(gwh, local_now)
            return {
                "working_hours": gwh,
                "source": f"group:{g.get('name') or g.get('key')}",
                "display_should_be_on": True if res is None else bool(res),
            }
    return {"working_hours": own or {"enabled": False, "windows": []}, "source": "none", "display_should_be_on": True}


def get_active_takeovers(conn: sqlite3.Connection, now_dt: datetime) -> List[Dict[str, Any]]:
    """Return active non-expired screen takeovers; auto-expire stale rows."""
    rows = conn.execute("SELECT * FROM screen_takeovers WHERE active = 1").fetchall()
    active: List[Dict[str, Any]] = []
    expired_ids: List[str] = []
    for r in rows:
        t = db.row_to_takeover(r)
        end_dt = parse_dt(t.get("expires_at"))
        if end_dt and now_dt >= end_dt:
            expired_ids.append(t["id"])
        else:
            active.append(t)
    if expired_ids:
        for tid in expired_ids:
            conn.execute("UPDATE screen_takeovers SET active = 0 WHERE id = ?", (tid,))
        conn.commit()
    return active


def takeover_targets_screen(
    conn: sqlite3.Connection,
    takeover: Dict[str, Any],
    screen: Dict[str, Any],
    group_members: Optional[Dict[int, set]] = None,
) -> bool:
    ttype = takeover.get("target_type")
    tid = str(takeover.get("target_id") or "")
    sid = str(screen["id"])
    ysid = str(screen["yodeck_screen_id"]) if screen.get("yodeck_screen_id") is not None else None
    if ttype == "screen":
        return tid == sid or (ysid is not None and tid == ysid)
    if ttype == "group":
        if tid.isdigit():
            gid_int = int(tid)
            if group_members is not None and gid_int in group_members:
                members = group_members[gid_int]
            else:
                members = {str(x) for x in db.get_group_screen_ids(conn, gid_int)}
            if sid in members or (ysid and ysid in members):
                return True
        else:
            row = conn.execute("SELECT screen_ids_json FROM screen_groups WHERE key = ?", (tid,)).fetchone()
            if row:
                try:
                    members = {str(x) for x in json.loads(row["screen_ids_json"] or "[]")}
                except Exception:
                    members = set()
                if sid in members or (ysid and ysid in members):
                    return True
            sc_groups = {str(x) for x in (screen.get("groups") or [])}
            if tid in sc_groups:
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
        if not is_playlist_item_active(it, local_now):
            continue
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
        "takeover": manifest.get("takeover"),
        "working_hours": manifest.get("working_hours"),
        "display_should_be_on": manifest.get("display_should_be_on"),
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

    groups_all = preloaded.get("groups_all") if preloaded else None
    wh_info = resolve_working_hours(conn, screen, local_now, groups=groups_all)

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
        "working_hours": wh_info["working_hours"],
        "working_hours_source": wh_info["source"],
        "display_should_be_on": wh_info["display_should_be_on"],
    }

    # 1. Check emergency alerts (always force display ON)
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
                "display_should_be_on": True,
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
                "takeover": None,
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

    # 1.5 Check temporary screen takeovers (above schedules, below emergency alerts)
    takeovers = preloaded["takeovers"] if (preloaded and "takeovers" in preloaded) else get_active_takeovers(conn, local_now)
    matched_takeover = None
    for tk in sorted(takeovers, key=lambda t: t.get("created_at") or "", reverse=True):
        if takeover_targets_screen(conn, tk, screen, group_members=group_members):
            matched_takeover = tk
            break

    active_rule = None
    named_sched_meta = None
    show_id = None
    takeover_meta = None

    if matched_takeover is not None:
        tk_type = matched_takeover.get("content_type")
        takeover_meta = {
            "id": matched_takeover["id"],
            "content_type": tk_type,
            "expires_at": matched_takeover["expires_at"],
            "created_by": matched_takeover.get("created_by") or "",
            "title": matched_takeover.get("message_title") or "Temporary Takeover",
        }
        if tk_type == "message":
            from html import escape as _h_esc
            title_h = _h_esc(matched_takeover.get("message_title") or "")
            body_h = _h_esc(matched_takeover.get("message_body") or "").replace("\n", "<br/>")
            bg = matched_takeover.get("message_bg") or "#0f172a"
            fg = matched_takeover.get("message_fg") or "#ffffff"
            html_content = (
                f'<div style="width:100%;height:100%;padding:72px;box-sizing:border-box;text-align:center;color:{fg};background-color:{bg};">'
                + (f'<div style="font-size:84px;font-weight:700;margin-bottom:36px;">{title_h}</div>' if title_h else "")
                + (f'<div style="font-size:48px;line-height:1.35;">{body_h}</div>' if body_h else "")
                + "</div>"
            )
            base.update({
                "mode": "takeover",
                "alert": None,
                "takeover": takeover_meta,
                "active_rule": None,
                "show": {
                    "id": matched_takeover["id"],
                    "name": matched_takeover.get("message_title") or "Announcement Takeover",
                    "canvas_width": 1920,
                    "canvas_height": 1080,
                    "background_color": bg,
                    "content_type": "takeover_message",
                },
                "regions": [{
                    "kind": "html",
                    "left": 0, "top": 0, "width": 1920, "height": 1080, "zindex": 10,
                    "transparent": False, "opacity": 1,
                    "html": sanitize.sanitize_html(html_content),
                    "css": sanitize.sanitize_inline_css(f"background-color: {bg}; color: {fg};"),
                }],
                "assets": [],
            })
            base["manifest_version"] = _compute_manifest_version(base)
            return base
        elif tk_type == "url" and matched_takeover.get("url"):
            try:
                safe_url = sanitize.validate_http_url(matched_takeover.get("url"), allow_empty=False)
                base.update({
                    "mode": "takeover",
                    "alert": None,
                    "takeover": takeover_meta,
                    "active_rule": None,
                    "show": {
                        "id": matched_takeover["id"],
                        "name": matched_takeover.get("message_title") or "URL Takeover",
                        "canvas_width": 0,
                        "canvas_height": 0,
                        "background_color": "#000000",
                        "content_type": "url",
                    },
                    "regions": [{
                        "kind": "url",
                        "left": 0, "top": 0, "width": 0, "height": 0, "zindex": 10,
                        "url": safe_url,
                        "fit": "fit",
                        "transparent": False,
                    }],
                    "assets": [],
                })
                base["manifest_version"] = _compute_manifest_version(base)
                return base
            except ValueError:
                takeover_meta = None
        else:
            show_id = matched_takeover.get("content_id")

    # 2. Check schedule rules (skipped if a content takeover matched)
    if show_id is None and takeover_meta is None:
        if preloaded and "rules_by_screen" in preloaded:
            rules_for_screen = preloaded["rules_by_screen"].get(screen["id"], [])
        else:
            rule_rows = conn.execute(
                "SELECT * FROM schedule_rules WHERE screen_id = ? AND enabled = 1 AND (schedule_id IS NULL OR schedule_id = '')",
                (screen["id"],),
            ).fetchall()
            rules_for_screen = [db.row_to_schedule(r) for r in rule_rows]

        matching_rules = [r for r in rules_for_screen if _rule_matches_now(r, local_now)]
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
    if takeover_meta:
        base["takeover"] = takeover_meta
    eff_mode = "takeover" if takeover_meta else "show"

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
                "mode": eff_mode,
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
                    "mode": eff_mode,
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
                    "mode": eff_mode,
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

        if kind == "widget":
            try:
                resolved_regions.append(sanitize.sanitize_widget_region(reg))
            except ValueError:
                continue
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
        "mode": eff_mode,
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


def _explain_rule(rule: Dict[str, Any], local_now: datetime) -> tuple[bool, str]:
    if not rule.get("enabled", True):
        return False, "Disabled"
    rtype = rule.get("rule_type")
    if rtype == "once":
        st = parse_dt(rule.get("start_at"))
        en = parse_dt(rule.get("end_at"))
        if not st:
            return False, "Missing start date"
        if local_now < st:
            return False, f"Starts later ({st.strftime('%Y-%m-%d %H:%M')})"
        if en and local_now >= en:
            return False, f"Ended ({en.strftime('%Y-%m-%d %H:%M')})"
        return True, "Matches one-time window"
    if rtype == "weekly":
        days = set(rule.get("days_of_week") or [])
        skip_dates = set(rule.get("skip_dates") or [])
        st = _parse_hhmm(rule.get("start_time") or "00:00")
        en = _parse_hhmm(rule.get("end_time") or "23:59")
        if st is None or en is None:
            return False, "Invalid time window"
        cur_t = local_now.time()
        today = local_now.weekday()
        yesterday = (today - 1) % 7
        today_iso = local_now.date().isoformat()
        yesterday_iso = (local_now.date() - timedelta(days=1)).isoformat()
        if st <= en:
            if today not in days:
                return False, "Day of week does not match"
            if not (st <= cur_t < en):
                return False, f"Outside time window ({rule.get('start_time')}–{rule.get('end_time')})"
            if today_iso in skip_dates:
                return False, f"Skipped via exception date {today_iso}"
            return True, "Matches weekly window"
        # Overnight wrap
        if today in days and cur_t >= st:
            if today_iso in skip_dates:
                return False, f"Skipped via exception date {today_iso}"
            return True, "Matches overnight window (started today)"
        if yesterday in days and cur_t < en:
            if yesterday_iso in skip_dates:
                return False, f"Skipped via exception date {yesterday_iso}"
            return True, "Matches overnight window (started yesterday)"
        return False, f"Outside overnight window ({rule.get('start_time')}–{rule.get('end_time')})"
    return False, "Unknown rule type"


def simulate_schedule_state(
    conn: sqlite3.Connection,
    target_type: str,
    target_id: str,
    at_dt: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """Simulate what plays at `at_dt` for a screen or named schedule, with rule-by-rule explanations."""
    local_now = at_dt.astimezone(TZ) if at_dt else datetime.now(TZ)
    if at_dt and at_dt.tzinfo is None:
        local_now = at_dt.replace(tzinfo=TZ)

    shows = {s["id"]: s for s in db.list_all(conn, "shows", db.row_to_show)}
    playlists = {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}
    media = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
    named_schedules = {n["id"]: n for n in db.list_all(conn, "schedules", db.row_to_named_schedule)}

    if target_type == "screen":
        sc = db.find_screen(conn, target_id)
        if not sc:
            return None
        manifest = resolve_screen_state(conn, sc["id"], now=local_now)
        if not manifest:
            return None
        preempted_by = None
        if manifest["mode"] == "alert" and manifest.get("alert"):
            preempted_by = f"Emergency Alert: {manifest['alert'].get('headline') or manifest['alert'].get('name')}"
        elif manifest["mode"] == "takeover" and manifest.get("takeover"):
            preempted_by = f"Screen Takeover: {manifest['takeover'].get('title') or 'Takeover'}"

        sc_rules = [
            db.row_to_schedule(r)
            for r in conn.execute(
                "SELECT * FROM schedule_rules WHERE screen_id = ? AND (schedule_id IS NULL OR schedule_id = '') ORDER BY priority DESC, id DESC",
                (sc["id"],),
            ).fetchall()
        ]
        ns_id = sc.get("default_show_id")
        ns_rules: List[Dict[str, Any]] = []
        if ns_id and ns_id in named_schedules:
            ns_rules = [
                db.row_to_schedule(r)
                for r in conn.execute(
                    "SELECT * FROM schedule_rules WHERE schedule_id = ? ORDER BY priority DESC, id DESC",
                    (ns_id,),
                ).fetchall()
            ]
        winner_id = (manifest.get("active_rule") or {}).get("id")
        winner_name = (manifest.get("active_rule") or {}).get("name")
        evaluated = []
        for scope, rlist in (("screen", sc_rules), ("schedule", ns_rules)):
            for r in rlist:
                matched, base_reason = _explain_rule(r, local_now)
                won = (r["id"] == winner_id) and preempted_by is None
                if won:
                    reason = "Won (highest priority matching rule)"
                elif matched and preempted_by:
                    reason = f"Preempted by {preempted_by}"
                elif matched and winner_id and r["id"] != winner_id:
                    reason = f"Overridden by '{winner_name}'"
                else:
                    reason = base_reason
                cname, ctype = describe_content_target(r.get("show_id"), shows, playlists, media, named_schedules)
                evaluated.append({
                    "id": r["id"],
                    "scope": scope,
                    "name": r["name"],
                    "rule_type": r["rule_type"],
                    "priority": r["priority"],
                    "enabled": r["enabled"],
                    "show_id": r["show_id"],
                    "content_name": cname or r["show_id"],
                    "content_type": ctype or "unknown",
                    "matched": matched,
                    "won": won,
                    "reason": reason,
                })
        return {
            "target_type": "screen",
            "target_id": sc["id"],
            "target_name": sc["name"],
            "at": local_now.isoformat(),
            "timezone": config.TIMEZONE,
            "mode": manifest["mode"],
            "display_should_be_on": manifest.get("display_should_be_on", True),
            "working_hours_source": manifest.get("working_hours_source", "none"),
            "preempted_by": preempted_by,
            "winning_content": manifest.get("show"),
            "active_rule": manifest.get("active_rule"),
            "evaluated_rules": evaluated,
        }

    if target_type == "schedule":
        ns = named_schedules.get(target_id)
        if not ns:
            return None
        rules = [
            db.row_to_schedule(r)
            for r in conn.execute(
                "SELECT * FROM schedule_rules WHERE schedule_id = ? ORDER BY priority DESC, id DESC",
                (ns["id"],),
            ).fetchall()
        ]
        matching = []
        raw_eval = []
        for r in rules:
            matched, base_reason = _explain_rule(r, local_now)
            raw_eval.append((r, matched, base_reason))
            if matched:
                matching.append(r)
        winner = None
        if matching:
            matching.sort(key=lambda r: (r["priority"], 1 if r["rule_type"] == "once" else 0, r["id"]), reverse=True)
            winner = matching[0]
        evaluated = []
        for r, matched, base_reason in raw_eval:
            won = winner is not None and r["id"] == winner["id"]
            if won:
                reason = "Won (highest priority matching rule)"
            elif matched and winner:
                reason = f"Overridden by '{winner['name']}'"
            else:
                reason = base_reason
            cname, ctype = describe_content_target(r.get("show_id"), shows, playlists, media, named_schedules)
            evaluated.append({
                "id": r["id"],
                "scope": "schedule",
                "name": r["name"],
                "rule_type": r["rule_type"],
                "priority": r["priority"],
                "enabled": r["enabled"],
                "show_id": r["show_id"],
                "content_name": cname or r["show_id"],
                "content_type": ctype or "unknown",
                "matched": matched,
                "won": won,
                "reason": reason,
            })
        if winner:
            wname, wtype = describe_content_target(winner["show_id"], shows, playlists, media, named_schedules)
            winning_content = {"id": winner["show_id"], "name": wname or winner["show_id"], "content_type": wtype or "unknown"}
            mode = "show"
        elif ns.get("filler_show_id"):
            fname, ftype = describe_content_target(ns["filler_show_id"], shows, playlists, media, named_schedules)
            winning_content = {"id": ns["filler_show_id"], "name": fname or ns["filler_show_id"], "content_type": ftype or "unknown", "is_filler": True}
            mode = "filler"
        else:
            winning_content = None
            mode = "idle"
        return {
            "target_type": "schedule",
            "target_id": ns["id"],
            "target_name": ns["name"],
            "at": local_now.isoformat(),
            "timezone": config.TIMEZONE,
            "mode": mode,
            "winning_content": winning_content,
            "active_rule": {"id": winner["id"], "name": winner["name"], "rule_type": winner["rule_type"]} if winner else None,
            "evaluated_rules": evaluated,
        }

    return None
