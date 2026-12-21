"""Drop-in Yodeck API v2 compatibility router for emergency broadcasts and external integrations."""

from datetime import datetime, timedelta, timezone
import hmac
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from . import config, db, scheduler
from .ws_hub import hub

router = APIRouter(prefix="/api/v2", tags=["yodeck-compat"])


def _verify_token(authorization: Optional[str] = Header(default=None)) -> None:
    # Fail closed whenever REQUIRE_API_TOKEN is true OR an API_TOKEN is configured.
    must_auth = bool(config.REQUIRE_API_TOKEN or config.API_TOKEN)
    if not must_auth:
        return
    if not config.API_TOKEN:
        raise HTTPException(status_code=503, detail="API token authentication is required but ONDECK_API_TOKEN is not configured")
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() not in ("token", "bearer") or not hmac.compare_digest(parts[1].strip(), config.API_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid API token")


def _format_broadcast(conn, alert: Dict[str, Any]) -> Dict[str, Any]:
    gid = alert.get("active_group_id") if alert.get("active_group_id") is not None else alert.get("target_group_id")
    screen_ids: List[str] = list(alert.get("target_screen_ids") or [])
    if gid is not None:
        screen_ids.extend(db.get_group_screen_ids(conn, int(gid)))
    numeric_screens = []
    seen = set()
    for sid in screen_ids:
        if sid in seen:
            continue
        seen.add(sid)
        sc = db.find_screen(conn, sid)
        if sc and sc.get("yodeck_screen_id") is not None:
            numeric_screens.append(sc["yodeck_screen_id"])
        else:
            numeric_screens.append(sid)
    return {
        "id": alert["id"],
        "broadcast_screen_group": gid,
        "broadcast_screens": numeric_screens,
        "start_time": alert["start_time"],
        "end_time": alert["end_time"],
        "emergency_data": {
            "headline": alert["headline"],
            "name": alert["name"],
            "url": alert["default_url"],
        },
    }


def _target_ids_for_alert(conn, alert: Dict[str, Any]) -> Set[str]:
    targets: Set[str] = {str(x) for x in (alert.get("target_screen_ids") or [])}
    gid = alert.get("active_group_id") if alert.get("active_group_id") is not None else alert.get("target_group_id")
    if gid is not None:
        for sid in db.get_group_screen_ids(conn, int(gid)):
            targets.add(str(sid))
    expanded = set(targets)
    for sid in list(targets):
        sc = db.find_screen(conn, sid)
        if sc:
            expanded.add(str(sc["id"]))
            if sc.get("yodeck_screen_id") is not None:
                expanded.add(str(sc["yodeck_screen_id"]))
    return expanded


@router.post("/emergency-alerts/{alert_id}/broadcast", dependencies=[Depends(_verify_token)])
async def broadcast_emergency_alert(alert_id: int, request: Request):
    body: Dict[str, Any] = {}
    try:
        raw = await request.json()
        if isinstance(raw, dict):
            body = raw
    except Exception:
        body = {}

    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (int(alert_id),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Emergency alert {alert_id} not found")
        alert = db.row_to_alert(row)
        raw_dur = body.get("duration") if body.get("duration") is not None else (alert.get("default_duration") or 14400)
        try:
            duration = int(raw_dur)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="duration must be an integer")
        if duration < 10 or duration > 604800:
            raise HTTPException(status_code=422, detail="duration must be between 10 and 604800 seconds")

        group_override = body.get("broadcast_screen_group")
        if group_override is not None:
            try:
                active_group_id = int(group_override)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail="broadcast_screen_group must be an integer")
        else:
            active_group_id = alert.get("target_group_id")

        now_utc = datetime.now(timezone.utc)
        end_utc = now_utc + timedelta(seconds=duration)
        db.begin_immediate(conn)
        conn.execute(
            """UPDATE emergency_alerts
               SET active = 1, active_group_id = ?, start_time = ?, end_time = ?
               WHERE id = ?""",
            (active_group_id, now_utc.isoformat(), end_utc.isoformat(), int(alert_id)),
        )
        db.log_activity(conn, "broadcast", "Alert", alert["name"], f"duration={duration}s", actor="API v2")
        conn.commit()
        updated = db.row_to_alert(
            conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (int(alert_id),)).fetchone()
        )
        targets = _target_ids_for_alert(conn, updated)
        payload = _format_broadcast(conn, updated)
    finally:
        conn.close()

    await hub.push_refresh(reason=f"alert:{alert_id}:start", target_screen_ids=targets)
    return payload


