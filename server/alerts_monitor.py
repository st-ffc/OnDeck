"""Proactive fleet health monitoring & webhook/SMTP alerting engine."""

import asyncio
import json
import logging
import smtplib
import sqlite3
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional, Set

from . import backups, config, db, scheduler

logger = logging.getLogger("ondeck.monitor")

DEFAULT_MONITOR_SETTINGS: Dict[str, Any] = {
    "enabled": False,
    "offline_threshold_min": 10,
    "cooldown_min": 60,
    "alert_on_hdmi_disconnect": True,
    "alert_on_agent_drift": False,
    "alert_on_high_temp_c": 80,
    "priority_screen_ids": [],
    "only_priority_screens": False,
    "webhook_url": "",
    "webhook_format": "teams",  # teams | slack | generic
    "smtp_host": "",
    "smtp_port": 587,
    "smtp_tls": True,
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    "smtp_to": "",
}


def get_monitor_settings(conn: sqlite3.Connection, redact_secret: bool = False) -> Dict[str, Any]:
    raw = db.get_kv_json(conn, "monitor_settings", {})
    out = dict(DEFAULT_MONITOR_SETTINGS)
    if isinstance(raw, dict):
        for k in DEFAULT_MONITOR_SETTINGS:
            if k in raw and raw[k] is not None:
                out[k] = raw[k]
    out["enabled"] = bool(out["enabled"])
    out["alert_on_hdmi_disconnect"] = bool(out["alert_on_hdmi_disconnect"])
    out["alert_on_agent_drift"] = bool(out["alert_on_agent_drift"])
    out["only_priority_screens"] = bool(out["only_priority_screens"])
    out["smtp_tls"] = bool(out["smtp_tls"])
    out["offline_threshold_min"] = max(1, min(1440, int(out.get("offline_threshold_min") or 10)))
    out["cooldown_min"] = max(5, min(1440, int(out.get("cooldown_min") or 60)))
    out["alert_on_high_temp_c"] = max(0, min(110, int(out.get("alert_on_high_temp_c") or 0)))
    out["smtp_port"] = max(1, min(65535, int(out.get("smtp_port") or 587)))
    if not isinstance(out["priority_screen_ids"], list):
        out["priority_screen_ids"] = []
    if out["webhook_format"] not in ("teams", "slack", "generic"):
        out["webhook_format"] = "teams"
    if redact_secret:
        has_pw = bool(out.get("smtp_password"))
        out["smtp_password"] = ""
        out["has_smtp_password"] = has_pw
    return out


def save_monitor_settings(conn: sqlite3.Connection, updates: Dict[str, Any]) -> Dict[str, Any]:
    cur = get_monitor_settings(conn, redact_secret=False)
    for k in DEFAULT_MONITOR_SETTINGS:
        if k not in updates:
            continue
        val = updates[k]
        if k == "smtp_password":
            # Keep existing password when blank unless explicitly cleared
            if val is not None and str(val) != "":
                cur[k] = str(val)
            elif updates.get("clear_smtp_password"):
                cur[k] = ""
            continue
        cur[k] = val
    db.set_kv_json(conn, "monitor_settings", cur)
    return get_monitor_settings(conn, redact_secret=False)


def _agent_base_version(ver: Optional[str]) -> str:
    txt = str(ver or "").strip()
    if not txt:
        return ""
    return txt.split(" ", 1)[0].strip()


