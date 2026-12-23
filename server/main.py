"""FastAPI application for the self-hosted digital signage platform."""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import re
import secrets
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, config, db, fleet, provisioner, sanitize, scheduler, templates_catalog, thumbs, yodeck_compat
from .ws_hub import hub

_THUMB_SEM = asyncio.Semaphore(4)
_SAFE_MEDIA_PREFIXES = ("image/", "video/")
_HHMM_RE = re.compile(r"^\d{2}:\d{2}$")
_GROUP_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_dirs()
    db.init_db()
    yield


app = FastAPI(title="OnDeck — Self-Hosted Digital Signage", version="2.0.0", lifespan=lifespan)
app.include_router(yodeck_compat.router)

if config.STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


@app.middleware("http")
async def security_and_cache_middleware(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    elif path.startswith("/media/") and not path.endswith("/thumb"):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; sandbox")
    return response


# ---------------------------------------------------------------------------
# Probes, Authentication, Health, Activities & Static Pages
# ---------------------------------------------------------------------------

ADMIN_ONLY_SCREEN_FIELDS = {
    "name", "ip", "description", "tags", "orientation", "resolution",
    "rotation", "sound_output", "volume", "muted", "overscan",
    "network_config", "player_mode", "groups",
}


class LoginBody(BaseModel):
    username: str
    password: str


@app.get("/healthz")
async def healthz():
    try:
        conn = db.get_conn()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
    except Exception:
        return JSONResponse({"status": "error", "detail": "database unavailable"}, status_code=503)
    return {"status": "ok"}


@app.get("/login", response_class=HTMLResponse)
async def page_login(request: Request):
    if not config.AUTH_ENABLED or auth.get_optional_user(request):
        return RedirectResponse("/", status_code=302, headers={"Cache-Control": "no-store"})
    login_page = config.STATIC_DIR / "login.html"
    if not login_page.exists():
        return HTMLResponse("<h1>Login UI missing</h1>", status_code=404)
    return FileResponse(login_page, headers={"Cache-Control": "no-store"})


@app.post("/api/auth/login")
async def api_auth_login(body: LoginBody, request: Request):
    client_ip = auth.get_client_ip(request)
    auth.check_login_rate_limit(client_ip, body.username)
    try:
        user = await asyncio.to_thread(auth.authenticate_ad, body.username, body.password)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            auth.record_login_failure(client_ip, body.username)
        raise

    auth.clear_login_failures(client_ip, body.username)
    token = auth.create_session_token(user)

    conn = db.get_conn()
    try:
        db.log_activity(conn, "signed in", "Auth", user["username"], f"role={user['role']}", actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()

    resp = JSONResponse({"authenticated": True, "user": user})
    auth.set_session_cookie(resp, request, token)
    return resp


@app.post("/api/auth/logout")
async def api_auth_logout(request: Request):
    token, used_cookie = auth._extract_token(request)
    if config.AUTH_ENABLED and used_cookie:
        auth._check_same_origin_csrf(request, used_cookie=True)
    user = auth.verify_session_token(token) if (config.AUTH_ENABLED and token) else None
    if token:
        auth.revoke_session_token(token)
    if user:
        conn = db.get_conn()
        try:
            db.log_activity(conn, "signed out", "Auth", user["username"], f"role={user['role']}", actor=auth.format_actor(user))
            conn.commit()
        finally:
            conn.close()
    resp = JSONResponse({"authenticated": False})
    auth.clear_session_cookie(resp)
    return resp


@app.get("/api/auth/me")
async def api_auth_me(user: dict = Depends(auth.require_auth)):
    return {"authenticated": True, "auth_enabled": config.AUTH_ENABLED, "user": user}


@app.get("/api/health", dependencies=[Depends(auth.require_auth)])
async def api_health():
    conn = db.get_conn()
    try:
        screens = db.list_all(conn, "screens", db.row_to_screen)
        online_ws = set(hub.connected_screen_ids())
        online_cnt = sum(
            1 for s in screens
            if s["id"] in online_ws or db.is_recently_seen(s.get("last_seen"))
        )
        selfhosted_cnt = sum(1 for s in screens if s["player_mode"] in ("ondeck", "selfhosted"))
        yodeck_cnt = len(screens) - selfhosted_cnt
        counts = {
            "screens": len(screens),
            "screens_online": online_cnt,
            "screens_offline": len(screens) - online_cnt,
            "screens_ondeck": selfhosted_cnt,
            "screens_selfhosted": selfhosted_cnt,
            "screens_yodeck": yodeck_cnt,
            "groups": conn.execute("SELECT COUNT(*) FROM screen_groups").fetchone()[0],
            "playlists": conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0],
            "shows": conn.execute("SELECT COUNT(*) FROM shows").fetchone()[0],
            "schedule_rules": conn.execute("SELECT COUNT(*) FROM schedule_rules").fetchone()[0],
            "media": conn.execute("SELECT COUNT(*) FROM media").fetchone()[0],
            "media_binary": conn.execute("SELECT COUNT(*) FROM media WHERE type IN ('video','image')").fetchone()[0],
            "alerts_active": len(scheduler.get_active_alerts(conn, datetime.now(scheduler.TZ))),
            "ws_connected": len(online_ws),
            "pending_changes": db.get_pending_changes(conn),
        }
    finally:
        conn.close()
    return {"status": "ok", "timezone": config.TIMEZONE, "org_name": config.ORG_NAME, "counts": counts}


@app.get("/api/activities", dependencies=[Depends(auth.require_auth)])
async def api_list_activities(limit: int = Query(default=50, ge=1, le=500)):
    conn = db.get_conn()
    try:
        return db.list_activities(conn, limit=limit)
    finally:
        conn.close()


@app.get("/", response_class=HTMLResponse)
async def page_admin(request: Request):
    if config.AUTH_ENABLED and not auth.get_optional_user(request):
        return RedirectResponse("/login", status_code=302, headers={"Cache-Control": "no-store"})
    idx = config.STATIC_DIR / "index.html"
    if not idx.exists():
        return HTMLResponse("<h1>Admin UI missing</h1>", status_code=404)
    return FileResponse(idx, headers={"Cache-Control": "no-store"})


@app.get("/player/{screen_id}", response_class=HTMLResponse)
async def page_player(screen_id: str):
    pl = config.STATIC_DIR / "player.html"
    if not pl.exists():
        return HTMLResponse("<h1>Player UI missing</h1>", status_code=404)
    return FileResponse(pl)


# ---------------------------------------------------------------------------
# Media Streaming (HTTP Range support) & Thumbnails
# ---------------------------------------------------------------------------

def _iter_file_range(path: Path, start: int, end: int, chunk_size: int = 256 * 1024):
    with open(path, "rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            data = f.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


@app.api_route("/media/{media_id}/thumb", methods=["GET", "HEAD"], dependencies=[Depends(auth.require_auth)])
async def serve_media_thumb(media_id: str):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Media not found")
        m = db.row_to_media(row)
    finally:
        conn.close()

    if m["type"] not in ("video", "image"):
        raise HTTPException(status_code=404, detail="No thumbnail for URL media")

    tpath = thumbs.thumb_path_for(media_id)
    if not tpath.exists() or tpath.stat().st_size == 0:
        async with _THUMB_SEM:
            gen = await asyncio.to_thread(thumbs.generate_thumbnail, media_id, m["type"], m.get("local_path"))
        if not gen or not gen.exists():
            raise HTTPException(status_code=404, detail="Thumbnail unavailable")
        tpath = gen

    headers = {"Cache-Control": "private, max-age=86400"}
    return FileResponse(str(tpath), media_type="image/jpeg", headers=headers)


def _safe_media_content_type(file_path: Path) -> str:
    ctype = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
    if ctype.startswith(_SAFE_MEDIA_PREFIXES):
        return ctype
    return "application/octet-stream"


def _parse_range_header(range_header: str, file_size: int) -> Optional[tuple[int, int]]:
    """Parse RFC 9110 single byte-range header. Returns (start, end) or None if unsatisfiable."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
    if not m:
        return None
    start_s, end_s = m.groups()
    if not start_s and not end_s:
        return None
    try:
        if not start_s:
            suffix = int(end_s)
            if suffix <= 0 or file_size == 0:
                return None
            return max(0, file_size - suffix), file_size - 1
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1
    except ValueError:
        return None
    if start >= file_size or start > end:
        return None
    return start, min(end, file_size - 1)


@app.api_route("/media/{media_id}", methods=["GET", "HEAD"])
async def serve_media(media_id: str, request: Request):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Media not found")
        m = db.row_to_media(row)
    finally:
        conn.close()

    if m["type"] == "url":
        raise HTTPException(status_code=400, detail="URL media cannot be streamed locally")
    local_rel = m.get("local_path")
    if not local_rel:
        raise HTTPException(status_code=404, detail="Media file not mirrored locally")

    media_root = config.MEDIA_DIR.resolve()
    file_path = (media_root / local_rel).resolve()
    if media_root not in file_path.parents or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Media file missing on disk")

    file_size = file_path.stat().st_size
    content_type = _safe_media_content_type(file_path)
    range_header = request.headers.get("range")
    base_headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    }

    if range_header:
        parsed = _parse_range_header(range_header, file_size)
        if parsed is None:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}", **base_headers},
            )
        start, end = parsed
        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(end - start + 1),
            "Cache-Control": "public, max-age=86400",
            **base_headers,
        }
        if request.method == "HEAD":
            return Response(status_code=206, media_type=content_type, headers=headers)
        return StreamingResponse(
            _iter_file_range(file_path, start, end),
            status_code=206,
            media_type=content_type,
            headers=headers,
        )

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(file_size),
        "Cache-Control": "public, max-age=86400",
        **base_headers,
    }
    if request.method == "HEAD":
        return Response(status_code=200, media_type=content_type, headers=headers)
    return StreamingResponse(
        _iter_file_range(file_path, 0, file_size - 1),
        status_code=200,
        media_type=content_type,
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Player API, Auto-Update Endpoints & WebSocket
# ---------------------------------------------------------------------------

_PLAYER_RELEASE_FILES = {"agent.py", "ondeck-switch"}
_release_cache: Dict[str, Any] = {"sig": None, "meta": None}


def _file_sig_and_hash(path: Path):
    st = path.stat()
    return (str(path), st.st_mtime_ns, st.st_size)


def _get_player_release_meta() -> Dict[str, Any]:
    agent_path = config.PLAYER_DIR / "agent.py"
    switch_path = config.PLAYER_DIR / "ondeck-switch"
    sigs_path = config.PLAYER_DIR / "release_sigs.json"
    p_html = config.STATIC_DIR / "player.html"
    p_js = config.STATIC_DIR / "player.js"
    sig = tuple(
        _file_sig_and_hash(p) if p.is_file() else (str(p), 0, 0)
        for p in (agent_path, switch_path, sigs_path, p_html, p_js)
    )
    if _release_cache["sig"] == sig and _release_cache["meta"] is not None:
        return _release_cache["meta"]

    agent_bytes = agent_path.read_bytes() if agent_path.is_file() else b""
    agent_sha = hashlib.sha256(agent_bytes).hexdigest() if agent_bytes else ""
    m_ver = re.search(r'^AGENT_VERSION\s*=\s*"([^"]+)"', agent_bytes.decode("utf-8", errors="ignore"), re.M)
    version = m_ver.group(1) if m_ver else "0.0.0"

    switch_bytes = switch_path.read_bytes() if switch_path.is_file() else b""
    switch_sha = hashlib.sha256(switch_bytes).hexdigest() if switch_bytes else ""

    sig_alg = ""
    agent_sig_b64 = ""
    switch_sig_b64 = ""
    if sigs_path.is_file():
        try:
            sigs_data = json.loads(sigs_path.read_text(encoding="utf-8"))
            sig_alg = str(sigs_data.get("algorithm") or "")
            files_map = sigs_data.get("files") or {}
            ag_entry = files_map.get("agent.py") or {}
            if ag_entry.get("sha256") == agent_sha:
                agent_sig_b64 = str(ag_entry.get("sig_b64") or "")
            sw_entry = files_map.get("ondeck-switch") or {}
            if sw_entry.get("sha256") == switch_sha:
                switch_sig_b64 = str(sw_entry.get("sig_b64") or "")
        except Exception:
            pass

    ui_h = hashlib.sha256()
    if p_html.is_file():
        ui_h.update(p_html.read_bytes())
    if p_js.is_file():
        ui_h.update(p_js.read_bytes())
    ui_version = ui_h.hexdigest()[:12]

    meta = {
        "version": version,
        "agent_build": f"{version} ({agent_sha[:8]})" if agent_sha else version,
        "agent_sha256": agent_sha,
        "agent_bytes": len(agent_bytes),
        "agent_url": "/api/player/agent/file/agent.py",
        "agent_sig_b64": agent_sig_b64,
        "switch_sha256": switch_sha,
        "switch_bytes": len(switch_bytes),
        "switch_url": "/api/player/agent/file/ondeck-switch",
        "switch_sig_b64": switch_sig_b64,
        "sig_alg": sig_alg,
        "player_ui_version": ui_version,
    }
    _release_cache["sig"] = sig
    _release_cache["meta"] = meta
    return meta


@app.get("/api/player/agent/meta")
async def api_player_agent_meta():
    return JSONResponse(_get_player_release_meta(), headers={"Cache-Control": "no-store"})


@app.get("/api/player/agent/file/{filename}")
async def api_player_agent_file(filename: str):
    if filename not in _PLAYER_RELEASE_FILES:
        raise HTTPException(status_code=404, detail="File not found")
    fp = (config.PLAYER_DIR / filename).resolve()
    if config.PLAYER_DIR.resolve() not in fp.parents or not fp.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    data = fp.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    return Response(
        content=data,
        media_type="text/plain; charset=utf-8",
        headers={
            "X-Content-SHA256": sha,
            "Cache-Control": "no-store",
        },
    )


def _verify_player_token_raw(conn: sqlite3.Connection, screen_id: str, provided_token: Optional[str]) -> bool:
    if not config.REQUIRE_PLAYER_TOKEN:
        return True
    row = conn.execute("SELECT device_token_hash FROM screens WHERE id = ?", (screen_id,)).fetchone()
    expected = (row["device_token_hash"] if row else None) or ""
    if not expected:
        return False
    if not provided_token:
        return False
    got_hash = hashlib.sha256(provided_token.strip().encode("utf-8")).hexdigest()
    return hmac.compare_digest(got_hash, expected)


class HeartbeatBody(BaseModel):
    ip: Optional[str] = None
    uptime: Optional[int] = None
    current_playing: Optional[str] = None
    player_mode: Optional[str] = None
    agent_version: Optional[str] = None


@app.get("/api/player/{screen_id}/manifest")
async def api_player_manifest(screen_id: str, request: Request, at: Optional[str] = None):
    if at and config.AUTH_ENABLED:
        auth.require_auth(request)
    now_dt = scheduler.parse_dt(at) if at else None
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
        if not sc:
            raise HTTPException(status_code=404, detail=f"Screen {screen_id} not found")
        if not at and not _verify_player_token_raw(conn, sc["id"], request.headers.get("x-ondeck-device-token")):
            if not auth.get_optional_user(request):
                raise HTTPException(status_code=401, detail="Invalid or missing player device token")
        manifest = scheduler.resolve_screen_state(conn, sc["id"], now=now_dt)
    finally:
        conn.close()
    if not manifest:
        raise HTTPException(status_code=404, detail=f"Screen {screen_id} not found")
    manifest["player_ui_version"] = _get_player_release_meta()["player_ui_version"]
    return manifest


@app.post("/api/player/{screen_id}/heartbeat")
async def api_player_heartbeat(screen_id: str, body: HeartbeatBody, request: Request):
    reported_ip: Optional[str] = None
    if body.ip is not None and body.ip.strip():
        try:
            reported_ip = str(ipaddress.ip_address(body.ip.strip()))
        except ValueError:
            raise HTTPException(status_code=422, detail="Invalid IP address in heartbeat")

    conn = db.get_conn()
    meta = _get_player_release_meta()
    try:
        sc = db.find_screen(conn, screen_id)
        if not sc:
            raise HTTPException(status_code=404, detail=f"Screen {screen_id} not found")
        if not _verify_player_token_raw(conn, sc["id"], request.headers.get("x-ondeck-device-token")):
            raise HTTPException(status_code=401, detail="Invalid or missing player device token")
        db.begin_immediate(conn)
        now_iso = datetime.now(timezone.utc).isoformat()
        prev_ver = (sc.get("agent_version") or "").strip()
        new_ver = (body.agent_version or "").strip()
        if prev_ver and new_ver and new_ver != prev_ver:
            db.log_activity(
                conn,
                "auto-updated agent",
                "Screen",
                sc["name"],
                f"{prev_ver} -> {new_ver}",
                actor="OnDeck Agent",
            )
        conn.execute(
            """UPDATE screens
               SET status = 'online',
                   last_seen = ?,
                   reported_ip = COALESCE(?, reported_ip),
                   ip = CASE WHEN ip IS NULL OR ip = '' THEN COALESCE(?, ip) ELSE ip END,
                   uptime = COALESCE(?, uptime),
                   current_playing = COALESCE(?, current_playing),
                   player_mode = COALESCE(?, player_mode),
                   agent_version = COALESCE(?, agent_version)
               WHERE id = ?""",
            (now_iso, reported_ip, reported_ip, body.uptime, body.current_playing, body.player_mode, body.agent_version, sc["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "status": "ok",
        "ts": now_iso,
        "agent_version": meta["version"],
        "agent_sha256": meta["agent_sha256"],
        "agent_sig_b64": meta["agent_sig_b64"],
        "switch_sha256": meta["switch_sha256"],
        "switch_sig_b64": meta["switch_sig_b64"],
        "sig_alg": meta["sig_alg"],
        "player_ui_version": meta["player_ui_version"],
    }


def _update_ws_heartbeat(canonical_id: str, current_playing: Optional[str], player_mode: Optional[str]) -> None:
    conn = db.get_conn()
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """UPDATE screens SET status='online', last_seen=?,
               current_playing=COALESCE(?, current_playing),
               player_mode=COALESCE(?, player_mode)
               WHERE id=?""",
            (now_iso, current_playing, player_mode, canonical_id),
        )
        conn.commit()
    finally:
        conn.close()


@app.websocket("/ws/player/{screen_id}")
async def ws_player(websocket: WebSocket, screen_id: str):
    is_preview_ws = websocket.query_params.get("preview") == "1"
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
        if not sc:
            await websocket.close(code=1008, reason="Unknown screen")
            return
        canonical_id = sc["id"]
        if is_preview_ws:
            if config.AUTH_ENABLED and not auth.get_optional_user(websocket):
                await websocket.close(code=1008, reason="Unauthorized preview")
                return
        else:
            tok = websocket.headers.get("x-ondeck-device-token") or websocket.query_params.get("token")
            if not _verify_player_token_raw(conn, canonical_id, tok):
                await websocket.close(code=1008, reason="Unauthorized player")
                return
    finally:
        conn.close()

    if is_preview_ws:
        accepted = await hub.connect_preview(canonical_id, websocket)
    else:
        accepted = await hub.connect(canonical_id, websocket)
    if not accepted:
        return
    try:
        await websocket.send_text(json.dumps({"type": "connected", "screen_id": canonical_id, "preview": is_preview_ws}))
        while True:
            msg = await websocket.receive_text()
            try:
                data = json.loads(msg)
                if data.get("type") == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
                elif not is_preview_ws and data.get("type") == "heartbeat":
                    await asyncio.to_thread(
                        _update_ws_heartbeat,
                        canonical_id,
                        data.get("current_playing"),
                        data.get("player_mode"),
                    )
            except Exception:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        if is_preview_ws:
            await hub.disconnect_preview(canonical_id, websocket)
        else:
            await hub.disconnect(canonical_id, websocket)


# ---------------------------------------------------------------------------
# Admin REST APIs — Screens & Groups
# ---------------------------------------------------------------------------

@app.get("/api/screens", dependencies=[Depends(auth.require_auth)])
async def api_list_screens():
    conn = db.get_conn()
    try:
        screens = db.list_all(conn, "screens", db.row_to_screen)
        shows_list = db.list_all(conn, "shows", db.row_to_show)
        shows_by_id = {s["id"]: s for s in shows_list}
        playlists_by_id = {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}
        media_by_id = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        named_schedules_by_id = {s["id"]: s for s in db.list_all(conn, "schedules", db.row_to_named_schedule)}
        rules_by_screen: Dict[str, List[Dict[str, Any]]] = {}
        rules_by_schedule: Dict[str, List[Dict[str, Any]]] = {}
        for row in conn.execute("SELECT * FROM schedule_rules ORDER BY priority DESC, id").fetchall():
            r = db.row_to_schedule(row)
            if r.get("schedule_id"):
                rules_by_schedule.setdefault(r["schedule_id"], []).append(r)
            else:
                rules_by_screen.setdefault(r["screen_id"], []).append(r)
        group_members: Dict[int, List[str]] = {}
        for grow in conn.execute("SELECT id, screen_ids_json FROM screen_groups").fetchall():
            if grow["id"] is not None:
                group_members[int(grow["id"])] = json.loads(grow["screen_ids_json"] or "[]")
        now_dt = datetime.now(scheduler.TZ)
        active_alerts = scheduler.get_active_alerts(conn, now_dt)
        preloaded = {
            "screens_by_id": {s["id"]: s for s in screens},
            "shows": shows_by_id,
            "playlists": playlists_by_id,
            "media": media_by_id,
            "named_schedules": named_schedules_by_id,
            "rules_by_screen": rules_by_screen,
            "rules_by_schedule": rules_by_schedule,
            "alerts": active_alerts,
            "group_members": group_members,
        }
        for sc in screens:
            sc["ws_connected"] = hub.is_connected(sc["id"])
            sc["status"] = "online" if (sc["ws_connected"] or db.is_recently_seen(sc.get("last_seen"))) else "offline"
            sh_name, sh_type = scheduler.describe_content_target(
                sc["default_show_id"], shows_by_id, playlists_by_id, media_by_id, named_schedules=named_schedules_by_id
            )
            sc["default_show_name"] = sh_name
            sc["default_content_type"] = sh_type
            ns_cnt = len(rules_by_schedule.get(sc["default_show_id"], [])) if sc.get("default_show_id") in named_schedules_by_id else 0
            sc["schedule_rule_count"] = len(rules_by_screen.get(sc["id"], [])) + ns_cnt
            manifest = scheduler.resolve_screen_state(conn, sc["id"], now=now_dt, preloaded=preloaded)
            if manifest:
                sc["active_mode"] = manifest["mode"]
                if manifest["mode"] == "alert" and manifest.get("alert"):
                    sc["active_show_name"] = f"ALERT: {manifest['alert']['headline']}"
                    sc["active_url"] = manifest["alert"]["url"]
                    sc["preview_thumb_url"] = None
                    sc["active_item_count"] = 1
                elif manifest["mode"] == "show" and manifest.get("show"):
                    sc["active_show_name"] = manifest["show"]["name"]
                    thumb_url = None
                    first_url = None
                    item_cnt = 0
                    for reg in manifest.get("regions") or []:
                        if reg.get("kind") == "playlist":
                            for it in reg.get("items") or []:
                                item_cnt += 1
                                if not thumb_url and it.get("type") in ("video", "image"):
                                    thumb_url = f"/media/{it['media_id']}/thumb"
                                if not first_url and it.get("type") == "url":
                                    first_url = it.get("url")
                        elif reg.get("kind") == "url":
                            item_cnt += 1
                            if not first_url:
                                first_url = reg.get("url")
                    sc["preview_thumb_url"] = thumb_url
                    sc["active_url"] = first_url
                    sc["active_item_count"] = item_cnt
                else:
                    sc["active_show_name"] = None
                    sc["preview_thumb_url"] = None
                    sc["active_url"] = None
                    sc["active_item_count"] = 0
            else:
                sc["active_mode"] = "idle"
                sc["active_show_name"] = None
                sc["preview_thumb_url"] = None
                sc["active_url"] = None
                sc["active_item_count"] = 0
        screens.sort(key=lambda s: s["name"].lower())
        return screens
    finally:
        conn.close()


class ScreenCreateBody(BaseModel):
    id: Optional[str] = None
    name: str
    ip: Optional[str] = None
    orientation: str = "landscape"
    resolution: str = "1920x1080"
    default_show_id: Optional[str] = None
    groups: List[str] = []


@app.post("/api/screens")
async def api_create_screen(body: ScreenCreateBody, user: dict = Depends(auth.require_mis)):
    sid = (body.id or f"screen_{uuid.uuid4().hex[:8]}").strip()
    if body.id is not None:
        try:
            sid = provisioner._validate_screen_id(sid)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
    clean_ip = (body.ip or "").strip() or None
    if clean_ip:
        try:
            clean_ip = str(ipaddress.ip_address(clean_ip))
        except ValueError:
            raise HTTPException(status_code=422, detail="Invalid IP address")
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        init_rot = "left" if (body.orientation == "portrait" or body.resolution in ("1080x1920", "2160x3840", "720x1280")) else "normal"
        init_orient = "portrait" if init_rot in ("left", "right") else body.orientation
        conn.execute(
            """INSERT INTO screens (id, name, ip, groups_json, resolution, orientation, rotation, default_show_id, online_at_export, player_mode, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'ondeck', 'offline')""",
            (sid, body.name.strip(), clean_ip, json.dumps(body.groups), body.resolution, init_orient, init_rot, body.default_show_id or None),
        )
        if body.groups:
            new_set = set(body.groups)
            for grow in conn.execute("SELECT key, screen_ids_json FROM screen_groups").fetchall():
                if grow["key"] in new_set:
                    members = set(json.loads(grow["screen_ids_json"] or "[]"))
                    members.add(sid)
                    conn.execute(
                        "UPDATE screen_groups SET screen_ids_json = ? WHERE key = ?",
                        (json.dumps(sorted(members)), grow["key"]),
                    )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "created", "Screen", body.name.strip(), clean_ip or "", actor=auth.format_actor(user))
        conn.commit()
        return db.find_screen(conn, sid)
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(status_code=409, detail=f"Screen ID '{sid}' already exists")
    finally:
        conn.close()


class ScreenUpdateBody(BaseModel):
    name: Optional[str] = None
    ip: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    default_show_id: Optional[str] = None
    orientation: Optional[str] = None
    resolution: Optional[str] = None
    rotation: Optional[str] = None
    sound_output: Optional[str] = None
    volume: Optional[int] = None
    muted: Optional[bool] = None
    overscan: Optional[Dict[str, Any]] = None
    network_config: Optional[Dict[str, Any]] = None
    player_mode: Optional[str] = None
    groups: Optional[List[str]] = None


@app.patch("/api/screens/{screen_id}")
async def api_update_screen(screen_id: str, body: ScreenUpdateBody, user: dict = Depends(auth.require_content_editor)):
    fields_set = body.model_fields_set if hasattr(body, "model_fields_set") else body.__fields_set__
    if user.get("role") != "mis" and (fields_set & ADMIN_ONLY_SCREEN_FIELDS):
        raise HTTPException(
            status_code=403,
            detail="Marketing users can only change a screen's assigned content (default_show_id). Screen settings require MIS access.",
        )
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        sc = db.find_screen(conn, screen_id)
        if not sc:
            raise HTTPException(status_code=404, detail="Screen not found")
        fields = []
        vals = []
        for col, val in [
            ("name", body.name),
            ("ip", body.ip),
            ("description", body.description),
            ("orientation", body.orientation),
            ("resolution", body.resolution),
            ("rotation", body.rotation),
            ("sound_output", body.sound_output),
            ("player_mode", body.player_mode),
        ]:
            if val is not None:
                if col == "ip" and str(val).strip():
                    try:
                        val = str(ipaddress.ip_address(str(val).strip()))
                    except ValueError:
                        raise HTTPException(status_code=422, detail="Invalid IP address")
                fields.append(f"{col} = ?")
                vals.append(val)
        if body.volume is not None:
            fields.append("volume = ?")
            vals.append(max(0, min(100, int(body.volume))))
        if body.muted is not None:
            fields.append("muted = ?")
            vals.append(1 if body.muted else 0)
        if body.tags is not None:
            fields.append("tags_json = ?")
            vals.append(json.dumps([str(t).strip() for t in body.tags if str(t).strip()]))
        if body.overscan is not None:
            fields.append("overscan_json = ?")
            vals.append(json.dumps(body.overscan))
        if body.network_config is not None:
            safe_net = {k: v for k, v in body.network_config.items() if "psk" not in k.lower() and "pass" not in k.lower() and "key" not in k.lower()}
            fields.append("network_config_json = ?")
            vals.append(json.dumps(safe_net))
        if "default_show_id" in fields_set:
            fields.append("default_show_id = ?")
            vals.append((body.default_show_id or "").strip() or None)
        if body.groups is not None:
            fields.append("groups_json = ?")
            vals.append(json.dumps(body.groups))
            # Sync membership inside screen_groups table
            new_set = set(body.groups)
            for grow in conn.execute("SELECT key, screen_ids_json FROM screen_groups").fetchall():
                gkey = grow["key"]
                members = set(json.loads(grow["screen_ids_json"] or "[]"))
                if gkey in new_set:
                    members.add(sc["id"])
                else:
                    members.discard(sc["id"])
                conn.execute(
                    "UPDATE screen_groups SET screen_ids_json = ? WHERE key = ?",
                    (json.dumps(sorted(members)), gkey),
                )
        if fields:
            vals.append(sc["id"])
            conn.execute(f"UPDATE screens SET {', '.join(fields)} WHERE id = ?", vals)
            db.bump_pending_changes(conn)
            db.log_activity(conn, "updated", "Screen", body.name or sc["name"], actor=auth.format_actor(user))
            conn.commit()
        updated = db.find_screen(conn, sc["id"])
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(status_code=409, detail="Screen update violated a uniqueness constraint")
    finally:
        conn.close()
    await hub.push_refresh(reason="screen_updated", target_screen_ids={sc["id"]})
    return updated


class InstallAgentBody(BaseModel):
    activate: bool = False


class SwitchModeBody(BaseModel):
    mode: Literal["ondeck", "yodeck"]


@app.get("/api/screens/{screen_id}/player-status")
async def api_screen_player_status(screen_id: str, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")

    res = await asyncio.to_thread(fleet.get_player_status, sc["ip"])
    if res.get("ok") and res.get("mode") in ("ondeck", "yodeck") and sc.get("player_mode") != res["mode"]:
        conn = db.get_conn()
        try:
            conn.execute("UPDATE screens SET player_mode = ? WHERE id = ?", (res["mode"], sc["id"]))
            conn.commit()
        finally:
            conn.close()
    return {"screen_id": sc["id"], "name": sc["name"], **res}


@app.post("/api/screens/{screen_id}/install-agent")
async def api_screen_install_agent(
    screen_id: str,
    body: InstallAgentBody = InstallAgentBody(),
    user: dict = Depends(auth.require_mis),
):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")

    device_token = secrets.token_hex(32)
    device_token_hash = hashlib.sha256(device_token.encode("utf-8")).hexdigest()
    try:
        res = await asyncio.to_thread(
            fleet.install_player_agent,
            sc["ip"],
            sc["id"],
            activate=body.activate,
            server_url=config.PUBLIC_URL,
            device_token=device_token,
            trust_if_missing=True,
        )
    except fleet.FleetBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("output") or f"Failed to install agent on {sc['ip']}")

    conn = db.get_conn()
    try:
        if res.get("mode") in ("ondeck", "yodeck"):
            conn.execute(
                "UPDATE screens SET player_mode = ?, device_token_hash = ? WHERE id = ?",
                (res["mode"], device_token_hash, sc["id"]),
            )
        else:
            conn.execute("UPDATE screens SET device_token_hash = ? WHERE id = ?", (device_token_hash, sc["id"]))
        db.log_activity(
            conn,
            "installed OnDeck agent",
            "Screen",
            sc["name"],
            f"{sc['ip']} (auth={res['auth']}, mode={res.get('mode')})",
            actor=auth.format_actor(user),
        )
        conn.commit()
    finally:
        conn.close()
    return {"screen_id": sc["id"], "name": sc["name"], **res}


@app.post("/api/screens/{screen_id}/trust-host-key")
async def api_screen_trust_host_key(screen_id: str, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")
    res = await asyncio.to_thread(fleet.record_pi_host_key, sc["ip"])
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("error") or f"Failed to record host key for {sc['ip']}")
    conn = db.get_conn()
    try:
        db.log_activity(
            conn,
            "pinned SSH host key",
            "Screen",
            sc["name"],
            f"{sc['ip']} ({res.get('keys_recorded', 0)} keys)",
            actor=auth.format_actor(user),
        )
        conn.commit()
    finally:
        conn.close()
    return {"screen_id": sc["id"], "name": sc["name"], **res}


@app.post("/api/screens/{screen_id}/switch-mode")
async def api_screen_switch_mode(
    screen_id: str,
    body: SwitchModeBody,
    user: dict = Depends(auth.require_mis),
):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")

    try:
        res = await asyncio.to_thread(fleet.switch_player_mode, sc["ip"], body.mode)
    except fleet.FleetBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if res.get("not_installed"):
        raise HTTPException(status_code=400, detail=res.get("output") or "OnDeck agent is not installed on this player yet.")
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("output") or f"Failed to switch {sc['ip']} to {body.mode}")

    new_mode = res.get("mode") if res.get("mode") in ("ondeck", "yodeck") else body.mode
    conn = db.get_conn()
    try:
        conn.execute("UPDATE screens SET player_mode = ? WHERE id = ?", (new_mode, sc["id"]))
        db.log_activity(
            conn,
            f"switched mode to {new_mode}",
            "Screen",
            sc["name"],
            f"{sc['ip']} (auth={res['auth']})",
            actor=auth.format_actor(user),
        )
        conn.commit()
    finally:
        conn.close()
    return {"screen_id": sc["id"], "name": sc["name"], **res}


@app.delete("/api/screens/{screen_id}")
async def api_delete_screen(screen_id: str, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
        if not sc:
            raise HTTPException(status_code=404, detail="Screen not found")
        sid = sc["id"]
        y_id = str(sc["yodeck_screen_id"]) if sc.get("yodeck_screen_id") is not None else None
        conn.execute("DELETE FROM screens WHERE id = ?", (sid,))
        conn.execute("DELETE FROM schedule_rules WHERE screen_id = ?", (sid,))
        for grow in conn.execute("SELECT key, screen_ids_json FROM screen_groups").fetchall():
            members = json.loads(grow["screen_ids_json"] or "[]")
            if sid in members:
                members = [m for m in members if m != sid]
                conn.execute(
                    "UPDATE screen_groups SET screen_ids_json = ? WHERE key = ?",
                    (json.dumps(members), grow["key"]),
                )
        for arow in conn.execute("SELECT id, target_screen_ids_json FROM emergency_alerts").fetchall():
            targets = json.loads(arow["target_screen_ids_json"] or "[]")
            drop = {sid} | ({y_id} if y_id else set())
            new_targets = [t for t in targets if str(t) not in drop]
            if len(new_targets) != len(targets):
                conn.execute(
                    "UPDATE emergency_alerts SET target_screen_ids_json = ? WHERE id = ?",
                    (json.dumps(new_targets), arow["id"]),
                )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Screen", sc["name"], sc.get("ip") or sid, actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    return {"deleted": sid, "name": sc["name"]}


@app.post("/api/screens/{screen_id}/push")
async def api_push_screen(screen_id: str, user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        sc = db.find_screen(conn, screen_id)
        if not sc:
            raise HTTPException(status_code=404, detail="Screen not found")
        conn.execute("UPDATE screens SET last_pushed = ? WHERE id = ?", (now_iso, sc["id"]))
        db.log_activity(conn, "pushed to", "Screen", sc["name"], sc.get("ip") or "", actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    sent = await hub.push_refresh(reason="manual_screen_push", target_screen_ids={sc["id"]})
    return {"status": "pushed", "screen_id": sc["id"], "ws_notified": sent, "last_pushed": now_iso}


class DeviceActionBody(BaseModel):
    command: Literal[
        "reload_player",
        "reboot",
        "shutdown",
        "display_on",
        "display_off",
        "clear_cache",
        "set_volume",
        "set_display",
        "set_network",
    ]
    volume: Optional[int] = None
    muted: Optional[bool] = None
    sound_output: Optional[str] = None
    rotation: Optional[Literal["normal", "left", "right", "inverted"]] = None
    resolution: Optional[str] = None
    ethernet_dhcp: Optional[bool] = True
    wifi_enabled: Optional[bool] = None
    wifi_ssid: Optional[str] = None
    wifi_mode: Optional[str] = "wpa"
    wifi_psk: Optional[str] = None
    use_default_wifi_psk: Optional[bool] = False
    wifi_hidden: Optional[bool] = False
    wifi_5ghz: Optional[bool] = True
    ntp_servers: Optional[str] = None


@app.get("/api/screens/{screen_id}/wifi-scan")
async def api_screen_wifi_scan(screen_id: str, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")
    res = await asyncio.to_thread(fleet.scan_wifi, sc["ip"])
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("output") or "Wi-Fi scan failed")
    return {"screen_id": sc["id"], "name": sc["name"], **res}


@app.get("/api/screens/{screen_id}/device-info")
async def api_screen_device_info(screen_id: str, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")

    res = await asyncio.to_thread(fleet.get_device_info, sc["ip"])
    if res.get("ok"):
        updates: List[str] = []
        params: List[Any] = []
        if res.get("mode") in ("ondeck", "yodeck") and sc.get("player_mode") != res["mode"]:
            updates.append("player_mode = ?")
            params.append(res["mode"])
        live_rot = str((res.get("info") or {}).get("display_rotation") or "").strip().lower()
        if live_rot in ("normal", "left", "right", "inverted"):
            live_orient = "portrait" if live_rot in ("left", "right") else "landscape"
            if (sc.get("rotation") or "normal") != live_rot or (sc.get("orientation") or "landscape") != live_orient:
                updates.append("rotation = ?")
                params.append(live_rot)
                updates.append("orientation = ?")
                params.append(live_orient)
        if updates:
            params.append(sc["id"])
            conn = db.get_conn()
            try:
                conn.execute(f"UPDATE screens SET {', '.join(updates)} WHERE id = ?", tuple(params))
                conn.commit()
            finally:
                conn.close()
    return {"screen_id": sc["id"], "name": sc["name"], **res}


@app.post("/api/screens/{screen_id}/device-action")
async def api_screen_device_action(
    screen_id: str,
    body: DeviceActionBody,
    user: dict = Depends(auth.require_mis),
):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")

    if body.command == "set_volume" and (body.volume is None or not (0 <= body.volume <= 100)):
        raise HTTPException(status_code=422, detail="volume must be between 0 and 100")

    resolved_psk = ""
    if body.command == "set_network" and body.wifi_enabled is True:
        if body.wifi_psk and body.wifi_psk.strip():
            resolved_psk = body.wifi_psk.strip()
        elif body.use_default_wifi_psk and config.WIFI_PSK:
            resolved_psk = config.WIFI_PSK

    try:
        res = await asyncio.to_thread(
            fleet.run_device_action,
            sc["ip"],
            body.command,
            volume=body.volume,
            muted=body.muted,
            sound_output=body.sound_output,
            rotation=body.rotation,
            resolution=body.resolution,
            ethernet_dhcp=body.ethernet_dhcp,
            wifi_enabled=body.wifi_enabled,
            wifi_ssid=body.wifi_ssid,
            wifi_mode=body.wifi_mode,
            wifi_psk=resolved_psk,
            wifi_hidden=body.wifi_hidden,
            wifi_5ghz=body.wifi_5ghz,
            ntp_servers=body.ntp_servers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except fleet.FleetBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("output") or f"Command {body.command} failed on {sc['ip']}")

    conn = db.get_conn()
    try:
        details = sc["ip"]
        if body.command == "set_network":
            details = f"{sc['ip']} (wifi={'on' if body.wifi_enabled else 'off' if body.wifi_enabled is False else 'unchanged'}, ssid={body.wifi_ssid or ''}, dhcp=auto)"
            safe_net = {
                "ethernet_dhcp": True if body.ethernet_dhcp is None else bool(body.ethernet_dhcp),
                "wifi_enabled": bool(body.wifi_enabled) if body.wifi_enabled is not None else sc.get("network_config", {}).get("wifi_enabled", False),
                "wifi_ssid": (body.wifi_ssid or "").strip(),
                "wifi_mode": (body.wifi_mode or "wpa").strip().lower(),
                "wifi_hidden": bool(body.wifi_hidden),
                "wifi_5ghz": True if body.wifi_5ghz is None else bool(body.wifi_5ghz),
                "ntp_servers": (body.ntp_servers or "").strip(),
            }
            conn.execute("UPDATE screens SET network_config_json = ? WHERE id = ?", (json.dumps(safe_net), sc["id"]))
        elif body.command == "set_volume":
            eff_muted = bool(body.muted) or (body.volume == 0)
            eff_out = body.sound_output or ("muted" if eff_muted else "auto")
            conn.execute(
                "UPDATE screens SET muted = ?, volume = ?, sound_output = ? WHERE id = ?",
                (1 if eff_muted else 0, 0 if eff_muted else int(body.volume or 0), eff_out, sc["id"]),
            )
        elif body.command == "set_display":
            if body.rotation:
                orient = "portrait" if body.rotation in ("left", "right") else "landscape"
                conn.execute("UPDATE screens SET rotation = ?, orientation = ? WHERE id = ?", (body.rotation, orient, sc["id"]))
            if body.resolution:
                conn.execute("UPDATE screens SET resolution = ? WHERE id = ?", (body.resolution, sc["id"]))
        db.log_activity(conn, f"ran {body.command}", "Screen", sc["name"], details, actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    return {"screen_id": sc["id"], "name": sc["name"], "command": body.command, **res}


@app.get("/api/screens/{screen_id}/screenshot")
async def api_screen_screenshot(screen_id: str, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        sc = db.find_screen(conn, screen_id)
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Screen not found")
    if not sc.get("ip"):
        raise HTTPException(status_code=400, detail="Screen does not have an IP address configured")

    res = await asyncio.to_thread(fleet.capture_screenshot, sc["ip"])
    if not res.get("ok") or not res.get("png_bytes"):
        raise HTTPException(status_code=502, detail=res.get("output") or "Screenshot capture failed")
    return Response(content=res["png_bytes"], media_type="image/png", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Admin REST APIs — New Pi SD Card Provisioning (MIS-only)
# ---------------------------------------------------------------------------

class ProvisionBundleBody(BaseModel):
    create_screen: bool = True
    screen_id: Optional[str] = None
    name: str = ""
    orientation: Literal["landscape", "portrait"] = "landscape"
    rotation: Literal["normal", "left", "right", "inverted"] = "normal"
    resolution: str = "1920x1080"
    default_show_id: Optional[str] = None
    groups: List[str] = []
    hostname: Optional[str] = None
    network_mode: Literal["ethernet", "wifi"] = "ethernet"
    wifi_ssid: str = ""
    wifi_psk: Optional[str] = None
    use_default_wifi_psk: bool = True
    static_ip: Optional[str] = None
    gateway: Optional[str] = None
    dns: Optional[str] = None
    admin_user: str = "ondeck"
    admin_password: Optional[str] = None
    snmp_location: Optional[str] = None
    snmp_name: Optional[str] = None


@app.get("/api/provision/defaults")
async def api_provision_defaults(user: dict = Depends(auth.require_mis)):
    return {
        "server_url": config.PUBLIC_URL,
        "timezone": config.TIMEZONE,
        "default_ssid": config.DEFAULT_WIFI_SSID,
        "has_default_wifi_psk": bool(config.WIFI_PSK),
        "default_admin_user": "ondeck",
        "jump_host": config.JUMP_HOST,
        "admin_key_present": bool(config.ADMIN_SSH_PUBKEY),
        "librenms_key_present": bool(config.ADMIN_SSH_PUBKEY),
    }


@app.post("/api/provision/bundle")
async def api_provision_bundle(body: ProvisionBundleBody, user: dict = Depends(auth.require_mis)):
    resolved_psk = ""
    if body.network_mode == "wifi":
        if body.wifi_psk and body.wifi_psk.strip():
            resolved_psk = body.wifi_psk.strip()
        elif body.use_default_wifi_psk and config.WIFI_PSK:
            resolved_psk = config.WIFI_PSK
        else:
            raise HTTPException(
                status_code=400,
                detail="Wi-Fi PSK is required when Wi-Fi mode is selected (no default PSK configured on server).",
            )

    # Pre-validate all inputs before touching SQLite
    raw_sid = (body.screen_id or "").strip()
    if raw_sid:
        try:
            raw_sid = provisioner._validate_screen_id(raw_sid)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    raw_static_ip = (body.static_ip or "").strip()
    db_ip: Optional[str] = None
    if raw_static_ip:
        try:
            provisioner._validate_ip_or_cidr(raw_static_ip, "static_ip", allow_cidr=True)
            db_ip = raw_static_ip.split("/", 1)[0]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if (body.gateway or "").strip():
        try:
            provisioner._validate_ip_or_cidr(body.gateway.strip(), "gateway", allow_cidr=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if (body.dns or "").strip():
        try:
            provisioner._validate_dns_list(body.dns.strip())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    conn = db.get_conn()
    try:
        creating = body.create_screen or not raw_sid
        if creating:
            screen_name = (body.name or "").strip()
            if not screen_name:
                raise HTTPException(status_code=400, detail="Screen name is required to create a new player.")
            sid = raw_sid or f"screen_{uuid.uuid4().hex[:8]}"
            hostname_val = (body.hostname or "").strip() or provisioner.slugify_hostname(screen_name)
        else:
            existing_sc = db.find_screen(conn, raw_sid)
            if not existing_sc:
                raise HTTPException(status_code=404, detail="Screen not found")
            sid = existing_sc["id"]
            screen_name = existing_sc["name"]
            hostname_val = (body.hostname or "").strip() or provisioner.slugify_hostname(screen_name)

        try:
            hostname_val = provisioner.validate_hostname(hostname_val)
            admin_user_val = provisioner.validate_admin_user(body.admin_user)
            sanitize.validate_http_url(config.PUBLIC_URL, allow_empty=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        device_token = secrets.token_urlsafe(32)
        device_token_hash = hashlib.sha256(device_token.encode("utf-8")).hexdigest()

        bundle_cfg = {
            "screen_id": sid,
            "name": screen_name,
            "hostname": hostname_val,
            "orientation": body.orientation if creating else (existing_sc.get("orientation") or body.orientation),
            "rotation": body.rotation,
            "resolution": body.resolution if creating else (existing_sc.get("resolution") or body.resolution),
            "network_mode": body.network_mode,
            "wifi_ssid": (body.wifi_ssid or config.DEFAULT_WIFI_SSID).strip(),
            "wifi_psk": resolved_psk,
            "static_ip": raw_static_ip,
            "gateway": (body.gateway or "").strip(),
            "dns": (body.dns or "").strip(),
            "admin_user": admin_user_val,
            "admin_password": body.admin_password or "",
            "snmp_location": (body.snmp_location or screen_name).strip(),
            "snmp_name": (body.snmp_name or hostname_val).strip(),
            "server_url": config.PUBLIC_URL,
            "timezone": config.TIMEZONE,
            "device_token": device_token,
        }

        try:
            zip_bytes = await asyncio.to_thread(provisioner.build_windows_bundle_zip, bundle_cfg)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        db.begin_immediate(conn)
        if creating:
            conn.execute(
                """INSERT INTO screens (id, name, ip, groups_json, resolution, orientation, default_show_id, online_at_export, player_mode, status, device_token_hash)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'ondeck', 'offline', ?)""",
                (
                    sid,
                    screen_name,
                    db_ip,
                    json.dumps(body.groups),
                    (body.resolution or "1920x1080").strip(),
                    body.orientation,
                    body.default_show_id or None,
                    device_token_hash,
                ),
            )
            if body.groups:
                new_set = set(body.groups)
                for grow in conn.execute("SELECT key, screen_ids_json FROM screen_groups").fetchall():
                    if grow["key"] in new_set:
                        members = set(json.loads(grow["screen_ids_json"] or "[]"))
                        members.add(sid)
                        conn.execute(
                            "UPDATE screen_groups SET screen_ids_json = ? WHERE key = ?",
                            (json.dumps(sorted(members)), grow["key"]),
                        )
            db.bump_pending_changes(conn)
            db.log_activity(conn, "created", "Screen", screen_name, "via Pi Provisioner", actor=auth.format_actor(user))
        else:
            conn.execute("UPDATE screens SET device_token_hash = ? WHERE id = ?", (device_token_hash, sid))

        db.log_activity(
            conn,
            "generated Pi provisioning bundle",
            "Screen",
            screen_name,
            f"host={hostname_val}, net={body.network_mode}, orient={bundle_cfg['orientation']}",
            actor=auth.format_actor(user),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(status_code=409, detail=f"Screen ID '{raw_sid}' already exists")
    finally:
        conn.close()

    dl_name = f"OnDeck-Provision-{hostname_val}.zip"
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{dl_name}"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/groups", dependencies=[Depends(auth.require_auth)])
async def api_list_groups():
    conn = db.get_conn()
    try:
        return db.list_all(conn, "screen_groups", db.row_to_group)
    finally:
        conn.close()


class GroupCreateBody(BaseModel):
    key: Optional[str] = None
    id: Optional[int] = None
    name: str
    description: str = ""
    screen_ids: List[str] = []


@app.post("/api/groups")
async def api_create_group(body: GroupCreateBody, user: dict = Depends(auth.require_mis)):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Group name is required")
    gkey = (body.key or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")).strip()
    if not _GROUP_KEY_RE.match(gkey):
        raise HTTPException(status_code=422, detail="Group key must match [a-z0-9][a-z0-9_-]*")
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        if body.id is not None:
            gid = int(body.id)
        else:
            row_max = conn.execute("SELECT COALESCE(MAX(id), 2000) + 1 AS next_id FROM screen_groups").fetchone()
            gid = int(row_max["next_id"])
        conn.execute(
            """INSERT INTO screen_groups (key, id, name, description, screen_ids_json)
               VALUES (?, ?, ?, ?, ?)""",
            (gkey, gid, name, body.description.strip(), json.dumps(body.screen_ids)),
        )
        if body.screen_ids:
            member_set = set(body.screen_ids)
            for sc in db.list_all(conn, "screens", db.row_to_screen):
                if sc["id"] in member_set:
                    gs = set(sc.get("groups") or [])
                    gs.add(gkey)
                    conn.execute("UPDATE screens SET groups_json = ? WHERE id = ?", (json.dumps(sorted(gs)), sc["id"]))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "created", "Group", name, f"{len(body.screen_ids)} screens", actor=auth.format_actor(user))
        conn.commit()
        return db.row_to_group(conn.execute("SELECT * FROM screen_groups WHERE key = ?", (gkey,)).fetchone())
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(status_code=409, detail=f"Group '{gkey}' already exists")
    finally:
        conn.close()


class GroupUpdateBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    screen_ids: Optional[List[str]] = None


@app.put("/api/groups/{group_key}")
async def api_update_group(group_key: str, body: GroupUpdateBody, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM screen_groups WHERE key = ?", (group_key,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Group not found")
        g = db.row_to_group(row)
        new_name = body.name if body.name is not None else g["name"]
        new_desc = body.description if body.description is not None else g["description"]
        new_sids = body.screen_ids if body.screen_ids is not None else g["screen_ids"]
        conn.execute(
            "UPDATE screen_groups SET name = ?, description = ?, screen_ids_json = ? WHERE key = ?",
            (new_name, new_desc, json.dumps(new_sids), group_key),
        )
        if body.screen_ids is not None:
            member_set = set(new_sids)
            for sc in db.list_all(conn, "screens", db.row_to_screen):
                gs = set(sc.get("groups") or [])
                if sc["id"] in member_set:
                    gs.add(group_key)
                else:
                    gs.discard(group_key)
                conn.execute("UPDATE screens SET groups_json = ? WHERE id = ?", (json.dumps(sorted(gs)), sc["id"]))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "updated", "Group", new_name, f"{len(new_sids)} screens", actor=auth.format_actor(user))
        conn.commit()
        return db.row_to_group(conn.execute("SELECT * FROM screen_groups WHERE key = ?", (group_key,)).fetchone())
    finally:
        conn.close()


@app.delete("/api/groups/{group_key}")
async def api_delete_group(group_key: str, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM screen_groups WHERE key = ?", (group_key,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Group not found")
        gname = row["name"]
        conn.execute("DELETE FROM screen_groups WHERE key = ?", (group_key,))
        for sc in db.list_all(conn, "screens", db.row_to_screen):
            gs = sc.get("groups") or []
            if group_key in gs:
                new_gs = [x for x in gs if x != group_key]
                conn.execute("UPDATE screens SET groups_json = ? WHERE id = ?", (json.dumps(new_gs), sc["id"]))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Group", gname, actor=auth.format_actor(user))
        conn.commit()
        return {"deleted": group_key}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Admin REST APIs — Playlists
# ---------------------------------------------------------------------------

def _enrich_playlist(pl: Dict[str, Any], media_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    for it in pl["items"]:
        m = media_map.get(it["media_id"])
        if m:
            it["name"] = m["name"]
            it["media_type"] = m["type"]
            it["valid_after"] = m.get("valid_after")
            it["valid_before"] = m.get("valid_before")
            it["valid_slots"] = m.get("valid_slots")
            it["media_duration"] = m.get("duration")
            it["thumb_url"] = f"/media/{m['id']}/thumb" if m["type"] in ("video", "image") else None
    return pl


@app.get("/api/playlists", dependencies=[Depends(auth.require_auth)])
async def api_list_playlists():
    conn = db.get_conn()
    try:
        pls = db.list_all(conn, "playlists", db.row_to_playlist)
        media_map = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        for p in pls:
            _enrich_playlist(p, media_map)
        pls.sort(key=lambda x: x["name"].lower())
        return pls
    finally:
        conn.close()


VALID_TRANSITIONS = {"none", "fade", "dip_to_black", "slide_left", "slide_right", "slide_up", "zoom"}


def _normalize_transition(t_type: Optional[str], t_ms: Optional[int], default_type: str = "fade", default_ms: int = 500):
    eff_type = (t_type if t_type is not None else default_type).strip().lower()
    if eff_type not in VALID_TRANSITIONS:
        raise HTTPException(status_code=422, detail=f"Invalid transition type: {eff_type!r}")
    if eff_type == "none":
        return eff_type, 0
    raw_ms = default_ms if t_ms is None else int(t_ms)
    eff_ms = max(0, min(5000, raw_ms))
    return eff_type, eff_ms


def _normalize_playlist_items(conn, raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    media_types = {r["id"]: r["type"] for r in conn.execute("SELECT id, type FROM media").fetchall()}
    is_multi = len(raw_items) > 1
    out = []
    for idx, it in enumerate(raw_items):
        if not isinstance(it, dict) or not str(it.get("media_id") or "").strip():
            raise HTTPException(status_code=422, detail=f"Playlist item at index {idx} is missing media_id")
        mid = str(it["media_id"]).strip()
        mtype = (media_types.get(mid) or it.get("type") or "image").lower()
        try:
            dur = int(it.get("duration", -1))
        except (TypeError, ValueError):
            dur = -1
        if is_multi and dur <= 0:
            if mtype == "url":
                dur = 15
            elif mtype == "image":
                dur = 10
        out.append({
            "order": idx,
            "media_id": mid,
            "type": it.get("type") or ("anyvideo" if mtype == "video" else mtype),
            "duration": dur,
        })
    return out


class PlaylistCreateBody(BaseModel):
    id: Optional[str] = None
    name: str
    shuffle: bool = False
    type: str = "mixed"
    transition_type: str = "fade"
    transition_duration_ms: int = 500
    items: List[Dict[str, Any]] = []


@app.post("/api/playlists")
async def api_create_playlist(body: PlaylistCreateBody, user: dict = Depends(auth.require_content_editor)):
    pid = (body.id or f"playlist_local_{uuid.uuid4().hex[:8]}").strip()
    t_type, t_ms = _normalize_transition(body.transition_type, body.transition_duration_ms, "fade", 500)
    conn = db.get_conn()
    try:
        items = _normalize_playlist_items(conn, body.items)
        conn.execute(
            "INSERT INTO playlists (id, name, shuffle, type, transition_type, transition_duration_ms, items_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pid, body.name, 1 if body.shuffle else 0, body.type, t_type, t_ms, json.dumps(items)),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "created", "Playlist", body.name, f"{len(items)} items, transition={t_type}/{t_ms}ms", actor=auth.format_actor(user))
        conn.commit()
        pl = db.row_to_playlist(conn.execute("SELECT * FROM playlists WHERE id = ?", (pid,)).fetchone())
        media_map = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        return _enrich_playlist(pl, media_map)
    finally:
        conn.close()


class PlaylistUpdateBody(BaseModel):
    name: Optional[str] = None
    shuffle: Optional[bool] = None
    transition_type: Optional[str] = None
    transition_duration_ms: Optional[int] = None
    items: Optional[List[Dict[str, Any]]] = None


@app.put("/api/playlists/{playlist_id}")
async def api_update_playlist(playlist_id: str, body: PlaylistUpdateBody, user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Playlist not found")
        pl = db.row_to_playlist(row)
        new_name = body.name if body.name is not None else pl["name"]
        new_shuffle = body.shuffle if body.shuffle is not None else pl["shuffle"]
        new_t_type, new_t_ms = _normalize_transition(
            body.transition_type if body.transition_type is not None else pl.get("transition_type", "fade"),
            body.transition_duration_ms if body.transition_duration_ms is not None else pl.get("transition_duration_ms", 500),
            "fade",
            500,
        )
        if body.items is not None:
            new_items = _normalize_playlist_items(conn, body.items)
        else:
            new_items = _normalize_playlist_items(conn, pl["items"])
        conn.execute(
            "UPDATE playlists SET name = ?, shuffle = ?, transition_type = ?, transition_duration_ms = ?, items_json = ? WHERE id = ?",
            (new_name, 1 if new_shuffle else 0, new_t_type, new_t_ms, json.dumps(new_items), playlist_id),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "updated", "Playlist", new_name, f"{len(new_items)} items, transition={new_t_type}/{new_t_ms}ms", actor=auth.format_actor(user))
        conn.commit()
        updated = db.row_to_playlist(conn.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,)).fetchone())
        media_map = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        _enrich_playlist(updated, media_map)
    finally:
        conn.close()
    await hub.push_refresh(reason=f"playlist_updated:{playlist_id}")
    return updated


@app.delete("/api/playlists/{playlist_id}")
async def api_delete_playlist(playlist_id: str, force: bool = Query(default=False), user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Playlist not found")
        pname = row["name"]
        refs = []
        for sh in db.list_all(conn, "shows", db.row_to_show):
            if any(r.get("playlist_id") == playlist_id for r in sh["regions"]):
                refs.append({"id": sh["id"], "name": sh["name"]})
        sched_refs = [
            {"id": r["id"], "name": r["name"]}
            for r in conn.execute("SELECT id, name FROM schedule_rules WHERE show_id = ?", (playlist_id,)).fetchall()
        ]
        screen_refs = [
            {"id": r["id"], "name": r["name"]}
            for r in conn.execute("SELECT id, name FROM screens WHERE default_show_id = ?", (playlist_id,)).fetchall()
        ]
        if (refs or sched_refs or screen_refs) and not force:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Playlist is in use by layout(s), schedule(s), or screen(s)",
                    "shows": refs,
                    "schedules": sched_refs,
                    "screens": screen_refs,
                },
            )
        if refs and force:
            for sh in db.list_all(conn, "shows", db.row_to_show):
                new_regs = [r for r in sh["regions"] if r.get("playlist_id") != playlist_id]
                if len(new_regs) != len(sh["regions"]):
                    conn.execute("UPDATE shows SET regions_json = ? WHERE id = ?", (json.dumps(new_regs), sh["id"]))
        if force and sched_refs:
            conn.execute("DELETE FROM schedule_rules WHERE show_id = ?", (playlist_id,))
        if force and screen_refs:
            conn.execute("UPDATE screens SET default_show_id = NULL WHERE default_show_id = ?", (playlist_id,))
        conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Playlist", pname, actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    await hub.push_refresh(reason=f"playlist_deleted:{playlist_id}")
    return {"deleted": playlist_id}


# ---------------------------------------------------------------------------
# Admin REST APIs — Shows / Layouts
# ---------------------------------------------------------------------------

@app.get("/api/layout-templates", dependencies=[Depends(auth.require_auth)])
async def api_list_layout_templates():
    return templates_catalog.get_layout_templates()


@app.get("/api/shows", dependencies=[Depends(auth.require_auth)])
async def api_list_shows():
    conn = db.get_conn()
    try:
        shows = db.list_all(conn, "shows", db.row_to_show)
        shows.sort(key=lambda x: x["name"].lower())
        return shows
    finally:
        conn.close()


def _sanitize_regions(raw_regions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    try:
        return [sanitize.sanitize_region(r) for r in raw_regions]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid layout region: {exc}")


class ShowCreateBody(BaseModel):
    id: Optional[str] = None
    name: str
    canvas_width: Optional[int] = 1920
    canvas_height: Optional[int] = 1080
    background_color: Optional[str] = "#000000"
    regions: List[Dict[str, Any]] = []


@app.post("/api/shows")
async def api_create_show(body: ShowCreateBody, user: dict = Depends(auth.require_content_editor)):
    shid = (body.id or f"show_local_{uuid.uuid4().hex[:8]}").strip()
    bg = (body.background_color or "#000000").strip() or "#000000"
    clean_regions = _sanitize_regions(body.regions)
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        conn.execute(
            "INSERT INTO shows (id, name, canvas_width, canvas_height, background_color, regions_json) VALUES (?, ?, ?, ?, ?, ?)",
            (shid, body.name, body.canvas_width, body.canvas_height, bg, json.dumps(clean_regions)),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "created", "Layout", body.name, actor=auth.format_actor(user))
        conn.commit()
        return db.row_to_show(conn.execute("SELECT * FROM shows WHERE id = ?", (shid,)).fetchone())
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(status_code=409, detail=f"Show ID '{shid}' already exists")
    finally:
        conn.close()


class ShowUpdateBody(BaseModel):
    name: Optional[str] = None
    canvas_width: Optional[int] = None
    canvas_height: Optional[int] = None
    background_color: Optional[str] = None
    regions: Optional[List[Dict[str, Any]]] = None


@app.put("/api/shows/{show_id}")
async def api_update_show(show_id: str, body: ShowUpdateBody, user: dict = Depends(auth.require_content_editor)):
    clean_regions = _sanitize_regions(body.regions) if body.regions is not None else None
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Show/layout not found")
        sh = db.row_to_show(row)
        new_name = body.name if body.name is not None else sh["name"]
        new_cw = body.canvas_width if body.canvas_width is not None else sh["canvas_width"]
        new_ch = body.canvas_height if body.canvas_height is not None else sh["canvas_height"]
        new_bg = (body.background_color.strip() or "#000000") if body.background_color is not None else (sh.get("background_color") or "#000000")
        new_regs = clean_regions if clean_regions is not None else sh["regions"]
        conn.execute(
            "UPDATE shows SET name = ?, canvas_width = ?, canvas_height = ?, background_color = ?, regions_json = ? WHERE id = ?",
            (new_name, new_cw, new_ch, new_bg, json.dumps(new_regs), show_id),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "updated", "Layout", new_name, f"{len(new_regs)} region(s)", actor=auth.format_actor(user))
        conn.commit()
        updated = db.row_to_show(conn.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone())
    finally:
        conn.close()
    await hub.push_refresh(reason=f"show_updated:{show_id}")
    return updated


@app.delete("/api/shows/{show_id}")
async def api_delete_show(show_id: str, user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM shows WHERE id = ?", (show_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Show/layout not found")
        sname = row["name"]
        conn.execute("DELETE FROM shows WHERE id = ?", (show_id,))
        conn.execute("UPDATE screens SET default_show_id = NULL WHERE default_show_id = ?", (show_id,))
        conn.execute("DELETE FROM schedule_rules WHERE show_id = ?", (show_id,))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Layout", sname, actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    await hub.push_refresh(reason=f"show_deleted:{show_id}")
    return {"deleted": show_id}


# ---------------------------------------------------------------------------
# Admin REST APIs — Schedules
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Admin REST APIs — Named Reusable Schedules (assignable under Screen Content)
# ---------------------------------------------------------------------------

def _enrich_named_schedule(conn: sqlite3.Connection, row: sqlite3.Row, shows_map, playlists_map, media_map) -> Dict[str, Any]:
    ns = db.row_to_named_schedule(row)
    fname, ftype = scheduler.describe_content_target(ns.get("filler_show_id"), shows_map, playlists_map, media_map)
    ns["filler_show_name"] = fname
    ns["filler_content_type"] = ftype
    ns["rule_count"] = conn.execute("SELECT COUNT(*) FROM schedule_rules WHERE schedule_id = ?", (ns["id"],)).fetchone()[0]
    assigned = conn.execute("SELECT id, name FROM screens WHERE default_show_id = ? ORDER BY name", (ns["id"],)).fetchall()
    ns["screen_count"] = len(assigned)
    ns["assigned_screen_names"] = [r["name"] for r in assigned]
    return ns


@app.get("/api/named-schedules", dependencies=[Depends(auth.require_auth)])
async def api_list_named_schedules():
    conn = db.get_conn()
    try:
        shows_map = {s["id"]: s for s in db.list_all(conn, "shows", db.row_to_show)}
        playlists_map = {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}
        media_map = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        rows = conn.execute("SELECT * FROM schedules ORDER BY LOWER(name), id").fetchall()
        return [_enrich_named_schedule(conn, r, shows_map, playlists_map, media_map) for r in rows]
    finally:
        conn.close()


class NamedScheduleBody(BaseModel):
    id: Optional[str] = None
    name: str
    filler_show_id: Optional[str] = None


@app.post("/api/named-schedules")
async def api_create_named_schedule(body: NamedScheduleBody, user: dict = Depends(auth.require_content_editor)):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Schedule name is required")
    sid = (body.id or f"sched_{uuid.uuid4().hex[:8]}").strip()
    filler_id = (body.filler_show_id or "").strip() or None
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        if filler_id and not _content_target_exists(conn, filler_id):
            raise HTTPException(status_code=404, detail="Filler content item not found")
        conn.execute(
            "INSERT INTO schedules (id, name, filler_show_id) VALUES (?, ?, ?)",
            (sid, name, filler_id),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "created", "Schedule", name, actor=auth.format_actor(user))
        conn.commit()
        shows_map = {s["id"]: s for s in db.list_all(conn, "shows", db.row_to_show)}
        playlists_map = {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}
        media_map = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (sid,)).fetchone()
        return _enrich_named_schedule(conn, row, shows_map, playlists_map, media_map)
    except sqlite3.IntegrityError:
        conn.rollback()
        raise HTTPException(status_code=409, detail=f"Schedule ID '{sid}' already exists")
    finally:
        conn.close()


class NamedScheduleUpdateBody(BaseModel):
    name: Optional[str] = None
    filler_show_id: Optional[str] = None


@app.patch("/api/named-schedules/{sched_id}")
async def api_update_named_schedule(sched_id: str, body: NamedScheduleUpdateBody, user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (sched_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Schedule not found")
        fields_set = getattr(body, "model_fields_set", getattr(body, "__fields_set__", set()))
        new_name = body.name.strip() if ("name" in fields_set and body.name is not None) else row["name"]
        if not new_name:
            raise HTTPException(status_code=422, detail="Schedule name cannot be empty")
        new_filler = ((body.filler_show_id or "").strip() or None) if "filler_show_id" in fields_set else row["filler_show_id"]
        if new_filler and not _content_target_exists(conn, new_filler):
            raise HTTPException(status_code=404, detail="Filler content item not found")
        conn.execute(
            "UPDATE schedules SET name = ?, filler_show_id = ? WHERE id = ?",
            (new_name, new_filler, sched_id),
        )
        target_screens = {r["id"] for r in conn.execute("SELECT id FROM screens WHERE default_show_id = ?", (sched_id,)).fetchall()}
        db.bump_pending_changes(conn)
        db.log_activity(conn, "updated", "Schedule", new_name, actor=auth.format_actor(user))
        conn.commit()
        shows_map = {s["id"]: s for s in db.list_all(conn, "shows", db.row_to_show)}
        playlists_map = {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}
        media_map = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        updated = _enrich_named_schedule(conn, conn.execute("SELECT * FROM schedules WHERE id = ?", (sched_id,)).fetchone(), shows_map, playlists_map, media_map)
    finally:
        conn.close()
    if target_screens:
        await hub.push_refresh(reason="named_schedule_updated", target_screen_ids=target_screens)
    return updated


@app.delete("/api/named-schedules/{sched_id}")
async def api_delete_named_schedule(sched_id: str, user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (sched_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Schedule not found")
        sname = row["name"]
        target_screens = {r["id"] for r in conn.execute("SELECT id FROM screens WHERE default_show_id = ?", (sched_id,)).fetchall()}
        conn.execute("DELETE FROM schedule_rules WHERE schedule_id = ?", (sched_id,))
        conn.execute("UPDATE screens SET default_show_id = NULL WHERE default_show_id = ?", (sched_id,))
        conn.execute("DELETE FROM schedules WHERE id = ?", (sched_id,))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Schedule", sname, actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    if target_screens:
        await hub.push_refresh(reason="named_schedule_deleted", target_screen_ids=target_screens)
    return {"deleted": sched_id}


def _screens_using_schedule(conn: sqlite3.Connection, schedule_id: Optional[str], fallback_screen_id: Optional[str]) -> set:
    if schedule_id:
        return {r["id"] for r in conn.execute("SELECT id FROM screens WHERE default_show_id = ?", (schedule_id,)).fetchall()}
    return {fallback_screen_id} if fallback_screen_id else set()


@app.get("/api/schedules", dependencies=[Depends(auth.require_auth)])
async def api_list_schedules(screen_id: Optional[str] = None, schedule_id: Optional[str] = None):
    conn = db.get_conn()
    try:
        if schedule_id:
            rows = conn.execute("SELECT * FROM schedule_rules WHERE schedule_id = ? ORDER BY priority DESC, id", (schedule_id,)).fetchall()
        elif screen_id:
            rows = conn.execute("SELECT * FROM schedule_rules WHERE screen_id = ? AND schedule_id IS NULL ORDER BY priority DESC, id", (screen_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM schedule_rules ORDER BY screen_id, priority DESC, id").fetchall()
        rules = [db.row_to_schedule(r) for r in rows]
        screens = {s["id"]: s["name"] for s in db.list_all(conn, "screens", db.row_to_screen)}
        named_schedules_map = {s["id"]: s for s in db.list_all(conn, "schedules", db.row_to_named_schedule)}
        shows_map = {s["id"]: s for s in db.list_all(conn, "shows", db.row_to_show)}
        playlists_map = {p["id"]: p for p in db.list_all(conn, "playlists", db.row_to_playlist)}
        media_map = {m["id"]: m for m in db.list_all(conn, "media", db.row_to_media)}
        for r in rules:
            if r.get("schedule_id") and r["schedule_id"] in named_schedules_map:
                r["screen_name"] = named_schedules_map[r["schedule_id"]]["name"]
            else:
                r["screen_name"] = screens.get(r["screen_id"], r["screen_id"])
            t_name, t_type = scheduler.describe_content_target(r["show_id"], shows_map, playlists_map, media_map)
            r["show_name"] = t_name or r["show_id"]
            r["content_type"] = t_type or "layout"
        return rules
    finally:
        conn.close()


def _content_target_exists(conn: sqlite3.Connection, target_id: str) -> bool:
    tid = (target_id or "").strip()
    if not tid:
        return False
    for tbl in ("shows", "playlists", "media"):
        if conn.execute(f"SELECT 1 FROM {tbl} WHERE id = ?", (tid,)).fetchone():
            return True
    return False


class ScheduleCreateBody(BaseModel):
    screen_id: Optional[str] = None
    schedule_id: Optional[str] = None
    name: str
    rule_type: str  # weekly | once
    show_id: str
    days_of_week: Optional[List[int]] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    skip_dates: Optional[List[str]] = None
    priority: int = 20
    enabled: bool = True


class SkipDateBody(BaseModel):
    date: str


def _normalize_skip_dates(raw: Optional[List[str]]) -> List[str]:
    if not raw:
        return []
    out = set()
    for item in raw:
        d = str(item or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            raise HTTPException(status_code=422, detail=f"Invalid skip date (expected YYYY-MM-DD): {d!r}")
        try:
            datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid calendar date: {d!r}")
        out.add(d)
    return sorted(out)


def _validate_schedule_body(body: ScheduleCreateBody) -> None:
    if body.rule_type not in ("weekly", "once"):
        raise HTTPException(status_code=422, detail="rule_type must be 'weekly' or 'once'")
    if body.rule_type == "weekly":
        if body.days_of_week is not None:
            if any((not isinstance(d, int) or d < 0 or d > 6) for d in body.days_of_week):
                raise HTTPException(status_code=422, detail="days_of_week values must be integers 0-6")
        if body.start_time and scheduler._parse_hhmm(body.start_time) is None:
            raise HTTPException(status_code=422, detail=f"Invalid start_time: {body.start_time!r}")
        if body.end_time and scheduler._parse_hhmm(body.end_time) is None:
            raise HTTPException(status_code=422, detail=f"Invalid end_time: {body.end_time!r}")
    else:
        if body.start_at and scheduler.parse_dt(body.start_at) is None:
            raise HTTPException(status_code=422, detail=f"Invalid start_at: {body.start_at!r}")
        if body.end_at and scheduler.parse_dt(body.end_at) is None:
            raise HTTPException(status_code=422, detail=f"Invalid end_at: {body.end_at!r}")


@app.post("/api/schedules")
async def api_create_schedule(body: ScheduleCreateBody, user: dict = Depends(auth.require_content_editor)):
    _validate_schedule_body(body)
    eff_sched_id = (body.schedule_id or "").strip() or None
    eff_screen_id = (body.screen_id or "").strip() or eff_sched_id
    if not eff_screen_id:
        raise HTTPException(status_code=422, detail="screen_id or schedule_id is required")
    norm_skips = _normalize_skip_dates(body.skip_dates) if body.rule_type == "weekly" else []
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        if eff_sched_id and not conn.execute("SELECT 1 FROM schedules WHERE id = ?", (eff_sched_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Named schedule not found")
        if not _content_target_exists(conn, body.show_id):
            raise HTTPException(status_code=404, detail="Scheduled content item not found")
        cur = conn.execute(
            """INSERT INTO schedule_rules
               (screen_id, schedule_id, name, rule_type, days_of_week_json, start_time, end_time, start_at, end_at, skip_dates_json, show_id, priority, enabled)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                eff_screen_id, eff_sched_id, body.name, body.rule_type,
                json.dumps(body.days_of_week) if body.days_of_week is not None else None,
                body.start_time, body.end_time, body.start_at, body.end_at,
                json.dumps(norm_skips) if body.rule_type == "weekly" else None,
                body.show_id, body.priority, 1 if body.enabled else 0,
            ),
        )
        targets = _screens_using_schedule(conn, eff_sched_id, eff_screen_id)
        db.bump_pending_changes(conn)
        db.log_activity(conn, "created", "Schedule", body.name, body.rule_type, actor=auth.format_actor(user))
        conn.commit()
        row = conn.execute("SELECT * FROM schedule_rules WHERE id = ?", (cur.lastrowid,)).fetchone()
        created = db.row_to_schedule(row)
    finally:
        conn.close()
    if targets:
        await hub.push_refresh(reason="schedule_created", target_screen_ids=targets)
    return created