@router.get("/emergency-alerts/broadcasts/", dependencies=[Depends(_verify_token)])
async def get_active_broadcasts():
    conn = db.get_conn()
    try:
        active = scheduler.get_active_alerts(conn, datetime.now(scheduler.TZ))
        return [_format_broadcast(conn, a) for a in active]
    finally:
        conn.close()


async def clear_all_broadcasts_internal(actor: str = "API v2"):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        active = scheduler.get_active_alerts(conn, datetime.now(scheduler.TZ))
        targets: Set[str] = set()
        terminated_ids = []
        for a in active:
            targets |= _target_ids_for_alert(conn, a)
            terminated_ids.append(a["id"])
        conn.execute(
            "UPDATE emergency_alerts SET active = 0, active_group_id = NULL, start_time = NULL, end_time = NULL"
        )
        if terminated_ids:
            db.log_activity(conn, "cleared", "Alert", f"{len(terminated_ids)} broadcast(s)", "", actor=actor)
        conn.commit()
    finally:
        conn.close()

    await hub.push_refresh(reason="alert:clear_all", target_screen_ids=targets if targets else None)
    return {"terminated": terminated_ids}


@router.delete("/emergency-alerts/broadcasts/", dependencies=[Depends(_verify_token)])
async def clear_all_broadcasts():
    return await clear_all_broadcasts_internal(actor="API v2")


@router.get("/screens/{screen_id}", dependencies=[Depends(_verify_token)])
async def get_screen_compat(screen_id: str):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
        if not sc:
            raise HTTPException(status_code=404, detail=f"Screen {screen_id} not found")
        res_parts = (sc.get("resolution") or "1920x1080").lower().split("x")
        try:
            w, h = int(res_parts[0]), int(res_parts[1])
        except Exception:
            w, h = 1920, 1080
        online = hub.is_connected(sc["id"]) or (
            sc.get("yodeck_screen_id") is not None and hub.is_connected(str(sc["yodeck_screen_id"]))
        ) or db.is_recently_seen(sc.get("last_seen"))
        eff_ip = sc.get("ip") or sc.get("reported_ip") or "UNKNOWN"
        return {
            "id": sc["yodeck_screen_id"] if sc.get("yodeck_screen_id") is not None else sc["id"],
            "name": sc["name"],
            "state": {
                "online": online,
                "last_seen": sc.get("last_seen"),
            },
            "last_ip_address": eff_ip,
            "player_status": {
                "public_ip": {
                    "eth0": {"ip_v4": eff_ip}
                },
                "screen_resolution": [w, h],
                "uptime": sc.get("uptime"),
            },
            "screenshot_url": None,
            "last_pushed": sc.get("last_pushed"),
            "player_mode": sc.get("player_mode"),
        }
    finally:
        conn.close()


async def push_all_screens_internal(actor: str = "API v2"):
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        pending = db.get_pending_changes(conn)
        conn.execute("UPDATE screens SET last_pushed = ?", (now_iso,))
        db.reset_pending_changes(conn)
        db.log_activity(conn, "pushed changes to", "Screens", "All Screens", f"{pending} pending change(s)" if pending else "", actor=actor)
        conn.commit()
    finally:
        conn.close()
    sent = await hub.push_refresh(reason="api_push")
    return {"status": "ok", "pushed_at": now_iso, "ws_notified": sent, "pending_changes": 0}


@router.post("/screens/push", dependencies=[Depends(_verify_token)])
async def push_all_screens():
    return await push_all_screens_internal(actor="API v2")