def evaluate_fleet_health(
    conn: sqlite3.Connection,
    current_agent_version: str,
    now_dt: Optional[datetime] = None,
    connected_ids: Optional[Set[str]] = None,
    settings_override: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Evaluate active OnDeck screens and return list of current health issues."""
    settings = settings_override if settings_override is not None else get_monitor_settings(conn, redact_secret=False)
    ref_now = now_dt or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    local_now = ref_now.astimezone(scheduler.TZ)
    connected = connected_ids or set()
    offline_sec = int(settings["offline_threshold_min"]) * 60
    high_temp = int(settings["alert_on_high_temp_c"])
    priority_set = {str(x) for x in (settings.get("priority_screen_ids") or [])}
    only_prio = bool(settings.get("only_priority_screens"))

    groups = db.list_all(conn, "screen_groups", db.row_to_group)
    screens = db.list_all(conn, "screens", db.row_to_screen)
    issues: List[Dict[str, Any]] = []

    for sc in screens:
        if sc.get("player_mode") != "ondeck":
            continue
        sid = str(sc["id"])
        if only_prio and sid not in priority_set:
            continue
        name = sc["name"]
        ip = sc.get("ip") or sc.get("reported_ip") or ""
        telem = sc.get("telemetry") or {}
        last_seen = sc.get("last_seen")

        # Determine online state relative to offline threshold
        online = sid in connected
        if not online and last_seen:
            try:
                ls = str(last_seen).strip()
                if ls.endswith("Z"):
                    ls = ls[:-1] + "+00:00"
                ls_dt = datetime.fromisoformat(ls)
                if ls_dt.tzinfo is None:
                    ls_dt = ls_dt.replace(tzinfo=timezone.utc)
                age = (ref_now.astimezone(timezone.utc) - ls_dt.astimezone(timezone.utc)).total_seconds()
                online = age <= offline_sec
            except Exception:
                online = False

        if not online:
            issues.append({
                "key": f"{sid}:offline",
                "screen_id": sid,
                "screen_name": name,
                "ip": ip,
                "kind": "offline",
                "severity": "critical",
                "message": f"{name} ({ip or 'no IP'}) has been offline for more than {settings['offline_threshold_min']}m.",
            })
            continue

        # Screen is online — check working hours before alerting on HDMI disconnect
        if settings.get("alert_on_hdmi_disconnect") and telem.get("hdmi_connected") is False:
            wh_res = scheduler.resolve_working_hours(conn, sc, local_now, groups=groups)
            if wh_res.get("display_should_be_on", True):
                issues.append({
                    "key": f"{sid}:hdmi_disconnected",
                    "screen_id": sid,
                    "screen_name": name,
                    "ip": ip,
                    "kind": "hdmi_disconnected",
                    "severity": "warning",
                    "message": f"{name} ({ip or 'no IP'}) reports HDMI disconnected while expected ON.",
                })

        if high_temp > 0 and telem.get("cpu_temp_c") is not None:
            try:
                temp_c = float(telem["cpu_temp_c"])
                if temp_c >= high_temp:
                    issues.append({
                        "key": f"{sid}:high_temp",
                        "screen_id": sid,
                        "screen_name": name,
                        "ip": ip,
                        "kind": "high_temp",
                        "severity": "warning",
                        "message": f"{name} ({ip or 'no IP'}) CPU temperature is {temp_c:.1f}°C (threshold {high_temp}°C).",
                    })
            except (TypeError, ValueError):
                pass

        if settings.get("alert_on_agent_drift") and current_agent_version:
            cur_base = _agent_base_version(sc.get("agent_version"))
            if cur_base and cur_base != _agent_base_version(current_agent_version):
                issues.append({
                    "key": f"{sid}:agent_drift",
                    "screen_id": sid,
                    "screen_name": name,
                    "ip": ip,
                    "kind": "agent_drift",
                    "severity": "info",
                    "message": f"{name} ({ip or 'no IP'}) is on agent {cur_base} (latest {current_agent_version}).",
                })

    return issues


def send_webhook(url: str, fmt: str, title: str, body: str, events: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not url or not url.startswith(("http://", "https://")):
        return {"ok": False, "error": "Invalid webhook URL"}
    if fmt == "slack":
        payload = {"text": f"*{title}*\n{body}"}
    elif fmt == "teams":
        payload = {
            "@type": "MessageCard",
            "@context": "http://schema.org/extensions",
            "summary": title,
            "themeColor": "DC2626" if "PROBLEM" in title else ("16A34A" if "RESOLVED" in title else "F97316"),
            "title": title,
            "text": body.replace("\n", "\n\n"),
        }
    else:
        payload = {"title": title, "message": body, "events": events, "ts": datetime.now(timezone.utc).isoformat()}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "OnDeck-Monitor/2.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return {"ok": 200 <= resp.status < 300, "status": resp.status}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def send_smtp_email(settings: Dict[str, Any], subject: str, body: str) -> Dict[str, Any]:
    host = str(settings.get("smtp_host") or "").strip()
    to_raw = str(settings.get("smtp_to") or "").strip()
    from_addr = str(settings.get("smtp_from") or settings.get("smtp_user") or "ondeck@localhost").strip()
    if not host or not to_raw:
        return {"ok": False, "error": "SMTP host and recipient are required"}
    recipients = [x.strip() for x in to_raw.split(",") if x.strip()]
    if not recipients:
        return {"ok": False, "error": "No valid SMTP recipients"}

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)
    port = int(settings.get("smtp_port") or 587)
    use_tls = bool(settings.get("smtp_tls", True))
    user = str(settings.get("smtp_user") or "").strip()
    pw = str(settings.get("smtp_password") or "")
    try:
        with smtplib.SMTP(host, port, timeout=12) as smtp:
            if use_tls:
                smtp.starttls()
            if user and pw:
                smtp.login(user, pw)
            smtp.send_message(msg)
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def dispatch_notifications(settings: Dict[str, Any], title: str, body: str, events: List[Dict[str, Any]]) -> Dict[str, Any]:
    res: Dict[str, Any] = {}
    wh_url = str(settings.get("webhook_url") or "").strip()
    if wh_url:
        res["webhook"] = send_webhook(wh_url, str(settings.get("webhook_format") or "teams"), title, body, events)
    if str(settings.get("smtp_host") or "").strip() and str(settings.get("smtp_to") or "").strip():
        res["smtp"] = send_smtp_email(settings, title, body)
    return res


def process_monitor_tick(
    current_agent_version: str,
    connected_ids: Optional[Set[str]] = None,
    now_dt: Optional[datetime] = None,
    dispatch: bool = True,
) -> Dict[str, Any]:
    """Evaluate fleet health, deduplicate with cooldown, emit PROBLEM & RESOLVED alerts."""
    ref_now = now_dt or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    now_ts = ref_now.timestamp()
    now_iso = ref_now.isoformat()

    conn = db.get_conn()
    try:
        settings = get_monitor_settings(conn, redact_secret=False)
        if not settings.get("enabled"):
            return {"enabled": False, "problems": 0, "resolved": 0}

        issues = evaluate_fleet_health(conn, current_agent_version, now_dt=ref_now, connected_ids=connected_ids, settings_override=settings)
        current_map = {it["key"]: it for it in issues}
        prev_state = db.get_kv_json(conn, "monitor_state", {})
        if not isinstance(prev_state, dict):
            prev_state = {}
        history = db.get_kv_json(conn, "monitor_history", [])
        if not isinstance(history, list):
            history = []

        cooldown_sec = int(settings["cooldown_min"]) * 60
        new_state: Dict[str, Any] = {}
        to_notify_problem: List[Dict[str, Any]] = []
        to_notify_resolved: List[Dict[str, Any]] = []

        for k, issue in current_map.items():
            old = prev_state.get(k)
            last_sent = float(old.get("last_notified_ts", 0)) if isinstance(old, dict) else 0.0
            first_seen = old.get("first_seen") if isinstance(old, dict) else now_iso
            should_send = (not old) or ((now_ts - last_sent) >= cooldown_sec)
            entry = {
                **issue,
                "first_seen": first_seen,
                "last_seen": now_iso,
                "last_notified_ts": now_ts if should_send else last_sent,
            }
            new_state[k] = entry
            if should_send:
                to_notify_problem.append(entry)

        for k, old in prev_state.items():
            if k not in current_map and isinstance(old, dict):
                to_notify_resolved.append({**old, "resolved_at": now_iso})

        if to_notify_problem or to_notify_resolved:
            for ev in to_notify_problem:
                history.insert(0, {"ts": now_iso, "event": "PROBLEM", "kind": ev["kind"], "screen_name": ev["screen_name"], "message": ev["message"]})
            for ev in to_notify_resolved:
                history.insert(0, {"ts": now_iso, "event": "RESOLVED", "kind": ev.get("kind", ""), "screen_name": ev.get("screen_name", ""), "message": f"Resolved: {ev.get('message', k)}"})
            history = history[:100]

        db.set_kv_json(conn, "monitor_state", new_state)
        db.set_kv_json(conn, "monitor_history", history)
        conn.commit()
    finally:
        conn.close()

    delivery: Dict[str, Any] = {}
    if dispatch and to_notify_problem:
        lines = [f"• [{e['severity'].upper()}] {e['message']}" for e in to_notify_problem]
        title = f"[OnDeck PROBLEM] {len(to_notify_problem)} screen health alert(s)"
        delivery["problem"] = dispatch_notifications(settings, title, "\n".join(lines), to_notify_problem)
    if dispatch and to_notify_resolved:
        lines = [f"• Resolved: {e.get('screen_name')} ({e.get('kind')})" for e in to_notify_resolved]
        title = f"[OnDeck RESOLVED] {len(to_notify_resolved)} screen alert(s) cleared"
        delivery["resolved"] = dispatch_notifications(settings, title, "\n".join(lines), to_notify_resolved)

    return {
        "enabled": True,
        "active_issues": len(current_map),
        "problems": len(to_notify_problem),
        "resolved": len(to_notify_resolved),
        "delivery": delivery,
    }


def maybe_run_daily_backup() -> Optional[Dict[str, Any]]:
    conn = db.get_conn()
    try:
        bs = backups.get_backup_settings(conn)
    finally:
        conn.close()
    if not bs.get("auto_daily"):
        return None
    last_run = bs.get("last_run")
    if last_run:
        try:
            txt = str(last_run).strip()
            if txt.endswith("Z"):
                txt = txt[:-1] + "+00:00"
            dt = datetime.fromisoformat(txt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() < 86400:
                return None
        except Exception:
            pass
    try:
        snap = backups.save_snapshot(retain=int(bs.get("retain_count") or 14))
        logger.info("Automated daily backup saved: %s (%d bytes)", snap["filename"], snap["bytes"])
        return snap
    except Exception as exc:
        logger.warning("Automated daily backup failed: %s", exc)
        return None


async def run_monitor_loop(get_agent_version_fn, get_connected_ids_fn, interval_sec: int = 60) -> None:
    await asyncio.sleep(15)
    while True:
        try:
            ver = get_agent_version_fn() or ""
            conn_ids = set(get_connected_ids_fn() or [])
            await asyncio.to_thread(process_monitor_tick, ver, conn_ids)
            await asyncio.to_thread(maybe_run_daily_backup)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Monitor loop error: %s", exc)
        await asyncio.sleep(max(30, int(interval_sec)))