@app.put("/api/schedules/{rule_id}")
async def api_update_schedule(rule_id: int, body: ScheduleCreateBody, user: dict = Depends(auth.require_content_editor)):
    _validate_schedule_body(body)
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        existing = conn.execute("SELECT * FROM schedule_rules WHERE id = ?", (rule_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Schedule rule not found")
        if not _content_target_exists(conn, body.show_id):
            raise HTTPException(status_code=404, detail="Scheduled content item not found")
        old_screen_id = existing["screen_id"]
        old_sched_id = existing["schedule_id"] if "schedule_id" in existing.keys() else None
        eff_sched_id = (body.schedule_id or "").strip() or old_sched_id
        eff_screen_id = (body.screen_id or "").strip() or eff_sched_id or old_screen_id
        fields_set = body.model_fields_set if hasattr(body, "model_fields_set") else body.__fields_set__
        if body.rule_type == "weekly":
            if "skip_dates" in fields_set:
                norm_skips_json = json.dumps(_normalize_skip_dates(body.skip_dates))
            else:
                norm_skips_json = existing["skip_dates_json"] if "skip_dates_json" in existing.keys() else None
        else:
            norm_skips_json = None
        conn.execute(
            """UPDATE schedule_rules
               SET screen_id=?, schedule_id=?, name=?, rule_type=?, days_of_week_json=?,
                   start_time=?, end_time=?, start_at=?, end_at=?, skip_dates_json=?,
                   show_id=?, priority=?, enabled=?
               WHERE id=?""",
            (
                eff_screen_id, eff_sched_id, body.name, body.rule_type,
                json.dumps(body.days_of_week) if body.days_of_week is not None else None,
                body.start_time, body.end_time, body.start_at, body.end_at, norm_skips_json,
                body.show_id, body.priority, 1 if body.enabled else 0,
                rule_id,
            ),
        )
        targets = _screens_using_schedule(conn, old_sched_id, old_screen_id) | _screens_using_schedule(conn, eff_sched_id, eff_screen_id)
        db.bump_pending_changes(conn)
        db.log_activity(conn, "updated", "Schedule", body.name, body.rule_type, actor=auth.format_actor(user))
        conn.commit()
        updated = db.row_to_schedule(conn.execute("SELECT * FROM schedule_rules WHERE id = ?", (rule_id,)).fetchone())
    finally:
        conn.close()
    if targets:
        await hub.push_refresh(reason="schedule_updated", target_screen_ids=targets)
    return updated


@app.post("/api/schedules/{rule_id}/skip-date")
async def api_skip_schedule_date(rule_id: int, body: SkipDateBody, user: dict = Depends(auth.require_content_editor)):
    skip_date = _normalize_skip_dates([body.date])[0]
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM schedule_rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Schedule rule not found")
        if row["rule_type"] != "weekly":
            raise HTTPException(status_code=400, detail="Only recurring weekly rules support skipping a single date.")
        cur_skips = set(json.loads(row["skip_dates_json"] or "[]")) if ("skip_dates_json" in row.keys() and row["skip_dates_json"]) else set()
        cur_skips.add(skip_date)
        conn.execute("UPDATE schedule_rules SET skip_dates_json = ? WHERE id = ?", (json.dumps(sorted(cur_skips)), rule_id))
        sid = row["screen_id"]
        sched_id = row["schedule_id"] if "schedule_id" in row.keys() else None
        targets = _screens_using_schedule(conn, sched_id, sid)
        db.bump_pending_changes(conn)
        db.log_activity(conn, "skipped occurrence", "Schedule", row["name"], skip_date, actor=auth.format_actor(user))
        conn.commit()
        updated = db.row_to_schedule(conn.execute("SELECT * FROM schedule_rules WHERE id = ?", (rule_id,)).fetchone())
    finally:
        conn.close()
    if targets:
        await hub.push_refresh(reason="schedule_date_skipped", target_screen_ids=targets)
    return updated


@app.delete("/api/schedules/{rule_id}")
async def api_delete_schedule(rule_id: int, user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM schedule_rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Schedule rule not found")
        sid = row["screen_id"]
        sched_id = row["schedule_id"] if "schedule_id" in row.keys() else None
        rname = row["name"]
        targets = _screens_using_schedule(conn, sched_id, sid)
        conn.execute("DELETE FROM schedule_rules WHERE id = ?", (rule_id,))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Schedule", rname, actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    if targets:
        await hub.push_refresh(reason="schedule_deleted", target_screen_ids=targets)
    return {"deleted": rule_id}


# ---------------------------------------------------------------------------
# Admin REST APIs — Media Library
# ---------------------------------------------------------------------------

@app.get("/api/media", dependencies=[Depends(auth.require_auth)])
async def api_list_media():
    conn = db.get_conn()
    try:
        items = db.list_all(conn, "media", db.row_to_media)
        for m in items:
            m["thumb_url"] = f"/media/{m['id']}/thumb" if m["type"] in ("video", "image") else None
        items.sort(key=lambda x: (x["type"], x["name"].lower()))
        return items
    finally:
        conn.close()


class UrlMediaCreateBody(BaseModel):
    name: str
    url: str
    valid_after: Optional[str] = None
    valid_before: Optional[str] = None
    valid_slots: Optional[List[Dict[str, Any]]] = None


@app.post("/api/media/url")
async def api_create_url_media(body: UrlMediaCreateBody, user: dict = Depends(auth.require_content_editor)):
    try:
        clean_url = sanitize.validate_http_url(body.url, allow_empty=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    mid = f"url_local_{uuid.uuid4().hex[:8]}"
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        conn.execute(
            """INSERT INTO media (id, type, name, url, valid_after, valid_before, valid_slots_json)
               VALUES (?, 'url', ?, ?, ?, ?, ?)""",
            (
                mid, body.name.strip(), clean_url,
                body.valid_after or None, body.valid_before or None,
                json.dumps(body.valid_slots) if body.valid_slots else None,
            ),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "added Web Page", "Media", body.name.strip(), clean_url, actor=auth.format_actor(user))
        conn.commit()
        m = db.row_to_media(conn.execute("SELECT * FROM media WHERE id = ?", (mid,)).fetchone())
        m["thumb_url"] = None
        return m
    finally:
        conn.close()


class MediaUpdateBody(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    valid_after: Optional[str] = None
    valid_before: Optional[str] = None
    valid_slots: Optional[List[Dict[str, Any]]] = None


@app.patch("/api/media/{media_id}")
async def api_update_media(media_id: str, body: MediaUpdateBody, user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Media not found")
        cur = db.row_to_media(row)
        fields_set = body.model_fields_set if hasattr(body, "model_fields_set") else body.__fields_set__
        new_name = body.name.strip() if (body.name is not None and body.name.strip()) else cur["name"]
        if "url" in fields_set and body.url is not None:
            try:
                new_url = sanitize.validate_http_url(body.url, allow_empty=(cur["type"] != "url")) or None
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        else:
            new_url = cur["url"]
        new_va = (body.valid_after or None) if "valid_after" in fields_set else cur["valid_after"]
        new_vb = (body.valid_before or None) if "valid_before" in fields_set else cur["valid_before"]
        new_slots = body.valid_slots if "valid_slots" in fields_set else cur["valid_slots"]
        conn.execute(
            """UPDATE media
               SET name = ?, url = ?, valid_after = ?, valid_before = ?, valid_slots_json = ?
               WHERE id = ?""",
            (new_name, new_url, new_va, new_vb, json.dumps(new_slots) if new_slots else None, media_id),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "updated", "Media", new_name, actor=auth.format_actor(user))
        conn.commit()
        updated = db.row_to_media(conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone())
        updated["thumb_url"] = f"/media/{media_id}/thumb" if updated["type"] in ("video", "image") else None
    finally:
        conn.close()
    await hub.push_refresh(reason=f"media_updated:{media_id}")
    return updated


@app.delete("/api/media/{media_id}")
async def api_delete_media(media_id: str, force: bool = Query(default=False), user: dict = Depends(auth.require_content_editor)):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Media not found")
        m = db.row_to_media(row)

        refs = []
        for pl in db.list_all(conn, "playlists", db.row_to_playlist):
            if any(it.get("media_id") == media_id for it in pl["items"]):
                refs.append({"id": pl["id"], "name": pl["name"]})
        sched_refs = [
            {"id": r["id"], "name": r["name"]}
            for r in conn.execute("SELECT id, name FROM schedule_rules WHERE show_id = ?", (media_id,)).fetchall()
        ]
        screen_refs = [
            {"id": r["id"], "name": r["name"]}
            for r in conn.execute("SELECT id, name FROM screens WHERE default_show_id = ?", (media_id,)).fetchall()
        ]
        if (refs or sched_refs or screen_refs) and not force:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Media is referenced by playlist(s), schedule(s), or screen(s)",
                    "playlists": refs,
                    "schedules": sched_refs,
                    "screens": screen_refs,
                },
            )
        if refs and force:
            for pl in db.list_all(conn, "playlists", db.row_to_playlist):
                filtered = [it for it in pl["items"] if it.get("media_id") != media_id]
                if len(filtered) != len(pl["items"]):
                    for i, it in enumerate(filtered):
                        it["order"] = i
                    conn.execute("UPDATE playlists SET items_json = ? WHERE id = ?", (json.dumps(filtered), pl["id"]))
        if force and sched_refs:
            conn.execute("DELETE FROM schedule_rules WHERE show_id = ?", (media_id,))
        if force and screen_refs:
            conn.execute("UPDATE screens SET default_show_id = NULL WHERE default_show_id = ?", (media_id,))

        conn.execute("DELETE FROM media WHERE id = ?", (media_id,))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Media", m["name"], actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()

    if m.get("local_path"):
        media_root = config.MEDIA_DIR.resolve()
        fp = (media_root / m["local_path"]).resolve()
        if media_root in fp.parents and fp.is_file():
            try:
                fp.unlink()
            except Exception:
                pass
    tpath = thumbs.thumb_path_for(media_id)
    if tpath.exists():
        try:
            tpath.unlink()
        except Exception:
            pass

    await hub.push_refresh(reason=f"media_deleted:{media_id}")
    return {"deleted": media_id}


def _sniff_media_magic(head: bytes, is_video: bool) -> bool:
    if is_video:
        if len(head) >= 8 and head[4:8] == b"ftyp":
            return True
        if head.startswith(b"\x1a\x45\xdf\xa3"):  # WebM / MKV EBML
            return True
        if len(head) >= 12 and head[4:8] in (b"moov", b"mdat", b"wide", b"free", b"skip"):
            return True
        return False
    # Images: JPEG, PNG, GIF, WebP
    if head.startswith(b"\xff\xd8\xff"):
        return True
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if head.startswith((b"GIF87a", b"GIF89a")):
        return True
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    return False


@app.post("/api/media/upload")
async def api_upload_media(
    file: UploadFile = File(...),
    name: Optional[str] = Form(default=None),
    valid_after: Optional[str] = Form(default=None),
    valid_before: Optional[str] = Form(default=None),
    user: dict = Depends(auth.require_content_editor),
):
    config.ensure_dirs()
    orig_name = Path(file.filename or "upload.bin").name
    ext = Path(orig_name).suffix.lower() or ".bin"
    is_video = ext in (".mp4", ".webm", ".mov", ".m4v")
    is_image = ext in (".jpg", ".jpeg", ".png", ".webp", ".gif")
    if not (is_video or is_image):
        raise HTTPException(status_code=400, detail=f"Unsupported file extension: {ext}")

    mtype = "video" if is_video else "image"
    subdir = "videos" if is_video else "images"
    mid = f"{mtype}_local_{uuid.uuid4().hex[:8]}"
    local_rel = f"{subdir}/{mid}{ext}"
    dest = config.MEDIA_DIR / local_rel

    h = hashlib.sha256()
    total = 0
    first_head = b""
    committed = False
    try:
        with open(dest, "wb") as out_f:
            while True:
                chunk = await file.read(256 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > config.MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Upload exceeds maximum allowed size ({config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB)",
                    )
                if len(first_head) < 32:
                    first_head += chunk[: 32 - len(first_head)]
                out_f.write(chunk)
                h.update(chunk)

        if total == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        if not _sniff_media_magic(first_head, is_video):
            raise HTTPException(status_code=400, detail=f"File content does not match expected {mtype} format")

        meta = await asyncio.to_thread(thumbs.probe_media_metadata, dest)
        async with _THUMB_SEM:
            await asyncio.to_thread(thumbs.generate_thumbnail, mid, mtype, local_rel)
        display_name = name.strip() if (name and name.strip()) else Path(orig_name).stem

        conn = db.get_conn()
        try:
            db.begin_immediate(conn)
            conn.execute(
                """INSERT INTO media (id, type, name, file_id, local_path, width, height, duration, valid_after, valid_before, sha256, bytes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    mid, mtype, display_name, mid, local_rel,
                    meta.get("width"), meta.get("height"), meta.get("duration"),
                    valid_after or None, valid_before or None, h.hexdigest(), total,
                ),
            )
            db.bump_pending_changes(conn)
            db.log_activity(conn, f"uploaded {mtype}", "Media", display_name, f"{total / (1024*1024):.1f} MB", actor=auth.format_actor(user))
            conn.commit()
            committed = True
            created = db.row_to_media(conn.execute("SELECT * FROM media WHERE id = ?", (mid,)).fetchone())
            created["thumb_url"] = f"/media/{mid}/thumb"
        finally:
            conn.close()
        return created
    finally:
        if not committed:
            try:
                dest.unlink(missing_ok=True)
            except Exception:
                pass
            try:
                thumbs.thumb_path_for(mid).unlink(missing_ok=True)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Admin REST APIs — Alerts & Push
# ---------------------------------------------------------------------------

@app.get("/api/alerts", dependencies=[Depends(auth.require_auth)])
async def api_list_alerts():
    conn = db.get_conn()
    try:
        scheduler.get_active_alerts(conn, datetime.now(scheduler.TZ))
        return db.list_all(conn, "emergency_alerts", db.row_to_alert)
    finally:
        conn.close()


class AlertCreateBody(BaseModel):
    name: str
    headline: Optional[str] = None
    default_url: str
    default_duration: int = 14400
    target_group_id: Optional[int] = None
    target_screen_ids: List[str] = []
    enter_transition_type: str = "fade"
    enter_transition_ms: int = 600
    exit_transition_type: str = "fade"
    exit_transition_ms: int = 600


@app.post("/api/alerts")
async def api_create_alert(body: AlertCreateBody, user: dict = Depends(auth.require_mis)):
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Alert name is required")
    try:
        clean_url = sanitize.validate_http_url(body.default_url, allow_empty=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    ent_t, ent_ms = _normalize_transition(body.enter_transition_type, body.enter_transition_ms, "fade", 600)
    ext_t, ext_ms = _normalize_transition(body.exit_transition_type, body.exit_transition_ms, "fade", 600)
    dur = max(10, min(604800, int(body.default_duration)))
    headline = (body.headline or name).strip() or name
    target_type = "group" if body.target_group_id is not None else "screens"
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        cur = conn.execute(
            """INSERT INTO emergency_alerts
               (name, headline, target_type, default_url, default_duration, target_group_id, target_screen_ids_json,
                enter_transition_type, enter_transition_ms, exit_transition_type, exit_transition_ms)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (name, headline, target_type, clean_url, dur, body.target_group_id, json.dumps(body.target_screen_ids), ent_t, ent_ms, ext_t, ext_ms),
        )
        db.bump_pending_changes(conn)
        db.log_activity(conn, "created", "Alert", name, clean_url, actor=auth.format_actor(user))
        conn.commit()
        return db.row_to_alert(conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


class AlertUpdateBody(BaseModel):
    headline: Optional[str] = None
    default_url: Optional[str] = None
    default_duration: Optional[int] = None
    enter_transition_type: Optional[str] = None
    enter_transition_ms: Optional[int] = None
    exit_transition_type: Optional[str] = None
    exit_transition_ms: Optional[int] = None


@app.patch("/api/alerts/{alert_id}")
async def api_update_alert(alert_id: int, body: AlertUpdateBody, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (alert_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Alert not found")
        a = db.row_to_alert(row)
        ent_t, ent_ms = _normalize_transition(
            body.enter_transition_type if body.enter_transition_type is not None else a["enter_transition_type"],
            body.enter_transition_ms if body.enter_transition_ms is not None else a["enter_transition_ms"],
            "fade", 600,
        )
        ext_t, ext_ms = _normalize_transition(
            body.exit_transition_type if body.exit_transition_type is not None else a["exit_transition_type"],
            body.exit_transition_ms if body.exit_transition_ms is not None else a["exit_transition_ms"],
            "fade", 600,
        )
        new_headline = body.headline.strip() if body.headline is not None else a["headline"]
        if body.default_url is not None:
            try:
                new_url = sanitize.validate_http_url(body.default_url, allow_empty=False)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        else:
            new_url = a["default_url"]
        new_dur = max(10, min(604800, int(body.default_duration))) if body.default_duration is not None else a["default_duration"]
        conn.execute(
            """UPDATE emergency_alerts
               SET headline=?, default_url=?, default_duration=?,
                   enter_transition_type=?, enter_transition_ms=?,
                   exit_transition_type=?, exit_transition_ms=?
               WHERE id=?""",
            (new_headline, new_url, new_dur, ent_t, ent_ms, ext_t, ext_ms, alert_id),
        )
        db.bump_pending_changes(conn)
        db.log_activity(
            conn, "updated", "Alert", a["name"],
            f"enter={ent_t}/{ent_ms}ms, exit={ext_t}/{ext_ms}ms",
            actor=auth.format_actor(user),
        )
        conn.commit()
        updated = db.row_to_alert(conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (alert_id,)).fetchone())
    finally:
        conn.close()
    await hub.push_refresh(reason=f"alert:{alert_id}:updated")
    return updated


@app.delete("/api/alerts/{alert_id}")
async def api_delete_alert(alert_id: int, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (alert_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Alert not found")
        a = db.row_to_alert(row)
        targets = yodeck_compat._target_ids_for_alert(conn, a)
        was_active = bool(a.get("active"))
        conn.execute("DELETE FROM emergency_alerts WHERE id = ?", (alert_id,))
        db.bump_pending_changes(conn)
        db.log_activity(conn, "deleted", "Alert", a["name"], f"id={alert_id}", actor=auth.format_actor(user))
        conn.commit()
    finally:
        conn.close()
    if was_active:
        await hub.push_refresh(reason=f"alert:{alert_id}:deleted", target_screen_ids=targets)
    return {"deleted": alert_id}


class AlertTriggerBody(BaseModel):
    duration: Optional[int] = None
    group_id: Optional[int] = None
    enter_transition_type: Optional[str] = None
    enter_transition_ms: Optional[int] = None
    exit_transition_type: Optional[str] = None
    exit_transition_ms: Optional[int] = None


@app.post("/api/alerts/{alert_id}/trigger")
async def api_trigger_alert(alert_id: int, body: AlertTriggerBody = AlertTriggerBody(), user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        db.begin_immediate(conn)
        row = conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (alert_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Alert not found")
        a = db.row_to_alert(row)
        ent_t, ent_ms = _normalize_transition(
            body.enter_transition_type if body.enter_transition_type is not None else a["enter_transition_type"],
            body.enter_transition_ms if body.enter_transition_ms is not None else a["enter_transition_ms"],
            "fade", 600,
        )
        ext_t, ext_ms = _normalize_transition(
            body.exit_transition_type if body.exit_transition_type is not None else a["exit_transition_type"],
            body.exit_transition_ms if body.exit_transition_ms is not None else a["exit_transition_ms"],
            "fade", 600,
        )
        dur = int(body.duration if body.duration is not None else (a["default_duration"] or 14400))
        if not (10 <= dur <= 604800):
            raise HTTPException(status_code=422, detail="duration must be between 10 and 604800 seconds")
        gid = body.group_id if body.group_id is not None else a["target_group_id"]
        now_utc = datetime.now(timezone.utc)
        end_utc = now_utc + timedelta(seconds=dur)
        conn.execute(
            """UPDATE emergency_alerts
               SET active=1, active_group_id=?, start_time=?, end_time=?,
                   enter_transition_type=?, enter_transition_ms=?,
                   exit_transition_type=?, exit_transition_ms=?
               WHERE id=?""",
            (gid, now_utc.isoformat(), end_utc.isoformat(), ent_t, ent_ms, ext_t, ext_ms, alert_id),
        )
        db.log_activity(conn, "broadcast", "Alert", a["name"], f"duration={dur}s, enter={ent_t}/{ent_ms}ms, exit={ext_t}/{ext_ms}ms", actor=auth.format_actor(user))
        conn.commit()
        updated = db.row_to_alert(conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (alert_id,)).fetchone())
        targets = yodeck_compat._target_ids_for_alert(conn, updated)
    finally:
        conn.close()
    await hub.push_refresh(reason=f"alert:{alert_id}:start", target_screen_ids=targets)
    return updated


@app.post("/api/alerts/{alert_id}/stop")
async def api_stop_alert(alert_id: int, user: dict = Depends(auth.require_mis)):
    conn = db.get_conn()
    try:
        row = conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (alert_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Alert not found")
        a = db.row_to_alert(row)
        targets = yodeck_compat._target_ids_for_alert(conn, a)
        conn.execute(
            "UPDATE emergency_alerts SET active=0, active_group_id=NULL, start_time=NULL, end_time=NULL WHERE id=?",
            (alert_id,),
        )
        db.log_activity(conn, "stopped broadcast", "Alert", a["name"], f"id={alert_id}", actor=auth.format_actor(user))
        conn.commit()
        updated = db.row_to_alert(conn.execute("SELECT * FROM emergency_alerts WHERE id = ?", (alert_id,)).fetchone())
    finally:
        conn.close()
    await hub.push_refresh(reason=f"alert:{alert_id}:stop", target_screen_ids=targets)
    return updated


@app.post("/api/alerts/clear")
async def api_clear_alerts(user: dict = Depends(auth.require_mis)):
    return await yodeck_compat.clear_all_broadcasts_internal(actor=auth.format_actor(user))


@app.post("/api/push")
async def api_push_all(user: dict = Depends(auth.require_content_editor)):
    return await yodeck_compat.push_all_screens_internal(actor=auth.format_actor(user))
