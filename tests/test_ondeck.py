"""Automated verification suite for OnDeck."""

import importlib.util
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from scripts.import_migration import import_catalog  # noqa: E402
from server import auth, config, db, fleet, provisioner, scheduler  # noqa: E402
from server.main import app  # noqa: E402


def _make_cookie(role: str, username: str = "", display_name: str = "", groups=None):
    if role == "mis":
        username = username or "admin.user"
        display_name = display_name or "Admin User"
        groups = groups if groups is not None else ["MIS"]
    else:
        username = username or "mktg.user"
        display_name = display_name or "Marketing User"
        groups = groups if groups is not None else ["Marketing"]
    tok = auth.create_session_token({
        "username": username,
        "display_name": display_name,
        "email": f"{username}@example.com",
        "role": role,
        "groups": groups,
    })
    return {config.SESSION_COOKIE_NAME: tok}


def _build_synthetic_catalog() -> dict:
    """Create a generic, brand-free signage catalog for self-contained pytest runs."""
    html_regions = [
        {"kind": "playlist", "playlist_id": "pl_menu_bg", "left": 0, "top": 0, "width": 2160, "height": 3840, "zindex": 1, "fit": "fit"},
    ] + [
        {
            "kind": "html",
            "left": 150,
            "top": 1100 + i * 260,
            "width": 1720,
            "height": 180,
            "zindex": 2 + i,
            "transparent": True,
            "fonts": ["Georgia"],
            "css": "font-family: Georgia; font-size: 72px; font-weight: 700; color: #ffffff; text-align: center;",
            "html": (
                "<table><tr><td>Item Row A</td></tr></table>"
                if i == 0
                else f"Menu Section {i}"
            ),
        }
        for i in range(6)
    ]

    return {
        "screen_groups": [
            {"key": "1848", "id": 1848, "name": "Broadcast Zone", "description": "Emergency broadcast zone", "screen_ids": ["scr_lobby"]},
            {"id": 2001, "name": "Event Displays", "description": "Live event pair", "screen_ids": ["scr_evt_left", "scr_evt_right"]},
            {"id": 2002, "name": "Cafe", "description": "Cafe menu boards", "screen_ids": ["scr_cafe"]},
            {"id": 2003, "name": "Meetings", "description": "Conference room displays", "screen_ids": ["scr_conf"]},
        ],
        "media": [
            {
                "id": "m_bk", "type": "image", "name": "Morning_Special", "local_path": "images/morning.jpg",
                "width": 1920, "height": 1080, "duration": 10,
                "valid_slots": [{"start": "05:00:00", "end": "11:00:00", "days_of_week": "1111111"}],
            },
            {
                "id": "m_bk2", "type": "image", "name": "Cafe Menu Morning", "local_path": "images/cafe_am.jpg",
                "width": 1920, "height": 1080, "duration": 10,
                "valid_slots": [{"start": "05:00:00", "end": "11:00:00", "days_of_week": "1111111"}],
            },
            {
                "id": "m_ln", "type": "image", "name": "Cafe Menu Afternoon", "local_path": "images/cafe_pm.jpg",
                "width": 1920, "height": 1080, "duration": 10,
                "valid_slots": [{"start": "11:00:00", "end": "23:00:00", "days_of_week": "1111111"}],
            },
            {
                "id": "m_exp", "type": "video", "name": "Promo_Expiring", "local_path": "videos/promo.mp4",
                "width": 1920, "height": 1080, "duration": 15,
                "valid_after": "2026-12-01T00:00:00-08:00", "valid_before": "2026-12-26T23:59:00-08:00",
            },
            {
                "id": "m_bg", "type": "image", "name": "Vertical_Menu_BG", "local_path": "images/bg_4k.jpg",
                "width": 2160, "height": 3840, "duration": 10,
            },
            {
                "id": "m_url", "type": "url", "name": "Status Dashboard", "url": "https://alerts.example.com/status",
                "duration": -1,
            },
        ],
        "playlists": [
            {"id": "pl_cafe", "name": "Cafe Daypart", "shuffle": False, "items": [
                {"media_id": "m_bk", "type": "image", "duration": 10},
                {"media_id": "m_bk2", "type": "image", "duration": 10},
                {"media_id": "m_ln", "type": "image", "duration": 10},
            ]},
            {"id": "pl_lobby", "name": "Lobby Loop", "shuffle": False, "items": [
                {"media_id": "m_exp", "type": "anyvideo", "duration": -1},
                {"media_id": "m_bg", "type": "image", "duration": 10},
            ]},
            {"id": "pl_menu_bg", "name": "Menu Background", "shuffle": False, "items": [
                {"media_id": "m_bg", "type": "image", "duration": -1},
            ]},
        ],
        "shows": [
            {"id": "sh_cafe", "name": "Cafe Display", "canvas_width": 1920, "canvas_height": 1080,
             "regions": [{"kind": "playlist", "playlist_id": "pl_cafe", "left": 0, "top": 0, "width": 1920, "height": 1080, "zindex": 1}]},
            {"id": "sh_lobby", "name": "Lobby Main", "canvas_width": 1920, "canvas_height": 1080,
             "regions": [{"kind": "playlist", "playlist_id": "pl_lobby", "left": 0, "top": 0, "width": 1920, "height": 1080, "zindex": 1}]},
            {"id": "sh_conf_daily", "name": "Room Signs Every Day", "canvas_width": 1920, "canvas_height": 1080,
             "regions": [{"kind": "playlist", "playlist_id": "pl_lobby", "left": 0, "top": 0, "width": 1920, "height": 1080, "zindex": 1}]},
            {"id": "sh_conf_orient", "name": "Team Orientation", "canvas_width": 1920, "canvas_height": 1080,
             "regions": [{"kind": "playlist", "playlist_id": "pl_lobby", "left": 0, "top": 0, "width": 1920, "height": 1080, "zindex": 1}]},
            {"id": "sh_menu_thu", "name": "Thursday Lunch", "canvas_width": 2160, "canvas_height": 3840, "regions": html_regions},
            {"id": "sh_menu_sat", "name": "Saturday Dinner", "canvas_width": 2160, "canvas_height": 3840, "regions": html_regions},
            {"id": "sh_menu_hol", "name": "Holiday Special 2026", "canvas_width": 2160, "canvas_height": 3840, "regions": html_regions},
            {"id": "sh_menu_def", "name": "Menu Hours Adjusted", "canvas_width": 2160, "canvas_height": 3840, "regions": html_regions},
        ],
        "screens": [
            {"id": "scr_lobby", "yodeck_screen_id": 651830, "name": "Lobby East", "ip": "192.0.2.59",
             "groups": ["1848"], "default_show_id": "sh_lobby", "online_at_export": True},
            {"id": "scr_cafe", "name": "Cafe Right", "ip": "192.0.2.94",
             "groups": ["cafe"], "default_show_id": "sh_cafe", "online_at_export": True},
            {"id": "scr_conf", "name": "Conference Room A", "ip": "192.0.2.135",
             "groups": ["meetings"], "default_show_id": "sh_conf_daily", "online_at_export": True},
            {"id": "scr_conf_b", "name": "Conference Room B", "ip": "192.0.2.61",
             "groups": ["meetings"], "default_show_id": "sh_conf_daily", "online_at_export": True},
            {"id": "scr_menu", "name": "Menu Board 4K", "ip": "192.0.2.98",
             "groups": ["cafe"], "resolution": "2160x3840", "orientation": "portrait", "default_show_id": "sh_menu_def", "online_at_export": True},
            {"id": "scr_evt_left", "yodeck_screen_id": 833468, "name": "Event Left", "ip": "192.0.2.155",
             "groups": ["event_displays"], "default_show_id": "sh_lobby", "online_at_export": True},
            {"id": "scr_evt_right", "yodeck_screen_id": 835039, "name": "Event Right", "ip": "192.0.2.156",
             "groups": ["event_displays"], "default_show_id": "sh_lobby", "online_at_export": True},
        ],
        "schedule_rules": [
            {"screen_id": "scr_conf", "name": "Wednesday Orientation", "rule_type": "weekly",
             "days_of_week": [2], "start_time": "08:00", "end_time": "12:00", "show_id": "sh_conf_orient", "priority": 20},
            {"screen_id": "scr_menu", "name": "Thursday Lunch", "rule_type": "weekly",
             "days_of_week": [3], "start_time": "10:00", "end_time": "15:00", "show_id": "sh_menu_thu", "priority": 20},
            {"screen_id": "scr_menu", "name": "Saturday Dinner", "rule_type": "weekly",
             "days_of_week": [5], "start_time": "16:00", "end_time": "22:00", "show_id": "sh_menu_sat", "priority": 20},
            {"screen_id": "scr_menu", "name": "Holiday Override", "rule_type": "once",
             "start_at": "2026-12-25T00:00:00-08:00", "end_at": "2026-12-25T23:59:59-08:00", "show_id": "sh_menu_hol", "priority": 50},
        ],
        "emergency_alerts": [
            {
                "id": 4061, "name": "Primary Alert Feed", "headline": "Live Broadcast",
                "target_type": "group", "target_group_id": 1848, "target_screen_ids": [],
                "default_url": "https://alerts.example.com/live", "screen_url_overrides": {},
                "default_duration": 14400,
            },
            {
                "id": 4463, "name": "Event Takeover", "headline": "Live Event",
                "target_type": "screens", "target_group_id": None, "target_screen_ids": ["scr_evt_left", "scr_evt_right"],
                "default_url": "https://events.example.com/leaderboard.html",
                "screen_url_overrides": {
                    "833468": "https://events.example.com/leaderboard.html",
                    "835039": "https://events.example.com/ondeck.html",
                },
                "default_duration": 14400,
            },
        ],
    }


@pytest.fixture(scope="module")
def seeded_env(tmp_path_factory):
    tmp_dir = tmp_path_factory.mktemp("ondeck_test")
    db_path = tmp_dir / "ondeck.db"
    catalog_path = tmp_dir / "catalog.json"
    catalog_path.write_text(json.dumps(_build_synthetic_catalog()))

    thumbs_dir = tmp_dir / "thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    # Minimal valid JPEG bytes for synthetic thumbnail endpoint test
    (thumbs_dir / "m_exp.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9")

    orig_db = config.DB_PATH
    orig_thumbs = config.THUMBS_DIR
    orig_token = config.API_TOKEN
    orig_req = config.REQUIRE_API_TOKEN
    orig_auth = config.AUTH_ENABLED
    orig_secret = config.SESSION_SECRET
    config.DB_PATH = db_path
    config.THUMBS_DIR = thumbs_dir
    config.API_TOKEN = "test-secret-token"
    config.REQUIRE_API_TOKEN = True
    config.AUTH_ENABLED = True
    config.SESSION_SECRET = "test-session-secret-for-pytest"

    counts = import_catalog(catalog_path=catalog_path, db_path=db_path)

    with TestClient(app) as client:
        yield {
            "client": client,
            "db_path": db_path,
            "counts": counts,
            "mis_cookies": _make_cookie("mis"),
            "mktg_cookies": _make_cookie("marketing"),
        }

    config.DB_PATH = orig_db
    config.THUMBS_DIR = orig_thumbs
    config.API_TOKEN = orig_token
    config.REQUIRE_API_TOKEN = orig_req
    config.AUTH_ENABLED = orig_auth
    config.SESSION_SECRET = orig_secret
    auth.clear_rate_limit_state()


def test_import_completeness(seeded_env):
    c = seeded_env["counts"]
    assert c["screens"] == 7
    assert c["playlists"] == 3
    assert c["shows"] == 8
    assert c["schedule_rules"] >= 4
    assert c["media"] == 6
    assert c["emergency_alerts"] == 2


def test_health_and_pages(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]

    # Public probe & player page
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/player/651830").status_code == 200

    # Unauthenticated root redirects to /login; /login serves HTML
    redir = client.get("/", follow_redirects=False)
    assert redir.status_code == 302
    assert redir.headers["location"] == "/login"
    lp = client.get("/login")
    assert lp.status_code == 200
    assert "Active Directory" in lp.text

    # Authenticated dashboard & health
    r = client.get("/api/health", cookies=mis)
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["counts"]["screens"] == 7
    assert client.get("/", cookies=mis, follow_redirects=False).status_code == 200


def test_cafe_dayparting(seeded_env):
    conn = db.get_conn(seeded_env["db_path"])
    try:
        # 08:00 PST -> breakfast items active, lunch/dinner excluded
        m_bk = scheduler.resolve_screen_state(conn, "192.0.2.94", scheduler.parse_dt("2026-12-21T08:00:00-08:00"))
        names_bk = {it["name"] for it in m_bk["regions"][0]["items"]}
        assert "Morning_Special" in names_bk
        assert "Cafe Menu Morning" in names_bk
        assert "Cafe Menu Afternoon" not in names_bk

        # 14:00 PST -> lunch/dinner active, breakfast excluded
        m_ln = scheduler.resolve_screen_state(conn, "192.0.2.94", scheduler.parse_dt("2026-12-21T14:00:00-08:00"))
        names_ln = {it["name"] for it in m_ln["regions"][0]["items"]}
        assert "Cafe Menu Afternoon" in names_ln
        assert "Morning_Special" not in names_ln
        assert "Cafe Menu Morning" not in names_ln
    finally:
        conn.close()


def test_media_expiration(seeded_env):
    conn = db.get_conn(seeded_env["db_path"])
    try:
        # Lobby East (192.0.2.59): Promo_Expiring expires 2026-12-26T23:59:00PST
        m_active = scheduler.resolve_screen_state(conn, "192.0.2.59", scheduler.parse_dt("2026-12-21T12:00:00-08:00"))
        names_active = {it["name"] for it in m_active["regions"][0]["items"]}
        assert "Promo_Expiring" in names_active

        m_expired = scheduler.resolve_screen_state(conn, "192.0.2.59", scheduler.parse_dt("2026-12-27T12:00:00-08:00"))
        names_expired = {it["name"] for it in m_expired["regions"][0]["items"]}
        assert "Promo_Expiring" not in names_expired
    finally:
        conn.close()


def test_room_weekly_orientation(seeded_env):
    conn = db.get_conn(seeded_env["db_path"])
    try:
        # Conference Room A (192.0.2.135): Wed Dec 23 2026 09:00 PST -> Orientation (2)
        m_wed = scheduler.resolve_screen_state(conn, "192.0.2.135", scheduler.parse_dt("2026-12-23T09:00:00-08:00"))
        assert "Orientation" in m_wed["show"]["name"]

        # Same Wednesday 14:00 PST -> Room Signs Every Day
        m_aft = scheduler.resolve_screen_state(conn, "192.0.2.135", scheduler.parse_dt("2026-12-23T14:00:00-08:00"))
        assert "Room Signs Every Day" in m_aft["show"]["name"]
    finally:
        conn.close()


def test_menu_4k_and_holiday_override(seeded_env):
    conn = db.get_conn(seeded_env["db_path"])
    try:
        # Thu Dec 24 2026 12:00 PST -> Thursday Lunch (7 regions: 1 image + 6 HTML overlays)
        m_thu = scheduler.resolve_screen_state(conn, "192.0.2.98", scheduler.parse_dt("2026-12-24T12:00:00-08:00"))
        assert m_thu["show"]["name"] == "Thursday Lunch"
        assert m_thu["show"]["canvas_width"] == 2160
        assert m_thu["show"]["canvas_height"] == 3840
        assert len(m_thu["regions"]) == 7
        assert sum(1 for r in m_thu["regions"] if r["kind"] == "html") == 6

        # Sat Dec 26 2026 18:00 PST -> Saturday Dinner (7 regions with HTML table)
        m_sat = scheduler.resolve_screen_state(conn, "192.0.2.98", scheduler.parse_dt("2026-12-26T18:00:00-08:00"))
        assert m_sat["show"]["name"] == "Saturday Dinner"
        assert any("<table" in (r.get("html") or "") for r in m_sat["regions"] if r["kind"] == "html")

        # Fri Dec 25 2026 12:00 PST -> Holiday Special 2026 (overrides Fri Lunch!)
        m_xmas = scheduler.resolve_screen_state(conn, "192.0.2.98", scheduler.parse_dt("2026-12-25T12:00:00-08:00"))
        assert "Holiday Special 2026" in m_xmas["show"]["name"]

        # Mon Dec 21 2026 12:00 PST -> Menu Hours Adjusted (default fallback)
        m_mon = scheduler.resolve_screen_state(conn, "192.0.2.98", scheduler.parse_dt("2026-12-21T12:00:00-08:00"))
        assert "Menu Hours Adjusted" in m_mon["show"]["name"]
    finally:
        conn.close()


def test_yodeck_v2_compat_alerts_and_events(seeded_env):
    client = seeded_env["client"]
    bad = client.get("/api/v2/emergency-alerts/broadcasts/")
    assert bad.status_code == 401

    hdr = {"Authorization": "Token test-secret-token"}

    # Trigger primary alert 4061 -> group 1848
    r = client.post(
        "/api/v2/emergency-alerts/4061/broadcast",
        headers=hdr,
        json={"broadcast_screen_group": 1848, "duration": 3600},
    )
    assert r.status_code == 200
    assert r.json()["id"] == 4061

    # Broadcast Zone screen (192.0.2.59) must switch to alert URL
    m_atm = client.get("/api/player/192.0.2.59/manifest").json()
    assert m_atm["mode"] == "alert"
    assert m_atm["alert"]["url"] == "https://alerts.example.com/live"

    # Conference Room B (192.0.2.61) must NOT be affected
    m_banq = client.get("/api/player/192.0.2.61/manifest").json()
    assert m_banq["mode"] == "show"

    # Trigger event takeover alert 4463 -> screens 833468 & 835039
    rt = client.post("/api/v2/emergency-alerts/4463/broadcast", headers=hdr, json={"duration": 1800})
    assert rt.status_code == 200
    m_left = client.get("/api/player/833468/manifest").json()
    m_right = client.get("/api/player/835039/manifest").json()
    assert m_left["mode"] == "alert" and m_left["alert"]["url"].endswith("/leaderboard.html")
    assert m_right["mode"] == "alert" and m_right["alert"]["url"].endswith("/ondeck.html")

    # Active broadcasts list has both alerts
    act = client.get("/api/v2/emergency-alerts/broadcasts/", headers=hdr).json()
    assert {a["id"] for a in act} == {4061, 4463}

    # Screen compat endpoint shape
    sc = client.get("/api/v2/screens/833468", headers=hdr).json()
    assert sc["id"] == 833468
    assert "state" in sc and "online" in sc["state"]
    assert sc["player_status"]["public_ip"]["eth0"]["ip_v4"] == "192.0.2.155"

    # Push endpoint
    ps = client.post("/api/v2/screens/push", headers=hdr)
    assert ps.status_code == 200

    # Clear all alerts -> restores normal playback
    cl = client.delete("/api/v2/emergency-alerts/broadcasts/", headers=hdr)
    assert cl.status_code == 200
    assert set(cl.json()["terminated"]) == {4061, 4463}
    assert client.get("/api/player/192.0.2.59/manifest").json()["mode"] == "show"
    assert client.get("/api/player/833468/manifest").json()["mode"] == "show"


def test_player_agent_py37_compat(tmp_path):
    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    cfg = mod.load_config(None)
    cfg["cache_dir"] = str(tmp_path / "cache")
    st = mod.AgentState(cfg)
    assert st.asset_path("videos/foo.mp4").endswith("videos/foo.mp4")
    with pytest.raises(ValueError):
        st.asset_path("../../etc/passwd")


def test_dashboard_thumbs_and_enriched_screens(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    # Thumbnail endpoint requires auth and serves valid JPEG for media item
    assert client.get("/media/m_exp/thumb").status_code == 401
    rt = client.get("/media/m_exp/thumb", cookies=mis)
    assert rt.status_code == 200
    assert rt.headers["content-type"].startswith("image/jpeg")
    assert len(rt.content) > 10 and rt.content.startswith(b"\xff\xd8\xff")

    # Enriched screens list provides active monitor wall fields
    screens = client.get("/api/screens", cookies=mis).json()
    atm = next(s for s in screens if s["ip"] == "192.0.2.59")
    assert atm["active_mode"] in ("show", "alert", "idle")
    assert "active_show_name" in atm
    assert atm["preview_thumb_url"] is None or atm["preview_thumb_url"].startswith("/media/")


def test_full_crud_and_pending_changes_lifecycle(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]

    # Reset pending_changes via push
    rp = client.post("/api/push", cookies=mis)
    assert rp.status_code == 200
    assert client.get("/api/health", cookies=mis).json()["counts"]["pending_changes"] == 0

    # 1. Media URL create -> PATCH -> Playlist create (refs media) -> 409 guard -> force DELETE
    rm = client.post("/api/media/url", json={"name": "Test Promo Page", "url": "https://example.com/promo"}, cookies=mis)
    assert rm.status_code == 200
    mid = rm.json()["id"]
    assert client.get("/api/health", cookies=mis).json()["counts"]["pending_changes"] == 1

    rm_upd = client.patch(
        f"/api/media/{mid}",
        json={"name": "Updated Promo Page", "valid_slots": [{"start": "08:00:00", "end": "17:00:00", "days_of_week": "1111100"}]},
        cookies=mis,
    )
    assert rm_upd.status_code == 200
    assert rm_upd.json()["name"] == "Updated Promo Page"
    assert rm_upd.json()["valid_slots"][0]["days_of_week"] == "1111100"

    rpl = client.post("/api/playlists", json={"name": "Temp Test Playlist", "shuffle": True, "items": [{"media_id": mid, "type": "url", "duration": 15}]}, cookies=mis)
    assert rpl.status_code == 200
    pl_id = rpl.json()["id"]

    # Deleting referenced media without force returns 409
    assert client.delete(f"/api/media/{mid}", cookies=mis).status_code == 409
    # Force delete succeeds and strips from playlist
    assert client.delete(f"/api/media/{mid}?force=true", cookies=mis).status_code == 200

    # Update & delete temp playlist
    assert client.put(f"/api/playlists/{pl_id}", json={"name": "Temp Renamed", "shuffle": False, "items": []}, cookies=mis).status_code == 200
    assert client.delete(f"/api/playlists/{pl_id}", cookies=mis).status_code == 200

    # 2. Edit 4K Menu HTML region via PUT /api/shows/{id} and verify manifest reflects edit
    shows = client.get("/api/shows", cookies=mis).json()
    menu_thu = next(s for s in shows if s["name"] == "Thursday Lunch")
    orig_regions = json.loads(json.dumps(menu_thu["regions"]))
    html_idx = next(i for i, r in enumerate(orig_regions) if r.get("kind") == "html")
    mod_regions = json.loads(json.dumps(orig_regions))
    mod_regions[html_idx]["html"] = "Updated Soup Special:"
    assert client.put(f"/api/shows/{menu_thu['id']}", json={"regions": mod_regions}, cookies=mis).status_code == 200
    man = client.get("/api/player/192.0.2.98/manifest?at=2026-12-24T12:00:00-08:00", cookies=mis).json()
    assert any(r.get("html") == "Updated Soup Special:" for r in man["regions"] if r.get("kind") == "html")

    # 3. Schedule create -> PUT -> DELETE
    rs = client.post("/api/schedules", json={
        "screen_id": "651787", "name": "Temp Rule", "rule_type": "weekly",
        "show_id": menu_thu["id"], "days_of_week": [0], "start_time": "09:00", "end_time": "10:00", "priority": 15,
    }, cookies=mis)
    assert rs.status_code == 200
    rid = rs.json()["id"]
    assert client.put(f"/api/schedules/{rid}", json={
        "screen_id": "651787", "name": "Temp Rule Renamed", "rule_type": "weekly",
        "show_id": menu_thu["id"], "days_of_week": [0, 1], "start_time": "09:00", "end_time": "11:00", "priority": 15,
    }, cookies=mis).status_code == 200
    assert client.delete(f"/api/schedules/{rid}", cookies=mis).status_code == 200

    # 4. Activity log populated & Push resets pending_changes to 0
    acts = client.get("/api/activities?limit=20", cookies=mis).json()
    assert len(acts) >= 5
    assert client.get("/api/health", cookies=mis).json()["counts"]["pending_changes"] > 0
    assert client.post("/api/push", cookies=mis).json()["pending_changes"] == 0
    assert client.get("/api/health", cookies=mis).json()["counts"]["pending_changes"] == 0


def test_unauthenticated_lockdown_and_open_player_endpoints(seeded_env):
    client = seeded_env["client"]
    protected_gets = [
        "/api/auth/me",
        "/api/health",
        "/api/screens",
        "/api/groups",
        "/api/media",
        "/api/playlists",
        "/api/shows",
        "/api/schedules",
        "/api/alerts",
        "/api/activities",
        "/media/video_29064500/thumb",
    ]
    for path in protected_gets:
        assert client.get(path).status_code == 401, f"Expected 401 for unauthenticated GET {path}"

    # Pi player endpoints remain accessible without human AD login
    assert client.get("/player/651830").status_code == 200
    assert client.get("/api/player/192.0.2.59/manifest").status_code == 200
    hb = client.post("/api/player/192.0.2.59/heartbeat", json={"ip": "192.0.2.59", "player_mode": "ondeck"})
    assert hb.status_code == 200
    # Video stream endpoint stays open for kiosks (Range 206 or 200)
    r_vid = client.head("/media/video_29064500", headers={"Range": "bytes=0-1023"})
    assert r_vid.status_code in (200, 206, 404)


def test_ad_login_groups_nested_rate_limit_and_logout(seeded_env, monkeypatch):
    client = seeded_env["client"]
    auth.clear_rate_limit_state()

    class _FakeAttr:
        def __init__(self, value):
            self.value = value
            self.values = value if isinstance(value, list) else [value]

    class _FakeEntry:
        def __init__(self, sam, display, mail, dn, member_of):
            self.sAMAccountName = _FakeAttr(sam)
            self.displayName = _FakeAttr(display)
            self.givenName = _FakeAttr(display.split(" ", 1)[0])
            self.sn = _FakeAttr(display.split(" ", 1)[-1] if " " in display else "")
            self.mail = _FakeAttr(mail)
            self.distinguishedName = _FakeAttr(dn)
            self.entry_dn = dn
            self.memberOf = _FakeAttr(member_of)

    users_db = {
        "alice.mis": ("pw-mis", _FakeEntry("alice.mis", "Alice MIS", "alice@example.com", "CN=Alice MIS,OU=Users,DC=ad,DC=example,DC=com", ["CN=MIS,OU=Groups,DC=ad,DC=example,DC=com"])),
        "bob.mktg": ("pw-mktg", _FakeEntry("bob.mktg", "Bob Marketing", "bob@example.com", "CN=Bob Mktg,OU=Users,DC=ad,DC=example,DC=com", ["CN=Marketing,OU=Groups,DC=ad,DC=example,DC=com"])),
        "carol.both": ("pw-both", _FakeEntry("carol.both", "Carol Both", "carol@example.com", "CN=Carol Both,OU=Users,DC=ad,DC=example,DC=com", ["CN=Marketing,OU=Groups,DC=ad,DC=example,DC=com", "CN=MIS,OU=Groups,DC=ad,DC=example,DC=com"])),
        "dave.nested": ("pw-nest", _FakeEntry("dave.nested", "Dave Nested", "dave@example.com", "CN=Dave Nested,OU=Users,DC=ad,DC=example,DC=com", ["CN=Digital-Team,OU=Groups,DC=ad,DC=example,DC=com"])),
        "eve.other": ("pw-other", _FakeEntry("eve.other", "Eve Other", "eve@example.com", "CN=Eve Other,OU=Users,DC=ad,DC=example,DC=com", ["CN=Accounting,OU=Groups,DC=ad,DC=example,DC=com", "CN=MIS-Test,OU=Groups,DC=ad,DC=example,DC=com"])),
    }

    class _FakeConn:
        def __init__(self, server, user, password, **kwargs):
            self.sam = auth.normalize_login_username(user)
            self.password = password
            self.result = {}
            self.entries = []

        def bind(self):
            rec = users_db.get(self.sam)
            if not rec or rec[0] != self.password:
                self.result = {"result": 49, "description": "invalidCredentials", "message": "data 52e"}
                return False
            self.result = {"result": 0, "description": "success", "message": ""}
            return True

        def search(self, search_base, search_filter, search_scope=None, attributes=None):
            if "1.2.840.113556.1.4.1941" in search_filter:
                # Only dave.nested is nested inside Marketing
                if self.sam == "dave.nested" and "(cn=Marketing)" in search_filter:
                    self.entries = [object()]
                else:
                    self.entries = []
                return True
            rec = users_db.get(self.sam)
            self.entries = [rec[1]] if rec else []
            return True

        def unbind(self):
            return True

    monkeypatch.setattr(config, "AD_DOMAIN", "ad.example.com")
    monkeypatch.setattr(config, "AD_SERVERS", ["dc1.ad.example.com"])
    monkeypatch.setattr(config, "AD_BASE_DN", "DC=ad,DC=example,DC=com")
    monkeypatch.setattr(auth.ldap3, "Server", lambda *a, **kw: object())
    monkeypatch.setattr(auth.ldap3, "Connection", _FakeConn)
    monkeypatch.setattr(auth.ldap3, "Tls", lambda *a, **kw: object())

    # 1. MIS login succeeds and sets HttpOnly cookie
    r_mis = client.post("/api/auth/login", json={"username": "EXAMPLE\\alice.mis", "password": "pw-mis"})
    assert r_mis.status_code == 200
    assert r_mis.json()["user"]["role"] == "mis"
    assert "httponly" in r_mis.headers.get("set-cookie", "").lower()
    alice_tok = r_mis.cookies.get(config.SESSION_COOKIE_NAME)
    assert alice_tok
    assert client.get("/api/auth/me", cookies={config.SESSION_COOKIE_NAME: alice_tok}).json()["user"]["username"] == "alice.mis"

    # 2. Logout clears cookie
    r_out = client.post("/api/auth/logout", cookies={config.SESSION_COOKIE_NAME: alice_tok})
    assert r_out.status_code == 200
    assert r_out.json()["authenticated"] is False

    # 3. Marketing login succeeds
    r_mktg = client.post("/api/auth/login", json={"username": "bob.mktg@ad.example.com", "password": "pw-mktg"})
    assert r_mktg.status_code == 200
    assert r_mktg.json()["user"]["role"] == "marketing"

    # 4. Both MIS + Marketing -> MIS precedence
    r_both = client.post("/api/auth/login", json={"username": "carol.both", "password": "pw-both"})
    assert r_both.status_code == 200
    assert r_both.json()["user"]["role"] == "mis"

    # 5. Nested group match succeeds
    r_nest = client.post("/api/auth/login", json={"username": "dave.nested", "password": "pw-nest"})
    assert r_nest.status_code == 200
    assert r_nest.json()["user"]["role"] == "marketing"

    # 6. Non-MIS / non-Marketing (even CN=MIS-Test) rejected with 403
    r_deny = client.post("/api/auth/login", json={"username": "eve.other", "password": "pw-other"})
    assert r_deny.status_code == 403

    # 7. Invalid password -> 401 and triggers 429 rate limit
    auth.clear_rate_limit_state()
    for _ in range(auth.MAX_FAILURES_PER_USER_IP):
        r_bad = client.post("/api/auth/login", json={"username": "alice.mis", "password": "wrong"})
        assert r_bad.status_code == 401
    r_rl = client.post("/api/auth/login", json={"username": "alice.mis", "password": "wrong"})
    assert r_rl.status_code == 429
    auth.clear_rate_limit_state()


def test_rbac_marketing_vs_mis_and_csrf(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    mktg = seeded_env["mktg_cookies"]

    # Marketing CAN read all dashboard APIs
    for path in ["/api/health", "/api/screens", "/api/groups", "/api/media", "/api/playlists", "/api/shows", "/api/schedules", "/api/alerts", "/api/activities"]:
        assert client.get(path, cookies=mktg).status_code == 200, f"Marketing should read {path}"

    # Marketing CAN edit content, schedules, default_show_id, and push
    rm = client.post("/api/media/url", json={"name": "Mktg Promo", "url": "https://example.com/mktg"}, cookies=mktg)
    assert rm.status_code == 200
    mid = rm.json()["id"]
    assert client.patch(f"/api/media/{mid}", json={"name": "Mktg Promo Updated"}, cookies=mktg).status_code == 200
    assert client.delete(f"/api/media/{mid}", cookies=mktg).status_code == 200

    shows = client.get("/api/shows", cookies=mktg).json()
    first_show = shows[0]["id"]
    orig_screen = next(s for s in client.get("/api/screens", cookies=mktg).json() if s["ip"] == "192.0.2.59")
    assert client.patch(f"/api/screens/{orig_screen['id']}", json={"default_show_id": first_show}, cookies=mktg).status_code == 200
    # Restore original default_show_id
    assert client.patch(f"/api/screens/{orig_screen['id']}", json={"default_show_id": orig_screen["default_show_id"] or ""}, cookies=mktg).status_code == 200

    assert client.post("/api/push", cookies=mktg).status_code == 200

    # Activity log captures Marketing actor
    acts = client.get("/api/activities?limit=15", cookies=mis).json()
    assert any("mktg.user" in (a.get("actor") or "") for a in acts)

    # Marketing CANNOT modify screen hardware/mode/groups, create screens, edit groups, or control alerts
    assert client.post("/api/screens", json={"name": "Rogue Screen"}, cookies=mktg).status_code == 403
    for payload in [
        {"name": "Renamed"},
        {"ip": "192.0.2.250"},
        {"orientation": "portrait"},
        {"resolution": "1080x1920"},
        {"player_mode": "ondeck"},
        {"groups": ["1848"]},
    ]:
        assert client.patch(f"/api/screens/{orig_screen['id']}", json=payload, cookies=mktg).status_code == 403, f"Expected 403 for {payload}"

    groups = client.get("/api/groups", cookies=mktg).json()
    assert client.put(f"/api/groups/{groups[0]['key']}", json={"name": "Hacked Group"}, cookies=mktg).status_code == 403
    assert client.post("/api/alerts/4061/trigger", json={"duration": 60}, cookies=mktg).status_code == 403
    assert client.post("/api/alerts/clear", cookies=mktg).status_code == 403

    # MIS CAN manage screens, groups, and alerts
    r_al = client.post("/api/alerts/4061/trigger", json={"duration": 60}, cookies=mis)
    assert r_al.status_code == 200
    assert client.post("/api/alerts/clear", cookies=mis).status_code == 200

    # CSRF Origin check blocks mismatched Origin/scheme on cookie-authenticated POST, allows matching Origin
    r_csrf_bad = client.post("/api/push", cookies=mis, headers={"Origin": "https://evil.example.com", "Host": "ondeck.example.com"})
    assert r_csrf_bad.status_code == 403
    r_csrf_scheme = client.post("/api/push", cookies=mis, headers={"Origin": "https://ondeck.example.com", "Host": "ondeck.example.com"})
    assert r_csrf_scheme.status_code == 403
    r_csrf_ok = client.post("/api/push", cookies=mis, headers={"Origin": "http://ondeck.example.com", "Host": "ondeck.example.com"})
    assert r_csrf_ok.status_code == 200
    r_csrf_sfs = client.post("/api/push", cookies=mis, headers={"Origin": "http://ondeck.example.com", "Host": "ondeck.example.com", "Sec-Fetch-Site": "cross-site"})
    assert r_csrf_sfs.status_code == 403

    # Reverse-proxy CSRF checks: trusted proxy honors X-Forwarded-Proto, blocks HTTP downgrade
    orig_is_trusted = auth._is_trusted_proxy
    orig_public_url = config.PUBLIC_URL
    orig_trusted_proxies = config.TRUSTED_PROXIES
    try:
        auth._is_trusted_proxy = lambda host: True
        r_tp_ok = client.post(
            "/api/push",
            cookies=mis,
            headers={
                "Origin": "https://ondeck.example.com",
                "Host": "ondeck.example.com",
                "X-Forwarded-Proto": "https",
            },
        )
        assert r_tp_ok.status_code == 200

        r_tp_downgrade = client.post(
            "/api/push",
            cookies=mis,
            headers={
                "Origin": "http://ondeck.example.com",
                "Host": "ondeck.example.com",
                "X-Forwarded-Proto": "https",
            },
        )
        assert r_tp_downgrade.status_code == 403

        # Without TRUSTED_PROXIES, exact match against configured ONDECK_PUBLIC_URL still succeeds
        auth._is_trusted_proxy = lambda host: False
        config.TRUSTED_PROXIES = []
        config.PUBLIC_URL = "https://ondeck.example.com"
        r_pub_ok = client.post(
            "/api/push",
            cookies=mis,
            headers={
                "Origin": "https://ondeck.example.com",
                "Host": "ondeck.example.com",
            },
        )
        assert r_pub_ok.status_code == 200

        r_pub_evil = client.post(
            "/api/push",
            cookies=mis,
            headers={
                "Origin": "https://evil.example.com",
                "Host": "ondeck.example.com",
            },
        )
        assert r_pub_evil.status_code == 403
    finally:
        auth._is_trusted_proxy = orig_is_trusted
        config.PUBLIC_URL = orig_public_url
        config.TRUSTED_PROXIES = orig_trusted_proxies


def test_fleet_parse_status_output():
    not_inst = "\n".join([
        "MODE=yodeck",
        "digital-signage.service=active/enabled",
        "yodeckwdg.service=active/enabled",
        "cb_daemon.service=active/enabled",
        "ondeck-agent.service=not-installed",
        "mgmt:sshd=active",
        "mgmt:snmpd=active",
        "mgmt:netdaemon.service=active",
    ])
    p1 = fleet.parse_status_output(not_inst)
    assert p1["mode"] == "yodeck"
    assert p1["installed"] is False
    assert p1["services"]["digital-signage.service"] == "active/enabled"
    assert p1["mgmt"]["sshd"] == "active"

    inst = "\n".join([
        "MODE=ondeck",
        "digital-signage.service=inactive/masked",
        "yodeckwdg.service=inactive/masked",
        "cb_daemon.service=inactive/masked",
        "ondeck-agent.service=active/enabled",
        "mgmt:sshd=active",
    ])
    p2 = fleet.parse_status_output(inst)
    assert p2["mode"] == "ondeck"
    assert p2["installed"] is True
    assert p2["services"]["ondeck-agent.service"] == "active/enabled"


def test_fleet_control_endpoints_rbac_and_lifecycle(seeded_env, monkeypatch):
    client = seeded_env["client"]
    client.cookies.clear()
    mis = seeded_env["mis_cookies"]
    mktg = seeded_env["mktg_cookies"]
    sid = "192.0.2.59"

    # Unauthenticated -> 401
    assert client.get(f"/api/screens/{sid}/player-status").status_code == 401
    assert client.post(f"/api/screens/{sid}/install-agent", json={"activate": False}).status_code == 401
    assert client.post(f"/api/screens/{sid}/switch-mode", json={"mode": "ondeck"}).status_code == 401

    # Marketing -> 403
    assert client.get(f"/api/screens/{sid}/player-status", cookies=mktg).status_code == 403
    assert client.post(f"/api/screens/{sid}/install-agent", json={"activate": False}, cookies=mktg).status_code == 403
    assert client.post(f"/api/screens/{sid}/switch-mode", json={"mode": "ondeck"}, cookies=mktg).status_code == 403

    # Invalid mode -> 422
    assert client.post(f"/api/screens/{sid}/switch-mode", json={"mode": "bogus"}, cookies=mis).status_code == 422

    # Mock remote jump-box actions
    def fake_run(ip, action, *, screen_id="", mode="", activate=False, server_url="", device_token=""):
        if action == "status":
            return {
                "ip": ip, "ok": True, "auth": "root_key",
                "output": "MODE=yodeck\ndigital-signage.service=active/enabled\nondeck-agent.service=not-installed",
                "mode": "yodeck", "installed": False,
                "services": {"digital-signage.service": "active/enabled", "ondeck-agent.service": "not-installed"},
                "mgmt": {"sshd": "active"}, "not_installed": False,
            }
        if action == "install":
            return {
                "ip": ip, "ok": True, "auth": "root_key",
                "output": "[OK] Installed\nMODE=yodeck\nondeck-agent.service=inactive/disabled",
                "mode": "yodeck", "installed": True,
                "services": {"ondeck-agent.service": "inactive/disabled"},
                "mgmt": {"sshd": "active"}, "not_installed": False,
            }
        if action == "switch" and mode == "missing_agent":
            return {
                "ip": ip, "ok": False, "auth": "root_key",
                "output": "ondeck-agent is not installed on this player yet.",
                "mode": "unknown", "installed": False,
                "services": {}, "mgmt": {}, "not_installed": True,
            }
        return {
            "ip": ip, "ok": True, "auth": "root_key",
            "output": f"MODE={mode}\nondeck-agent.service={'active/enabled' if mode == 'ondeck' else 'inactive/disabled'}",
            "mode": mode, "installed": True,
            "services": {}, "mgmt": {"sshd": "active"}, "not_installed": False,
        }

    monkeypatch.setattr(fleet, "run_remote_action", fake_run)

    st = client.get(f"/api/screens/{sid}/player-status", cookies=mis)
    assert st.status_code == 200
    assert st.json()["mode"] == "yodeck"
    assert st.json()["installed"] is False

    ins = client.post(f"/api/screens/{sid}/install-agent", json={"activate": False}, cookies=mis)
    assert ins.status_code == 200
    assert ins.json()["installed"] is True

    sw_on = client.post(f"/api/screens/{sid}/switch-mode", json={"mode": "ondeck"}, cookies=mis)
    assert sw_on.status_code == 200
    assert sw_on.json()["mode"] == "ondeck"
    atm = next(s for s in client.get("/api/screens", cookies=mis).json() if s["ip"] == sid)
    assert atm["player_mode"] == "ondeck"

    sw_off = client.post(f"/api/screens/{sid}/switch-mode", json={"mode": "yodeck"}, cookies=mis)
    assert sw_off.status_code == 200
    assert sw_off.json()["mode"] == "yodeck"
    atm2 = next(s for s in client.get("/api/screens", cookies=mis).json() if s["ip"] == sid)
    assert atm2["player_mode"] == "yodeck"

    acts = client.get("/api/activities?limit=10", cookies=mis).json()
    assert any("switched mode to ondeck" in (a.get("action") or "") for a in acts)
    assert any("installed OnDeck agent" in (a.get("action") or "") for a in acts)

    # Not-installed response maps to 400
    monkeypatch.setattr(
        fleet, "run_remote_action",
        lambda ip, action, **kw: {
            "ip": ip, "ok": False, "auth": "root_key",
            "output": "ondeck-agent is not installed on this player yet.",
            "mode": "unknown", "installed": False, "services": {}, "mgmt": {}, "not_installed": True,
        },
    )
    sw_missing = client.post(f"/api/screens/{sid}/switch-mode", json={"mode": "ondeck"}, cookies=mis)
    assert sw_missing.status_code == 400


def test_provision_bundle_rbac_zip_syntax_and_no_secret_leak(seeded_env, tmp_path):
    client = seeded_env["client"]
    client.cookies.clear()
    mis = seeded_env["mis_cookies"]
    mktg = seeded_env["mktg_cookies"]

    # Unauth -> 401
    assert client.get("/api/provision/defaults").status_code == 401
    assert client.post("/api/provision/bundle", json={"name": "New Lobby"}).status_code == 401

    # Marketing -> 403
    assert client.get("/api/provision/defaults", cookies=mktg).status_code == 403
    assert client.post("/api/provision/bundle", json={"name": "New Lobby"}, cookies=mktg).status_code == 403

    # MIS defaults never expose PSK
    r_def = client.get("/api/provision/defaults", cookies=mis)
    assert r_def.status_code == 200
    assert "wifi_psk" not in r_def.json()

    # Create new screen & generate Windows ZIP bundle (Wi-Fi + fallback password)
    secret_pw = "SuperSecretPiPass!99"
    secret_psk = "TestWifiPsk!2026"
    r_zip = client.post(
        "/api/provision/bundle",
        json={
            "create_screen": True,
            "name": "Lobby Test Pi",
            "orientation": "portrait",
            "rotation": "right",
            "resolution": "1080x1920",
            "network_mode": "wifi",
            "wifi_ssid": "SignageWiFi",
            "use_default_wifi_psk": False,
            "wifi_psk": secret_psk,
            "admin_user": "ondeck",
            "admin_password": secret_pw,
        },
        cookies=mis,
    )
    assert r_zip.status_code == 200
    assert r_zip.headers["content-type"] == "application/zip"
    assert "OnDeck-Provision-ondeck-lobby-test-pi.zip" in r_zip.headers["content-disposition"]

    zf = zipfile.ZipFile(io.BytesIO(r_zip.content))
    names = set(zf.namelist())
    expected = {
        "Launch-OnDeck-Provisioner.cmd",
        "OnDeck-Pi-Provisioner.ps1",
        "README.txt",
        "payload/provision-config.json",
        "payload/bootfs/ssh",
        "payload/bootfs/firstrun.sh",
        "payload/bootfs/user-data",
        "payload/bootfs/userconf.txt",
        "payload/bootfs/ondeck/ondeck-firstboot.service",
        "payload/bootfs/ondeck/firstboot.sh",
        "payload/bootfs/ondeck/agent.py",
        "payload/bootfs/ondeck/ondeck-switch",
        "payload/bootfs/ondeck/ondeck-agent.service",
    }
    assert expected.issubset(names)

    # Windows scripts must be pure 7-bit ASCII so PowerShell 5.1 parses them cleanly without BOM
    for win_name in ("OnDeck-Pi-Provisioner.ps1", "Launch-OnDeck-Provisioner.cmd"):
        zf.read(win_name).decode("ascii")

    # All Linux bootfs files must be UTF-8 without BOM and Unix LF only
    for name in names:
        if name.startswith("payload/bootfs/"):
            raw = zf.read(name)
            assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM found in {name}"
            assert b"\r\n" not in raw, f"CRLF found in {name}"

    # userconf.txt uses SHA-512 crypt hash ($6$), never plaintext password
    userconf = zf.read("payload/bootfs/userconf.txt").decode("utf-8")
    assert userconf.startswith("ondeck:$6$")
    assert secret_pw not in userconf

    # cloud-init user-data parses cleanly as YAML
    ud = yaml.safe_load(zf.read("payload/bootfs/user-data").decode("utf-8"))
    assert ud["hostname"] == "ondeck-lobby-test-pi"

    # bash -n validation on shell scripts inside the ZIP
    for sh_name in ("payload/bootfs/firstrun.sh", "payload/bootfs/ondeck/firstboot.sh", "payload/bootfs/ondeck/ondeck-switch"):
        sh_path = tmp_path / Path(sh_name).name
        sh_path.write_bytes(zf.read(sh_name))
        proc = subprocess.run(["bash", "-n", str(sh_path)], capture_output=True, text=True)
        assert proc.returncode == 0, f"bash -n failed for {sh_name}: {proc.stderr}"

    # Verify clock-sync fallback, EXIT trap, apt retry, and systemd restart settings
    fb_sh = zf.read("payload/bootfs/ondeck/firstboot.sh").decode("utf-8")
    assert "date -s" in fb_sh
    assert "trap on_exit EXIT" in fb_sh
    assert "attempt in 1 2 3" in fb_sh
    fb_svc = zf.read("payload/bootfs/ondeck/ondeck-firstboot.service").decode("utf-8")
    assert "Restart=on-failure" in fb_svc
    assert "time-sync.target" in fb_svc
    assert "Type=oneshot" not in fb_svc

    # Activity log records bundle generation with no secret leaks
    acts = client.get("/api/activities?limit=10", cookies=mis).json()
    prov_act = next(a for a in acts if "provisioning bundle" in (a.get("action") or ""))
    assert secret_pw not in json.dumps(prov_act)
    assert secret_psk not in json.dumps(prov_act)

    # Key-only mode (no admin_password): still includes userconf.txt, locks password, masks userconfig.service, renames pi
    r_key = client.post(
        "/api/provision/bundle",
        json={
            "create_screen": True,
            "name": "Key Only Pi",
            "orientation": "landscape",
            "rotation": "normal",
            "resolution": "1920x1080",
            "network_mode": "ethernet",
            "admin_user": "ondeck",
        },
        cookies=mis,
    )
    assert r_key.status_code == 200
    zf2 = zipfile.ZipFile(io.BytesIO(r_key.content))
    uc2 = zf2.read("payload/bootfs/userconf.txt").decode("utf-8")
    assert uc2.startswith("ondeck:$6$")
    fr2 = zf2.read("payload/bootfs/firstrun.sh").decode("utf-8")
    assert "passwd -l ondeck" in fr2
    assert "ln -sf /dev/null /etc/systemd/system/userconfig.service" in fr2
    assert "usermod -l ondeck" in fr2
    assert "/opt/ondeck-agent/staged" in fr2
    ud2 = yaml.safe_load(zf2.read("payload/bootfs/user-data").decode("utf-8"))
    assert ud2["ssh_pwauth"] is False
    assert ud2["users"][1]["lock_passwd"] is True
    for sh_name in ("payload/bootfs/firstrun.sh", "payload/bootfs/ondeck/firstboot.sh"):
        sh_path = tmp_path / ("keyonly_" + Path(sh_name).name)
        sh_path.write_bytes(zf2.read(sh_name))
        proc = subprocess.run(["bash", "-n", str(sh_path)], capture_output=True, text=True)
        assert proc.returncode == 0, f"bash -n failed for key-only {sh_name}: {proc.stderr}"


def test_agent_rotation_and_chromium_fallback(tmp_path, monkeypatch):
    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_rot", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setattr(mod.os.path, "exists", lambda p: p == "/usr/bin/chromium")
    assert mod._resolve_chromium_bin("/usr/bin/chromium-browser") == "/usr/bin/chromium"

    # HardwareVideoPlayer command construction & capability shape
    cfg = mod.load_config(None)
    cfg["cache_dir"] = str(tmp_path / "cache")
    cfg["rotation"] = "right"
    st = mod.AgentState(cfg)
    hw = mod.HardwareVideoPlayer(st)
    caps = hw.capabilities()
    assert set(caps.keys()) == {"hw_video", "width", "height", "orientation"}
    assert caps["orientation"] == 90
    cmd = hw.build_command("/tmp/test.mp4", fit="crop", mute=True, loop=True, duration=-1)
    assert "--aspect-mode" in cmd and "fill" in cmd
    assert "--orientation" in cmd and "90" in cmd
    assert "--loop" in cmd
    assert "--vol" in cmd and "-6000" in cmd


def test_screen_delete_push_device_info_actions_and_screenshot(seeded_env, monkeypatch):
    client = seeded_env["client"]
    client.cookies.clear()
    mis = seeded_env["mis_cookies"]
    mktg = seeded_env["mktg_cookies"]

    # Create a disposable screen inside a group with a schedule rule
    r_sc = client.post(
        "/api/screens",
        json={"name": "Disposable Test Pi", "ip": "192.0.2.251", "groups": ["1848"]},
        cookies=mis,
    )
    assert r_sc.status_code == 200
    sid = r_sc.json()["id"]
    shows = client.get("/api/shows", cookies=mis).json()
    r_rule = client.post(
        "/api/schedules",
        json={
            "screen_id": sid, "name": "Temp Rule", "rule_type": "weekly",
            "show_id": shows[0]["id"], "days_of_week": [0], "start_time": "08:00", "end_time": "09:00",
        },
        cookies=mis,
    )
    assert r_rule.status_code == 200
    rule_id = r_rule.json()["id"]

    # Also ensure group membership records sid
    g_atms = next(g for g in client.get("/api/groups", cookies=mis).json() if g["key"] == "1848")
    client.put(f"/api/groups/1848", json={"screen_ids": sorted(set(g_atms["screen_ids"]) | {sid})}, cookies=mis)

    # 1. Per-screen push: unauth -> 401, Marketing -> 200, MIS -> 200 (updates last_pushed)
    client.cookies.clear()
    assert client.post(f"/api/screens/{sid}/push").status_code == 401
    p_mktg = client.post(f"/api/screens/{sid}/push", cookies=mktg)
    assert p_mktg.status_code == 200
    assert p_mktg.json()["status"] == "pushed"
    p_mis = client.post(f"/api/screens/{sid}/push", cookies=mis)
    assert p_mis.status_code == 200
    assert p_mis.json()["last_pushed"]
    sc_after_push = next(s for s in client.get("/api/screens", cookies=mis).json() if s["id"] == sid)
    assert sc_after_push["last_pushed"] == p_mis.json()["last_pushed"]

    # 2. device-info, device-action, screenshot RBAC
    client.cookies.clear()
    assert client.get(f"/api/screens/{sid}/device-info").status_code == 401
    assert client.post(f"/api/screens/{sid}/device-action", json={"command": "reload_player"}).status_code == 401
    assert client.get(f"/api/screens/{sid}/screenshot").status_code == 401
    assert client.get(f"/api/screens/{sid}/device-info", cookies=mktg).status_code == 403
    assert client.post(f"/api/screens/{sid}/device-action", json={"command": "reload_player"}, cookies=mktg).status_code == 403
    assert client.get(f"/api/screens/{sid}/screenshot", cookies=mktg).status_code == 403

    # Invalid command / volume -> 422
    assert client.post(f"/api/screens/{sid}/device-action", json={"command": "rm_rf"}, cookies=mis).status_code == 422
    assert client.post(f"/api/screens/{sid}/device-action", json={"command": "set_volume", "volume": 150}, cookies=mis).status_code == 422

    # Mock fleet calls
    fake_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake"
    monkeypatch.setattr(fleet, "get_device_info", lambda ip: {
        "ip": ip, "ok": True, "auth": "root_key", "output": "MODE=ondeck",
        "mode": "ondeck", "installed": True,
        "services": {"ondeck-agent.service": "active/enabled"},
        "mgmt": {"sshd": "active"},
        "info": {"hostname": "ondeck-test", "cpu_temp_c": 41.2, "mem_total_mb": 3792, "mem_used_mb": 420},
    })
    monkeypatch.setattr(fleet, "run_device_action", lambda ip, command, **kw: {
        "ip": ip, "ok": True, "auth": "root_key", "output": f"Executed {command}",
        "mode": "ondeck", "installed": True, "services": {}, "mgmt": {},
    })
    monkeypatch.setattr(fleet, "capture_screenshot", lambda ip: {
        "ip": ip, "ok": True, "auth": "root_key", "png_bytes": fake_png,
        "width": 960, "height": 540, "method": "x11", "output": "Captured",
    })

    di = client.get(f"/api/screens/{sid}/device-info", cookies=mis)
    assert di.status_code == 200
    assert di.json()["info"]["cpu_temp_c"] == 41.2
    assert di.json()["mode"] == "ondeck"

    da = client.post(f"/api/screens/{sid}/device-action", json={"command": "set_volume", "volume": 75, "muted": False}, cookies=mis)
    assert da.status_code == 200
    assert "Executed set_volume" in da.json()["output"]

    ss = client.get(f"/api/screens/{sid}/screenshot", cookies=mis)
    assert ss.status_code == 200
    assert ss.headers["content-type"] == "image/png"
    assert ss.content.startswith(b"\x89PNG")

    acts = client.get("/api/activities?limit=15", cookies=mis).json()
    assert any("ran set_volume" in (a.get("action") or "") for a in acts)

    # 3. DELETE /api/screens/{id}: unauth -> 401, Marketing -> 403, MIS -> 200 + cleanup
    client.cookies.clear()
    assert client.delete(f"/api/screens/{sid}").status_code == 401
    assert client.delete(f"/api/screens/{sid}", cookies=mktg).status_code == 403
    rd = client.delete(f"/api/screens/{sid}", cookies=mis)
    assert rd.status_code == 200
    assert rd.json()["deleted"] == sid

    # Verify screen, schedule rule, and group membership are gone
    assert all(s["id"] != sid for s in client.get("/api/screens", cookies=mis).json())
    assert all(r["id"] != rule_id for r in client.get("/api/schedules", cookies=mis).json())
    g_atms_after = next(g for g in client.get("/api/groups", cookies=mis).json() if g["key"] == "1848")
    assert sid not in g_atms_after["screen_ids"]
    assert client.delete(f"/api/screens/{sid}", cookies=mis).status_code == 404


def test_agent_release_endpoints_and_heartbeat_hints(seeded_env):
    import hashlib
    client = seeded_env["client"]
    client.cookies.clear()
    mis = seeded_env["mis_cookies"]

    # Unauthenticated kiosk endpoints succeed
    r_meta = client.get("/api/player/agent/meta")
    assert r_meta.status_code == 200
    meta = r_meta.json()
    assert len(meta["agent_sha256"]) == 64
    assert len(meta["switch_sha256"]) == 64
    assert len(meta["player_ui_version"]) == 12
    assert meta["version"]

    r_ag = client.get("/api/player/agent/file/agent.py")
    assert r_ag.status_code == 200
    assert hashlib.sha256(r_ag.content).hexdigest() == meta["agent_sha256"]
    assert r_ag.headers["x-content-sha256"] == meta["agent_sha256"]

    r_sw = client.get("/api/player/agent/file/ondeck-switch")
    assert r_sw.status_code == 200
    assert hashlib.sha256(r_sw.content).hexdigest() == meta["switch_sha256"]

    # Strict allowlist blocks other files / traversal
    assert client.get("/api/player/agent/file/install.sh").status_code == 404
    assert client.get("/api/player/agent/file/..%2Fserver%2Fconfig.py").status_code == 404

    # Manifest carries player_ui_version
    rm = client.get("/api/player/192.0.2.59/manifest")
    assert rm.status_code == 200
    assert rm.json()["player_ui_version"] == meta["player_ui_version"]

    # Heartbeat returns release hints & logs version transition
    hb1 = client.post("/api/player/192.0.2.59/heartbeat", json={"agent_version": "1.0.0 (oldhash1)"})
    assert hb1.status_code == 200
    assert hb1.json()["agent_sha256"] == meta["agent_sha256"]
    assert hb1.json()["switch_sha256"] == meta["switch_sha256"]
    assert hb1.json()["player_ui_version"] == meta["player_ui_version"]

    hb2 = client.post("/api/player/192.0.2.59/heartbeat", json={"agent_version": meta["agent_build"]})
    assert hb2.status_code == 200
    acts = client.get("/api/activities?limit=15", cookies=mis).json()
    assert any(
        a.get("action") == "auto-updated agent" and "1.0.0 (oldhash1)" in (a.get("details") or "")
        for a in acts
    )


def test_agent_self_updater_verify_reject_and_atomic_swap(tmp_path):
    import hashlib
    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_upd", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    local_agent = tmp_path / "agent.py"
    local_switch = tmp_path / "ondeck-switch"
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    orig_agent = b"def main():\n    return 'v1'\n"
    orig_switch = b"#!/usr/bin/env bash\necho v1\n"
    local_agent.write_bytes(orig_agent)
    local_switch.write_bytes(orig_switch)

    cfg = {
        "server_url": "http://127.0.0.1:9",
        "cache_dir": str(cache_dir),
        "auto_update": True,
        "allow_unsigned_updates": True,
    }
    upd = mod.SelfUpdater(cfg, agent_path=str(local_agent), switch_path=str(local_switch), jitter=False)

    # 1. Matching SHA -> no-op
    orig_sha = hashlib.sha256(orig_agent).hexdigest()
    sw_sha = hashlib.sha256(orig_switch).hexdigest()
    assert upd.check_and_apply({"agent_sha256": orig_sha, "switch_sha256": sw_sha, "agent_sig_b64": ""}) is False

    # 2. Mismatched download SHA -> rejected, original untouched
    bad_expected = hashlib.sha256(b"different").hexdigest()
    upd._download_file = lambda fn, dest: Path(dest).write_bytes(b"def main():\n    return 'tampered'\n")
    assert upd.check_and_apply({"agent_sha256": bad_expected, "switch_sha256": sw_sha, "agent_sig_b64": ""}) is False
    assert local_agent.read_bytes() == orig_agent

    # 3. Invalid Python syntax (even with matching SHA) -> rejected, original untouched
    broken_code = b"def main(:\n    broken syntax\n"
    broken_sha = hashlib.sha256(broken_code).hexdigest()
    upd._download_file = lambda fn, dest: Path(dest).write_bytes(broken_code)
    assert upd.check_and_apply({"agent_sha256": broken_sha, "switch_sha256": sw_sha, "agent_sig_b64": ""}) is False
    assert local_agent.read_bytes() == orig_agent

    # 4. Valid update -> atomically swaps, writes .bak, updates switch, returns True
    new_agent = b"AGENT_VERSION = '1.2.0'\ndef main():\n    return 'v2'\n"
    new_agent_sha = hashlib.sha256(new_agent).hexdigest()
    new_switch = b"#!/usr/bin/env bash\necho v2\n"
    new_switch_sha = hashlib.sha256(new_switch).hexdigest()
    upd._download_file = lambda fn, dest: Path(dest).write_bytes(new_agent if fn == "agent.py" else new_switch)
    assert upd.check_and_apply({"agent_sha256": new_agent_sha, "switch_sha256": new_switch_sha, "agent_sig_b64": "", "switch_sig_b64": "", "version": "1.2.0"}) is True
    assert local_agent.read_bytes() == new_agent
    assert (tmp_path / "agent.py.bak").read_bytes() == orig_agent
    assert local_switch.read_bytes() == new_switch


def test_overhaul_screen_fields_network_alert_stop_and_mute_defaults(seeded_env, monkeypatch):
    client = seeded_env["client"]
    client.cookies.clear()
    mis = seeded_env["mis_cookies"]
    mktg = seeded_env["mktg_cookies"]

    # 1. Default sound_output='muted', muted=True, volume=0 on screens
    screens = client.get("/api/screens", cookies=mis).json()
    target = next(s for s in screens if s["ip"] == "192.0.2.59")
    sid = target["id"]
    assert target["sound_output"] == "muted"
    assert target["muted"] is True
    assert target["volume"] == 0

    # 2. New screen fields require MIS role (Marketing gets 403)
    for payload in [
        {"description": "Main lobby display"},
        {"tags": ["lobby", "4k"]},
        {"rotation": "left"},
        {"sound_output": "hdmi"},
        {"volume": 25},
        {"muted": False},
        {"overscan": {"top": 4, "right": 4, "bottom": 4, "left": 4}},
        {"network_config": {"wifi_enabled": True, "wifi_ssid": "SignageWiFi"}},
    ]:
        r_mktg = client.patch(f"/api/screens/{sid}", json=payload, cookies=mktg)
        assert r_mktg.status_code == 403, f"Expected 403 for Marketing PATCH {payload}"

    # MIS can update them and network_config strips any secret-like keys
    r_upd = client.patch(
        f"/api/screens/{sid}",
        json={
            "description": "Updated lobby note",
            "tags": ["lobby", "horizontal"],
            "rotation": "normal",
            "sound_output": "muted",
            "volume": 0,
            "muted": True,
            "overscan": {"top": 2, "right": 2, "bottom": 2, "left": 2},
            "network_config": {"ethernet_dhcp": True, "wifi_enabled": False, "wifi_psk": "MUST_STRIP"},
        },
        cookies=mis,
    )
    assert r_upd.status_code == 200
    sc_upd = r_upd.json()
    assert sc_upd["description"] == "Updated lobby note"
    assert sc_upd["tags"] == ["lobby", "horizontal"]
    assert sc_upd["sound_output"] == "muted"
    assert sc_upd["muted"] is True
    assert sc_upd["volume"] == 0
    assert sc_upd["overscan"]["top"] == 2
    assert "wifi_psk" not in sc_upd["network_config"]
    assert "MUST_STRIP" not in json.dumps(sc_upd)

    # 3. wifi-scan RBAC (401 / 403 / 200)
    client.cookies.clear()
    assert client.get(f"/api/screens/{sid}/wifi-scan").status_code == 401
    assert client.get(f"/api/screens/{sid}/wifi-scan", cookies=mktg).status_code == 403
    monkeypatch.setattr(
        fleet,
        "scan_wifi",
        lambda ip: {
            "ip": ip, "ok": True, "auth": "root_key", "output": "ok",
            "networks": [{"ssid": "SignageWiFi", "signal": 82, "security": "WPA2", "freq": "5 GHz"}],
        },
    )
    r_scan = client.get(f"/api/screens/{sid}/wifi-scan", cookies=mis)
    assert r_scan.status_code == 200
    assert r_scan.json()["networks"][0]["ssid"] == "SignageWiFi"

    # 4. set_network resolves config.WIFI_PSK when use_default_wifi_psk=True without leaking PSK
    orig_psk = config.WIFI_PSK
    default_secret = "DefaultTestWifiSecret#2026"
    config.WIFI_PSK = default_secret
    captured = {}

    def fake_dev_action(ip, command, **kw):
        captured["ip"] = ip
        captured["command"] = command
        captured.update(kw)
        return {
            "ip": ip, "ok": True, "auth": "root_key", "output": "Network applied (DHCP)",
            "mode": "ondeck", "installed": True, "services": {}, "mgmt": {},
        }

    monkeypatch.setattr(fleet, "run_device_action", fake_dev_action)
    try:
        r_net = client.post(
            f"/api/screens/{sid}/device-action",
            json={
                "command": "set_network",
                "ethernet_dhcp": True,
                "wifi_enabled": True,
                "wifi_ssid": "SignageWiFi",
                "wifi_mode": "wpa",
                "use_default_wifi_psk": True,
                "wifi_5ghz": True,
                "ntp_servers": "192.0.2.1",
            },
            cookies=mis,
        )
        assert r_net.status_code == 200
        assert captured["command"] == "set_network"
        assert captured["wifi_psk"] == default_secret
        assert default_secret not in r_net.text
        acts = client.get("/api/activities?limit=10", cookies=mis).json()
        assert default_secret not in json.dumps(acts)
        sc_after = next(s for s in client.get("/api/screens", cookies=mis).json() if s["id"] == sid)
        assert sc_after["network_config"]["wifi_ssid"] == "SignageWiFi"
        assert sc_after["network_config"]["wifi_enabled"] is True
        assert default_secret not in json.dumps(sc_after)
    finally:
        config.WIFI_PSK = orig_psk

    # 5. POST /api/alerts/{id}/stop stops only the targeted alert
    assert client.post("/api/alerts/4061/trigger", json={"duration": 300}, cookies=mis).status_code == 200
    assert client.post("/api/alerts/4463/trigger", json={"duration": 300}, cookies=mis).status_code == 200
    client.cookies.clear()
    assert client.post("/api/alerts/4061/stop").status_code == 401
    assert client.post("/api/alerts/4061/stop", cookies=mktg).status_code == 403
    r_stop = client.post("/api/alerts/4061/stop", cookies=mis)
    assert r_stop.status_code == 200
    assert r_stop.json()["active"] is False
    alerts_now = {a["id"]: a for a in client.get("/api/alerts", cookies=mis).json()}
    assert alerts_now[4061]["active"] is False
    assert alerts_now[4463]["active"] is True
    assert client.post("/api/alerts/clear", cookies=mis).status_code == 200

    # 6. agent.py & provisioner.py default to mute_audio=True / sound_output='muted'
    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_mute", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    default_cfg = mod.load_config(None)
    assert default_cfg["mute_audio"] is True
    assert default_cfg["sound_output"] == "muted"

    fb_sh = provisioner.generate_firstboot_sh({
        "screen_id": "screen_mute_chk",
        "screen_name": "Mute Check",
        "server_url": "https://ondeck.example.com",
        "orientation": "landscape",
        "rotation": "normal",
        "resolution": "1920x1080",
        "network_mode": "ethernet",
    })
    import base64 as _b64, re as _re
    m_cfg = _re.search(r'python3 - "\$CHROMIUM_BIN" (\S+) << \'PYEOF\'', fb_sh)
    assert m_cfg, "Missing base64 agent config payload in firstboot.sh"
    embedded_cfg = json.loads(_b64.b64decode(m_cfg.group(1).strip("'\"")).decode("utf-8"))
    assert embedded_cfg["mute_audio"] is True
    assert embedded_cfg["sound_output"] == "muted"


def test_agent_standalone_url_and_cdp_navigate(tmp_path, monkeypatch):
    import base64
    import hashlib
    import http.server
    import struct
    import threading

    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_cdp", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. extract_standalone_url cases
    assert mod.extract_standalone_url({
        "mode": "alert",
        "alert": {"url": "https://alerts.example.com/live"},
        "regions": [{"kind": "url", "url": "https://alerts.example.com/live"}],
    }) == "https://alerts.example.com/live"
    assert mod.extract_standalone_url({
        "mode": "show",
        "regions": [{"kind": "url", "url": "https://example.com/sign"}],
    }) == "https://example.com/sign"
    assert mod.extract_standalone_url({
        "mode": "show",
        "regions": [{"kind": "playlist", "items": [{"type": "url", "url": "https://alerts.example.com/bonus.html"}]}],
    }) == "https://alerts.example.com/bonus.html"
    # Multi-item playlist -> None
    assert mod.extract_standalone_url({
        "mode": "show",
        "regions": [{"kind": "playlist", "items": [
            {"type": "url", "url": "https://example.com/a"},
            {"type": "image", "url": "/cache/a.png"},
        ]}],
    }) is None
    # Multi-region HTML overlay show -> None
    assert mod.extract_standalone_url({
        "mode": "show",
        "regions": [
            {"kind": "url", "url": "https://example.com/bg"},
            {"kind": "html", "html": "<div>Overlay</div>"},
        ],
    }) is None
    # Non-http scheme -> None
    assert mod.extract_standalone_url({
        "mode": "alert",
        "alert": {"url": "javascript:alert(1)"},
        "regions": [{"kind": "url", "url": "javascript:alert(1)"}],
    }) is None

    # 2. cdp_navigate against a real in-process mock HTTP + RFC 6455 WebSocket server
    received = {}
    return_error = {"flag": False}

    class _MockCDPHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            if self.path == "/json/list":
                port = self.server.server_address[1]
                body = json.dumps([
                    {"type": "page", "url": "devtools://devtools/inspector.html", "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/skip"},
                    {"type": "page", "url": "http://127.0.0.1:8787/player", "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/main"},
                ]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if self.path == "/devtools/page/main" and self.headers.get("Upgrade", "").lower() == "websocket":
                key = self.headers["Sec-WebSocket-Key"]
                accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC5B5B1").encode("ascii")).digest()).decode("ascii")
                self.wfile.write(
                    f"HTTP/1.1 101 Switching Protocols\r\n"
                    f"Upgrade: websocket\r\n"
                    f"Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode("ascii")
                )
                self.wfile.flush()
                # Loop over incoming masked client frames until Page.navigate arrives
                while True:
                    hdr2 = self.rfile.read(2)
                    if len(hdr2) < 2:
                        break
                    b0, b1 = hdr2
                    assert (b0 & 0x0F) == 0x1
                    assert (b1 & 0x80) != 0
                    ln = b1 & 0x7F
                    if ln == 126:
                        ln = struct.unpack("!H", self.rfile.read(2))[0]
                    elif ln == 127:
                        ln = struct.unpack("!Q", self.rfile.read(8))[0]
                    mask = self.rfile.read(4)
                    raw = self.rfile.read(ln)
                    decoded = bytes(b ^ mask[i & 3] for i, b in enumerate(raw))
                    cmd_obj = json.loads(decoded.decode("utf-8"))
                    received.setdefault("methods", []).append(cmd_obj["method"])
                    cid = cmd_obj["id"]
                    msgs = []
                    if cmd_obj["method"] == "Page.navigate":
                        received["cmd"] = cmd_obj
                        msgs.append({"method": "Page.frameStartedLoading", "params": {}})
                        if return_error["flag"]:
                            msgs.append({"id": cid, "error": {"code": -32000, "message": "boom"}})
                        else:
                            msgs.append({"id": cid, "result": {"frameId": "ABC"}})
                    else:
                        msgs.append({"id": cid, "result": {}})
                    for m_obj in msgs:
                        msg_b = json.dumps(m_obj).encode("utf-8")
                        hdr = bytearray([0x81])
                        if len(msg_b) < 126:
                            hdr.append(len(msg_b))
                        else:
                            hdr.append(126)
                            hdr.extend(struct.pack("!H", len(msg_b)))
                        self.wfile.write(bytes(hdr) + msg_b)
                    self.wfile.flush()
                    if cmd_obj["method"] == "Page.navigate":
                        break
                return

            self.send_error(404)

    class _Srv(http.server.ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    srv = _Srv(("127.0.0.1", 0), _MockCDPHandler)
    cdp_port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        target = "https://alerts.example.com/live"
        ok, detail = mod.cdp_navigate(cdp_port, target, timeout=3.0)
        assert ok is True, detail
        assert received["cmd"]["method"] == "Page.navigate"
        assert received["cmd"]["params"]["url"] == target

        return_error["flag"] = True
        ok_err, detail_err = mod.cdp_navigate(cdp_port, target, timeout=3.0)
        assert ok_err is False
        assert "boom" in detail_err
    finally:
        srv.shutdown()
        srv.server_close()

    # 3. KioskController.reconcile(): navigate on change, no-op on same URL, restart fallback on CDP error
    cfg = mod.load_config(None)
    cfg["cache_dir"] = str(tmp_path / "cache")
    cfg["cdp_port"] = 9999
    stop_ev = threading.Event()
    kiosk = mod.KioskController(cfg, None, stop_ev)

    class _FakeProc:
        def poll(self):
            return None

    kiosk._proc = _FakeProc()
    kiosk.active_url = kiosk.player_url

    nav_calls = []
    monkeypatch.setattr(mod, "cdp_navigate_with_transition", lambda port, url, timeout=4.0, enter_transition=None, prev_script_id=None: (nav_calls.append((port, url)), (True, "ok", None))[1])
    alert_manifest = {
        "mode": "alert",
        "alert": {"url": "https://alerts.example.com/live"},
        "regions": [{"kind": "url", "url": "https://alerts.example.com/live"}],
    }
    kiosk.reconcile(alert_manifest)
    assert nav_calls == [(9999, "https://alerts.example.com/live")]
    assert kiosk.active_url == "https://alerts.example.com/live"
    assert kiosk.is_external_active() is True

    # Calling reconcile again with same manifest must NOT re-navigate (avoids Angular reload loops)
    kiosk.reconcile(alert_manifest)
    assert len(nav_calls) == 1

    # Falling back to normal show triggers navigation back to player_url; CDP failure requests restart
    monkeypatch.setattr(mod, "cdp_navigate_with_transition", lambda port, url, timeout=4.0, enter_transition=None, prev_script_id=None: (False, "conn refused", None))
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    kiosk.reconcile({"mode": "show", "regions": [{"kind": "playlist", "items": [{"type": "image", "url": "/cache/a.png"}]}]})
    assert kiosk.is_external_active() is False
    assert kiosk._restart_requested.is_set() is True


def test_transitions_api_manifest_and_agent_temp_url(seeded_env, tmp_path, monkeypatch):
    client = seeded_env["client"]
    client.cookies.clear()
    mis = seeded_env["mis_cookies"]
    mktg = seeded_env["mktg_cookies"]

    # 1. Playlist transition CRUD, validation (422), Marketing edit (200), and manifest delivery
    rp_bad = client.post(
        "/api/playlists",
        json={"name": "Bad Trans", "transition_type": "star_wipe", "items": []},
        cookies=mktg,
    )
    assert rp_bad.status_code == 422

    rp = client.post(
        "/api/playlists",
        json={"name": "Smooth Playlist", "transition_type": "slide_left", "transition_duration_ms": 800, "items": []},
        cookies=mktg,
    )
    assert rp.status_code == 200
    pl = rp.json()
    assert pl["transition_type"] == "slide_left"
    assert pl["transition_duration_ms"] == 800

    rp_upd = client.put(
        f"/api/playlists/{pl['id']}",
        json={"transition_type": "dip_to_black", "transition_duration_ms": 1200},
        cookies=mktg,
    )
    assert rp_upd.status_code == 200
    assert rp_upd.json()["transition_type"] == "dip_to_black"
    assert rp_upd.json()["transition_duration_ms"] == 1200

    # 'none' zeroes duration_ms
    rp_none = client.put(
        f"/api/playlists/{pl['id']}",
        json={"transition_type": "none", "transition_duration_ms": 900},
        cookies=mktg,
    )
    assert rp_none.status_code == 200
    assert rp_none.json()["transition_type"] == "none"
    assert rp_none.json()["transition_duration_ms"] == 0
    assert client.delete(f"/api/playlists/{pl['id']}?force=true", cookies=mis).status_code == 200

    # Normal show manifest includes transition dict on playlist region
    man_show = client.get("/api/player/192.0.2.59/manifest").json()
    pl_regs = [r for r in man_show.get("regions") or [] if r.get("kind") == "playlist"]
    if pl_regs:
        assert "transition" in pl_regs[0]
        assert "type" in pl_regs[0]["transition"]
        assert "duration_ms" in pl_regs[0]["transition"]

    # 2. Alert PATCH transitions + RBAC + trigger overrides + manifest enter/exit transition
    client.cookies.clear()
    assert client.patch("/api/alerts/4061", json={"enter_transition_type": "zoom"}).status_code == 401
    assert client.patch("/api/alerts/4061", json={"enter_transition_type": "zoom"}, cookies=mktg).status_code == 403
    assert client.patch("/api/alerts/4061", json={"enter_transition_type": "bogus"}, cookies=mis).status_code == 422

    ra = client.patch(
        "/api/alerts/4061",
        json={
            "enter_transition_type": "dip_to_black",
            "enter_transition_ms": 1000,
            "exit_transition_type": "slide_up",
            "exit_transition_ms": 800,
        },
        cookies=mis,
    )
    assert ra.status_code == 200
    assert ra.json()["enter_transition_type"] == "dip_to_black"
    assert ra.json()["exit_transition_type"] == "slide_up"

    rt = client.post(
        "/api/alerts/4061/trigger",
        json={"duration": 120, "enter_transition_type": "zoom", "enter_transition_ms": 600},
        cookies=mis,
    )
    assert rt.status_code == 200
    man_al = client.get("/api/player/192.0.2.59/manifest").json()
    assert man_al["mode"] == "alert"
    assert man_al["alert"]["enter_transition"] == {"type": "zoom", "duration_ms": 600}
    assert man_al["alert"]["exit_transition"] == {"type": "slide_up", "duration_ms": 800}
    assert client.post("/api/alerts/clear", cookies=mis).status_code == 200

    # 3. agent.py: KioskController.play_temporary_url(), tick() expiry, alert preemption,
    #    cdp_navigate_with_transition() commands, and /local/play-url + /local/resume
    import threading
    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_trans", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    cfg = mod.load_config(None)
    cfg["cache_dir"] = str(tmp_path / "cache")
    cfg["cdp_port"] = 9998
    state = mod.AgentState(cfg)
    stop_ev = threading.Event()
    kiosk = mod.KioskController(cfg, state, stop_ev)
    state.kiosk = kiosk

    class _FP:
        def poll(self):
            return None

    kiosk._proc = _FP()
    kiosk.active_url = kiosk.player_url

    cdp_calls = []
    exit_calls = []

    def fake_send(port, commands, timeout=4.0):
        cdp_calls.append((port, commands))
        res = []
        for idx, (m, _) in enumerate(commands, 1):
            if m == "Page.addScriptToEvaluateOnNewDocument":
                res.append({"id": idx, "result": {"identifier": "scr-42"}})
            else:
                res.append({"id": idx, "result": {}})
        return True, res

    monkeypatch.setattr(mod, "_cdp_send_commands", fake_send)
    monkeypatch.setattr(mod, "cdp_run_exit_transition", lambda port, tr, timeout=3.0: exit_calls.append(tr) or True)

    ok, detail = kiosk.play_temporary_url(
        "https://alerts.example.com/live",
        duration_sec=5,
        transition={"type": "fade", "duration_ms": 600},
    )
    assert ok is True and detail == "ok"
    assert kiosk.is_external_active() is True
    assert kiosk.active_url == "https://alerts.example.com/live"
    methods = [m for m, _ in cdp_calls[-1][1]]
    assert "Emulation.setDefaultBackgroundColorOverride" in methods
    assert methods.index("Emulation.setDefaultBackgroundColorOverride") < methods.index("Page.navigate")
    assert "Page.addScriptToEvaluateOnNewDocument" in methods
    assert "Page.navigate" in methods
    assert kiosk.last_enter_script_id == "scr-42"

    # Reconciling same normal manifest must NOT cancel active temp URL
    norm_man = {"mode": "show", "show": {"id": "sh1"}, "regions": [{"kind": "playlist", "playlist_id": "p1", "items": []}]}
    kiosk.reconcile(norm_man)
    assert kiosk.temp_url == "https://alerts.example.com/live"

    # tick() after deadline returns to player_url with enter_transition query param;
    # skips addScriptToEvaluateOnNewDocument for local 127.0.0.1 player URL
    kiosk.temp_deadline = mod.time.monotonic() - 1.0
    kiosk.tick()
    assert kiosk.is_external_active() is False
    assert kiosk.active_url == kiosk.player_url
    assert exit_calls and exit_calls[-1]["type"] == "fade"
    nav_params = [p for m, p in cdp_calls[-1][1] if m == "Page.navigate"][0]
    assert "enter_transition=fade" in nav_params["url"]
    rm_methods = [m for m, _ in cdp_calls[-1][1]]
    assert "Emulation.setDefaultBackgroundColorOverride" in rm_methods
    assert "Page.removeScriptToEvaluateOnNewDocument" in rm_methods
    assert "Page.addScriptToEvaluateOnNewDocument" not in rm_methods

    # Alert preempts an active temporary URL
    ok2, _ = kiosk.play_temporary_url("https://alerts.example.com/live", 30, {"type": "dip_to_black", "duration_ms": 600})
    assert ok2 is True
    kiosk.reconcile({
        "mode": "alert",
        "alert": {
            "id": 4061,
            "url": "https://alerts.example.com/bonus.html",
            "enter_transition": {"type": "zoom", "duration_ms": 600},
            "exit_transition": {"type": "fade", "duration_ms": 500},
        },
        "regions": [{"kind": "url", "url": "https://alerts.example.com/bonus.html"}],
    })
    assert kiosk.temp_url is None
    assert kiosk.active_url == "https://alerts.example.com/bonus.html"
    # Second temp URL rejected while alert is active
    ok3, rej = kiosk.play_temporary_url("https://example.com/", 10)
    assert ok3 is False and "preempted" in rej

    # Verify /local/play-url and /local/resume?consume=1 endpoints
    class _DummyHW:
        def stop(self):
            return {"status": "stopped"}
        def capabilities(self):
            return {}

    srv = mod.ThreadedHTTPServer(("127.0.0.1", 0), mod.make_handler(state, _DummyHW()))
    lport = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        import urllib.request
        # Clear alert state first
        kiosk.desired_external_url = None
        kiosk.active_url = kiosk.player_url
        # Missing X-OnDeck-Local-Token must be rejected with 403
        req_unauth = urllib.request.Request(
            f"http://127.0.0.1:{lport}/local/play-url",
            data=json.dumps({"url": "https://alerts.example.com/live", "duration": 12}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_unauth, timeout=3)
        assert exc_info.value.code == 403

        req = urllib.request.Request(
            f"http://127.0.0.1:{lport}/local/play-url",
            data=json.dumps({
                "url": "https://alerts.example.com/live",
                "duration": 12,
                "transition": {"type": "fade", "duration_ms": 600},
                "resume": {"sig": "abc", "order": [0, 1], "next_idx": 1},
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-OnDeck-Local-Token": state.local_token},
            method="POST",
        )
        res = json.loads(urllib.request.urlopen(req, timeout=3).read().decode("utf-8"))
        assert res["status"] == "ok"
        r1 = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{lport}/local/resume?consume=1", timeout=3).read().decode("utf-8"))
        assert r1 == {"sig": "abc", "order": [0, 1], "next_idx": 1}
        r2 = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{lport}/local/resume?consume=1", timeout=3).read().decode("utf-8"))
        assert r2 == {}
    finally:
        srv.shutdown()
        srv.server_close()


def test_playlist_multi_item_url_duration_guard(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    media = client.get("/api/media", cookies=mis).json()
    url_m = next(m for m in media if m["type"] == "url")
    img_m = next(m for m in media if m["type"] == "image")

    # 1. Single-item URL playlist preserves duration=-1
    r_single = client.post(
        "/api/playlists",
        json={"name": "Single URL Test", "items": [{"media_id": url_m["id"], "type": "url", "duration": -1}]},
        cookies=mis,
    )
    assert r_single.status_code == 200
    assert r_single.json()["items"][0]["duration"] == -1
    assert client.delete(f"/api/playlists/{r_single.json()['id']}?force=true", cookies=mis).status_code == 200

    # 2. Multi-item playlist preserves explicit 20s on URL and coerces -1 on URL/image to 15/10
    r_multi = client.post(
        "/api/playlists",
        json={
            "name": "Multi URL Test",
            "items": [
                {"media_id": url_m["id"], "type": "url", "duration": 20},
                {"media_id": url_m["id"], "type": "url", "duration": -1},
                {"media_id": img_m["id"], "type": "image", "duration": -1},
            ],
        },
        cookies=mis,
    )
    assert r_multi.status_code == 200
    items = r_multi.json()["items"]
    assert items[0]["duration"] == 20
    assert items[1]["duration"] == 15
    assert items[2]["duration"] == 10

    # Updating back to -1 in a multi-item playlist still coerces cleanly to 15/10
    r_upd = client.put(
        f"/api/playlists/{r_multi.json()['id']}",
        json={
            "items": [
                {"media_id": url_m["id"], "type": "url", "duration": -1},
                {"media_id": img_m["id"], "type": "image", "duration": 12},
            ],
        },
        cookies=mis,
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["items"][0]["duration"] == 15
    assert r_upd.json()["items"][1]["duration"] == 12
    assert client.delete(f"/api/playlists/{r_multi.json()['id']}?force=true", cookies=mis).status_code == 200


def test_show_background_color_and_rich_regions(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    mktg = seeded_env["mktg_cookies"]

    rich_region = {
        "kind": "html",
        "left": 100,
        "top": 200,
        "width": 1720,
        "height": 180,
        "zindex": 5,
        "transparent": True,
        "opacity": 0.9,
        "locked": True,
        "fonts": ["Georgia"],
        "css": "font-family: Georgia; font-size: 96px; font-weight: 700; color: #ff9900; text-align: center;",
        "html": "Friday <strong>Special</strong> Menu",
    }
    rc = client.post(
        "/api/shows",
        json={
            "name": "Rich Text Layout Test",
            "canvas_width": 2160,
            "canvas_height": 3840,
            "background_color": "#1a120b",
            "regions": [rich_region],
        },
        cookies=mktg,
    )
    assert rc.status_code == 200
    sh = rc.json()
    assert sh["background_color"] == "#1a120b"
    assert sh["regions"][0]["opacity"] == 0.9
    assert sh["regions"][0]["locked"] is True
    assert "color: #ff9900" in sh["regions"][0]["css"]

    ru = client.put(
        f"/api/shows/{sh['id']}",
        json={"background_color": "#261c12"},
        cookies=mis,
    )
    assert ru.status_code == 200
    assert ru.json()["background_color"] == "#261c12"

    # Manifest delivers show.background_color and HTML regions carry inline CSS
    man_buf = client.get("/api/player/192.0.2.98/manifest?at=2026-12-24T12:00:00-08:00", cookies=mis).json()
    assert man_buf["show"]["background_color"] == "#000000"
    html_regs = [r for r in man_buf["regions"] if r["kind"] == "html"]
    assert html_regs and any("font-size:" in (r.get("css") or "") for r in html_regs)

    assert client.delete(f"/api/shows/{sh['id']}", cookies=mis).status_code == 200


def test_enter_curtain_frame0_masking_and_static_cache_headers():
    import importlib.util
    import subprocess
    from fastapi.testclient import TestClient

    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_mask", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.AGENT_VERSION == "1.4.2"
    exit_js = mod._build_exit_js({"type": "slide_left", "duration_ms": 1000})
    fade_js = mod._build_enter_reveal_js({"type": "fade", "duration_ms": 1000}, 9999999999999)
    slide_js = mod._build_enter_reveal_js({"type": "slide_left", "duration_ms": 1000}, 9999999999999)

    assert exit_js and "document.documentElement" in exit_js and "100vw" in exit_js
    assert fade_js and "MutationObserver" in fade_js and "document.documentElement" in fade_js
    assert "allImgsLoaded" in fade_js and "hasLaunchBtn" in fade_js and "hasContent" in fade_js
    assert slide_js and "translateX(-100%)" in slide_js

    for snippet in (exit_js, fade_js, slide_js):
        proc = subprocess.run(["node", "--check", "-"], input=snippet.encode("utf-8"), capture_output=True)
        assert proc.returncode == 0, f"Invalid CDP JS: {proc.stderr.decode()}"

    from server.main import app
    client = TestClient(app)
    r_css = client.get("/static/style.css?v=18")
    assert r_css.status_code == 200
    assert r_css.headers.get("cache-control") == "no-cache"
    assert ".inspector-tabs" in r_css.text
    assert ".yd-rte-wrap" in r_css.text

    r_js = client.get("/static/views-layout-editor.js?v=18")
    assert r_js.status_code == 200
    assert r_js.headers.get("cache-control") == "no-cache"
    assert "applyNativeCss" in r_js.text and "togglePop" in r_js.text and "colorLuminance" in r_js.text

def test_wayland_cage_kiosk_and_grim_screenshot(tmp_path):
    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_wl", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.AGENT_VERSION == "1.4.2"
    cfg = mod.load_config(None)
    assert cfg["display_backend"] == "auto"
    assert "example.com" not in cfg["server_url"] and "localhost" in cfg["server_url"]

    profile = tmp_path / "chromium"
    script_path = Path(mod._write_kiosk_wayland_script(
        "/usr/bin/chromium", str(profile), "http://127.0.0.1:8787/player", "3",
        rotation="right", cdp_port=9222, cage_bin="/usr/bin/cage",
        script_path=str(tmp_path / "kiosk-wayland.sh"),
    ))
    txt_wl = script_path.read_text()
    assert "/usr/bin/cage -s -- /usr/bin/chromium" in txt_wl
    assert "--ozone-platform=wayland" in txt_wl
    assert "AcceleratedVideoDecodeLinuxZeroCopyGL" in txt_wl
    assert "wlr-randr" in txt_wl and "90" in txt_wl
    assert "--remote-debugging-port=9222" in txt_wl
    assert "--remote-allow-origins=*" not in txt_wl

    fleet_src = (ROOT_DIR / "server" / "fleet.py").read_text()
    assert "grim" in fleet_src and "/run/ondeck-wayland" in fleet_src


def test_open_source_clean_defaults(seeded_env, monkeypatch):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]

    rh = client.get("/api/health", cookies=mis)
    assert rh.status_code == 200
    assert "org_name" in rh.json()

    monkeypatch.setattr(config, "DEFAULT_WIFI_SSID", "")
    monkeypatch.setattr(config, "ADMIN_SSH_PUBKEY", "")
    rd = client.get("/api/provision/defaults", cookies=mis)
    assert rd.status_code == 200
    body = rd.json()
    assert body["default_ssid"] == ""
    assert body["admin_key_present"] is False


def test_code_review_security_and_crud_fixes(seeded_env, monkeypatch, tmp_path):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]

    # 1. Group POST/DELETE CRUD with auto-allocated numeric id
    rg = client.post("/api/groups", json={"name": "Lobby Test Zone", "description": "desc"}, cookies=mis)
    assert rg.status_code == 200
    g_data = rg.json()
    assert g_data["key"] == "lobby-test-zone"
    assert isinstance(g_data["id"], int) and g_data["id"] >= 2001
    assert client.delete(f"/api/groups/{g_data['key']}", cookies=mis).status_code == 200

    # 2. Alert POST/DELETE CRUD sets target_type and validates URL
    assert client.post("/api/alerts", json={"name": "Bad Alert", "default_url": "javascript:alert(1)"}, cookies=mis).status_code == 400
    ra = client.post("/api/alerts", json={"name": "Weather Test", "default_url": "https://alerts.example.com/wx", "target_group_id": 1848}, cookies=mis)
    assert ra.status_code == 200
    a_data = ra.json()
    assert a_data["target_type"] == "group"
    assert client.delete(f"/api/alerts/{a_data['id']}", cookies=mis).status_code == 200

    # 3. Heartbeat reported_ip never overwrites admin-configured screens.ip
    hb = client.post("/api/player/192.0.2.59/heartbeat", json={"ip": "203.0.113.99", "player_mode": "ondeck"})
    assert hb.status_code == 200
    sc = next(s for s in client.get("/api/screens", cookies=mis).json() if s["yodeck_screen_id"] == 651830)
    assert sc["ip"] == "192.0.2.59"
    assert sc["reported_ip"] == "203.0.113.99"

    # 4. Fail-closed /api/v2/* auth (Bearer accepted; 503 when required with empty token)
    rb = client.get("/api/v2/emergency-alerts/broadcasts/", headers={"Authorization": "Bearer test-secret-token"})
    assert rb.status_code == 200
    monkeypatch.setattr(config, "API_TOKEN", "")
    monkeypatch.setattr(config, "REQUIRE_API_TOKEN", True)
    r503 = client.get("/api/v2/emergency-alerts/broadcasts/", headers={"Authorization": "Bearer anything"})
    assert r503.status_code == 503
    monkeypatch.setattr(config, "API_TOKEN", "test-secret-token")

    # 5. HTML/CSS/URL sanitization in shows and media
    rsh = client.post(
        "/api/shows",
        json={
            "name": "Sanitize Test",
            "regions": [
                {
                    "kind": "html",
                    "html": '<b>Hi</b><script>alert(1)</script><svg onload="alert(2)"></svg><a href="javascript:alert(3)">x</a>',
                    "css": "color: #ffffff; background: url(javascript:alert(4));",
                }
            ],
        },
        cookies=mis,
    )
    assert rsh.status_code == 200
    sh = rsh.json()
    h_out = sh["regions"][0]["html"].lower()
    assert "<b>hi</b>" in h_out
    assert "<script" not in h_out and "<svg" not in h_out and "javascript:" not in h_out
    assert "url(" not in (sh["regions"][0]["css"] or "").lower()
    assert client.delete(f"/api/shows/{sh['id']}", cookies=mis).status_code == 200
    assert client.post("/api/media/url", json={"name": "Bad", "url": "javascript:alert(1)"}, cookies=mis).status_code == 400

    # 6. RFC 9110 suffix Range and invalid Range -> 416
    from server.main import _parse_range_header
    assert _parse_range_header("bytes=-10", 100) == (90, 99)
    assert _parse_range_header("bytes=0-9", 100) == (0, 9)
    assert _parse_range_header("bytes=abc-def", 100) is None
    assert _parse_range_header("bytes=200-300", 100) is None

    # 7. Logout jti revocation rejects reused cookie
    tok_pair = _make_cookie("mis", username="rev.test")
    assert client.get("/api/auth/me", cookies=tok_pair).status_code == 200
    assert client.post("/api/auth/logout", cookies=tok_pair).status_code == 200
    assert client.get("/api/auth/me", cookies=tok_pair).status_code == 401

    # 8. Overnight weekly schedule rule matching across midnight
    rule = {"rule_type": "weekly", "enabled": True, "days_of_week": [4], "start_time": "22:00", "end_time": "02:00"}
    assert scheduler._rule_matches_now(rule, scheduler.parse_dt("2026-12-25T23:30:00-08:00")) is True  # Fri 23:30
    assert scheduler._rule_matches_now(rule, scheduler.parse_dt("2026-12-26T01:30:00-08:00")) is True  # Sat 01:30
    assert scheduler._rule_matches_now(rule, scheduler.parse_dt("2026-12-26T03:00:00-08:00")) is False

    # 9. SelfUpdater HTTPS enforcement, AST check, crash rollback, and 1.2.0 exec_module compat
    agent_path = ROOT_DIR / "player" / "agent.py"
    import importlib.machinery
    loader = importlib.machinery.SourceFileLoader("ondeck_v12_chk", str(agent_path))
    spec = importlib.util.spec_from_loader("ondeck_v12_chk", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    assert callable(mod.main)

    ag_file = tmp_path / "agent.py"
    bak_file = tmp_path / "agent.py.bak"
    ag_file.write_text("AGENT_VERSION='broken'\ndef main(): pass\n")
    bak_file.write_text("AGENT_VERSION='good'\ndef main(): pass\n")
    upd_http = mod.SelfUpdater({"server_url": "http://198.51.100.5:8080", "cache_dir": str(tmp_path), "auto_update": True}, agent_path=str(ag_file), jitter=False)
    assert upd_http._updates_transport_allowed() is False
    assert upd_http.check_and_apply({"agent_sha256": "deadbeef"}) is False
    # Without pending_sha (normal restarts), 3 restarts must NOT roll back
    assert upd_http.record_boot_and_check_rollback() is False
    assert upd_http.record_boot_and_check_rollback() is False
    assert upd_http.record_boot_and_check_rollback() is False
    assert "broken" in ag_file.read_text()
    # With pending_sha matching local_agent_sha (fresh update), 3 fast crashes roll back to .bak
    (tmp_path / "boot_health.json").write_text(
        json.dumps({"pending_sha": upd_http.local_agent_sha, "crash_count": 0, "ts": 0})
    )
    assert upd_http.record_boot_and_check_rollback() is False
    assert upd_http.record_boot_and_check_rollback() is False
    assert upd_http.record_boot_and_check_rollback() is True
    assert "good" in ag_file.read_text()

    # 10. ?at= manifest preview requires auth when AUTH_ENABLED=True
    assert client.get("/api/player/192.0.2.98/manifest?at=2026-12-24T12:00:00-08:00").status_code == 401


def test_frontend_js_boots_and_renders_all_views():
    script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const files = [
  "server/static/core.js",
  "server/static/views-dashboard.js",
  "server/static/views-screens.js",
  "server/static/views-content.js",
  "server/static/views-layout-editor.js",
  "server/static/views-schedules-alerts.js",
];

const html = fs.readFileSync("server/static/index.html", "utf8");
const ids = new Set([...html.matchAll(/id="([^"]+)"/g)].map(m => m[1]));

function makeEl(id = "") {
  return {
    id,
    innerHTML: "",
    textContent: "",
    value: "",
    checked: false,
    disabled: false,
    style: {},
    dataset: {},
    className: "",
    children: [],
    classList: {
      _set: new Set(),
      add(...c) { c.forEach(x => this._set.add(x)); },
      remove(...c) { c.forEach(x => this._set.delete(x)); },
      toggle(c, force) {
        if (force === undefined) this._set.has(c) ? this._set.delete(c) : this._set.add(c);
        else if (force) this._set.add(c);
        else this._set.delete(c);
      },
      contains(c) { return this._set.has(c); },
    },
    addEventListener() {},
    removeEventListener() {},
    setAttribute() {},
    getAttribute() { return null; },
    removeAttribute() {},
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren() { this.children = []; },
    querySelector(sel) { return makeEl(sel); },
    querySelectorAll() { return []; },
    closest() { return null; },
    focus() {},
    click() {},
    getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; },
    play() { return Promise.resolve(); },
    pause() {},
    load() {},
  };
}

const elMap = new Map();
for (const id of ids) elMap.set(id, makeEl(id));

const mockApi = {
  "/api/auth/me": {
    auth_enabled: true,
    user: { username: "admin", display_name: "Admin", role: "mis" },
  },
  "/api/health": { status: "ok", timezone: "America/Los_Angeles", active_alert: false, dirty: false },
  "/api/screens": [{ id: 1, name: "Screen 1", ip_address: "192.0.2.10", mac: "02:00:00:00:00:01", online: true, status: "online", mode: "ondeck", group_ids: [1], groups: ["lobby"], resolution: "1920x1080", orientation: 0, version: "1.3.0" }],
  "/api/groups": [{ id: 1, key: "lobby", name: "Lobby", screen_ids: [1] }],
  "/api/playlists": [{ id: 1, name: "Main Playlist", items: [{ media_id: 1, duration: 10 }], shuffle: false }],
  "/api/shows": [{ id: 1, name: "Main Layout", width: 1920, height: 1080, regions: [{ id: 1, type: "playlist", playlist_id: 1, x: 0, y: 0, width: 1920, height: 1080, z_index: 1 }] }],
  "/api/media": [{ id: 1, name: "Welcome.png", media_type: "image", filename: "welcome.png", size_bytes: 12345, url: "/media/welcome.png", duration: 10 }],
  "/api/schedules": [{ id: 1, name: "Default Schedule", entries: [] }],
  "/api/alerts": [{ id: 1, name: "Test Alert", active: false, target_type: "all", target_screen_ids: [], headline: "Notice", default_url: "https://example.test/alert" }],
  "/api/activities?limit=200": [],
  "/api/provision/defaults": { server_url: "https://example.test", timezone: "America/Los_Angeles" },
};

const ctx = {
  console,
  setTimeout: () => 0,
  clearTimeout: () => {},
  setInterval: () => 0,
  clearInterval: () => {},
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {},
  addEventListener: () => {},
  removeEventListener: () => {},
  URL,
  URLSearchParams,
  Date,
  Math,
  JSON,
  Array,
  Object,
  String,
  Number,
  Boolean,
  RegExp,
  Error,
  Promise,
  Map,
  Set,
  parseInt,
  parseFloat,
  isNaN,
  isFinite,
  encodeURIComponent,
  decodeURIComponent,
  location: { href: "https://example.test/", origin: "https://example.test", pathname: "/", search: "", hash: "", replace() {}, reload() {} },
  history: { replaceState() {}, pushState() {} },
  navigator: { clipboard: { writeText: async () => {} } },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  fetch: async (url) => {
    const data = Object.prototype.hasOwnProperty.call(mockApi, url) ? mockApi[url] : {};
    const bodyText = JSON.stringify(data);
    return {
      ok: true,
      status: 200,
      json: async () => data,
      text: async () => bodyText,
      headers: { get: () => "application/json" },
    };
  },
  alert: () => {},
  confirm: () => true,
  prompt: () => "",
  CustomEvent: class CustomEvent {},
  Event: class Event {},
  FormData: class FormData { append() {} },
  Blob: class Blob {},
  DOMParser: class DOMParser { parseFromString() { return { body: makeEl("body") }; } },
  document: {
    getElementById: (id) => elMap.get(id) || null,
    querySelector: (sel) => (sel.startsWith("#") ? elMap.get(sel.slice(1)) || null : makeEl(sel)),
    querySelectorAll: () => [],
    createElement: (tag) => makeEl(tag),
    createTextNode: (t) => ({ textContent: t }),
    addEventListener: () => {},
    removeEventListener: () => {},
    body: makeEl("body"),
    documentElement: makeEl("html"),
    title: "OnDeck",
    activeElement: null,
  },
};
ctx.window = ctx;
ctx.self = ctx;
ctx.globalThis = ctx;

vm.createContext(ctx);
for (const f of files) {
  vm.runInContext(fs.readFileSync(f, "utf8"), ctx, { filename: f });
}

const O = ctx.window.OnDeck;
assert(O && typeof O === "object", "window.OnDeck must be defined");
assert.strictEqual(typeof O.stopAllAlerts, "function", "stopAllAlerts must be exported as a function");
for (const [key, val] of Object.entries(O)) {
  assert.notStrictEqual(val, undefined, `window.OnDeck.${key} must not be undefined`);
}

(async () => {
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));
  assert(O.state.user && O.state.user.role === "mis", "initAuth should load MIS user");
  for (const v of ["dashboard", "media", "playlists", "layouts", "schedules", "screens", "alerts", "activity"]) {
    O.navigate(v);
    const sec = elMap.get(`view-${v}`);
    assert(sec && sec.innerHTML.trim().length > 0, `view-${v} rendered empty innerHTML`);
  }

  const phtml = fs.readFileSync("server/static/player.html", "utf8");
  const pids = new Set([...phtml.matchAll(/id="([^"]+)"/g)].map(m => m[1]));
  const pelMap = new Map();
  for (const id of pids) pelMap.set(id, makeEl(id));
  const pctx = {
    console, setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
    requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
    addEventListener: () => {}, removeEventListener: () => {},
    URL, URLSearchParams, Date, Math, JSON, Array, Object, String, Number, Boolean, RegExp, Error, Promise, Map, Set,
    parseInt, parseFloat, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
    location: { href: "https://example.test/player/1", origin: "https://example.test", pathname: "/player/1", search: "", reload() {} },
    navigator: { onLine: true },
    fetch: async () => ({ ok: true, status: 200, json: async () => ({}), text: async () => "{}" }),
    document: {
      getElementById: (id) => pelMap.get(id) || null,
      querySelector: () => makeEl(), querySelectorAll: () => [],
      createElement: (t) => makeEl(t), addEventListener() {}, removeEventListener() {},
      body: makeEl("body"), documentElement: makeEl("html"),
    },
  };
  pctx.window = pctx; pctx.self = pctx; pctx.globalThis = pctx;
  vm.createContext(pctx);
  vm.runInContext(fs.readFileSync("server/static/player.js", "utf8"), pctx, { filename: "server/static/player.js" });

  const lhtml = fs.readFileSync("server/static/login.html", "utf8");
  const scriptMatch = lhtml.match(/<script>([\s\S]*?)<\/script>/);
  assert(scriptMatch, "login.html must contain inline script");
  const lids = new Set([...lhtml.matchAll(/id="([^"]+)"/g)].map(m => m[1]));
  const lelMap = new Map();
  for (const id of lids) lelMap.set(id, makeEl(id));
  const lctx = {
    console, setTimeout: () => 0, URLSearchParams,
    fetch: async () => ({ ok: true, status: 200, json: async () => ({}), text: async () => "{}" }),
    location: { href: "https://example.test/login", search: "", replace() {} },
    document: { getElementById: (id) => lelMap.get(id) || null, addEventListener() {} },
  };
  lctx.window = lctx;
  vm.createContext(lctx);
  vm.runInContext(scriptMatch[1], lctx, { filename: "server/static/login.html" });
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
    proc = subprocess.run(["node", "-e", script], cwd=str(ROOT_DIR), capture_output=True, text=True)
    assert proc.returncode == 0, f"Frontend VM boot check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_agent_fast_manifest_sync_and_dispmanx_screenshot(tmp_path):
    import ast
    import hashlib
    import importlib.util
    from server import fleet

    # SCREENSHOT_PY (embedded in fleet.REMOTE_EXEC) must be Python 3.7 AST compatible
    # and support DispmanX + rotation + graceful JSON error
    remote_ast = ast.parse(fleet.REMOTE_EXEC, feature_version=(3, 7))
    screenshot_py = None
    for node in remote_ast.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SCREENSHOT_PY" for t in node.targets):
            screenshot_py = ast.literal_eval(node.value)
            break
    assert screenshot_py is not None, "SCREENSHOT_PY must be defined in fleet.REMOTE_EXEC"
    ast.parse(screenshot_py, feature_version=(3, 7))
    assert "vc_dispmanx_snapshot" in screenshot_py
    assert "vc_dispmanx_resource_delete" in screenshot_py
    assert "vc_dispmanx_display_close" in screenshot_py
    assert "transpose=1" in screenshot_py
    assert "transpose=2" in screenshot_py
    assert "scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease" in screenshot_py
    assert '"error":' in screenshot_py

    # Load agent.py and test sync_manifest_fast() non-blocking & asset URL rewrite semantics
    agent_path = ROOT_DIR / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_fastsync", str(agent_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    cache_dir = tmp_path / "cache"
    cached_rel = "images/cached.png"
    cached_file = cache_dir / cached_rel
    cached_file.parent.mkdir(parents=True, exist_ok=True)
    cached_bytes = b"cached-png-bytes"
    cached_file.write_bytes(cached_bytes)
    cached_sha = hashlib.sha256(cached_bytes).hexdigest()

    missing_rel = "videos/missing.mp4"
    cfg = {
        "server_url": "https://ondeck.example.test",
        "screen_id": "42",
        "cache_dir": str(cache_dir),
    }
    state = mod.AgentState(cfg)
    sample_raw = {
        "mode": "show",
        "show": {"name": "Main Show"},
        "assets": [
            {"local_path": cached_rel, "url": "/media/cached", "sha256": cached_sha},
            {"local_path": missing_rel, "url": "/media/missing", "sha256": "a" * 64},
        ],
        "regions": [
            {
                "kind": "playlist",
                "items": [
                    {"type": "image", "local_path": cached_rel, "url": "/media/cached"},
                    {"type": "video", "local_path": missing_rel, "url": "/media/missing"},
                ],
            }
        ],
    }
    state._fetch_raw_manifest = lambda: sample_raw

    # Hold _sync_lock to prove sync_manifest_fast() does NOT block on downloads
    assert state._sync_lock.acquire(blocking=False)
    try:
        needs_bg = state.sync_manifest_fast()
    finally:
        state._sync_lock.release()

    assert needs_bg is True
    items = state.manifest["regions"][0]["items"]
    assert items[0]["url"] == "/cache/images/cached.png"
    assert items[0]["local_path"] == cached_rel
    assert items[1]["url"] == "https://ondeck.example.test/media/missing"
    assert "local_path" not in items[1]

    # Once missing asset is cached with matching SHA, sync_manifest_fast() returns False
    missing_file = cache_dir / missing_rel
    missing_file.parent.mkdir(parents=True, exist_ok=True)
    missing_bytes = b"video-bytes"
    missing_file.write_bytes(missing_bytes)
    sample_raw["assets"][1]["sha256"] = hashlib.sha256(missing_bytes).hexdigest()
    assert state.sync_manifest_fast() is False
    items2 = state.manifest["regions"][0]["items"]
    assert items2[1]["url"] == "/cache/videos/missing.mp4"
    assert items2[1]["local_path"] == missing_rel


def test_player_canvas_does_not_flex_shrink_on_4k_layouts():
    player_html = (ROOT_DIR / "server" / "static" / "player.html").read_text(encoding="utf-8")
    player_js = (ROOT_DIR / "server" / "static" / "player.js").read_text(encoding="utf-8")

    canvas_block = player_html.split("#canvas {", 1)[1].split("}", 1)[0]
    assert "flex: none;" in canvas_block or "flex-shrink: 0" in canvas_block
    assert "/static/player.js?v=13" in player_html

    scale_block = player_js.split("function applyCanvasScaling(show) {", 1)[1].split("function playPlaylistRegion", 1)[0]
    assert 'canvas.style.flex = "none";' in scale_block
    assert "canvas.style.minWidth = `${cw}px`;" in scale_block
    assert "canvas.style.minHeight = `${ch}px`;" in scale_block


def test_vertical_screen_rotation_backfill_and_device_info_sync(tmp_path):
    from fastapi.testclient import TestClient
    from server import db, fleet
    from server.main import app

    # 1. Idempotent backfill fixes portrait/vertical rows with rotation='normal'
    #    while preserving explicit rotation='right' and untouched landscape screens
    test_db = tmp_path / "rot_backfill.db"
    db.init_db(test_db)
    conn = db.get_conn(test_db)
    try:
        conn.execute(
            "INSERT INTO screens (id, name, ip, resolution, orientation, rotation, player_mode, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("v1", "Vert Overwritten", "192.0.2.10", "1080x1920", "landscape", "normal", "ondeck", "online"),
        )
        conn.execute(
            "INSERT INTO screens (id, name, ip, resolution, orientation, rotation, player_mode, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("v2", "Vert 4K", "192.0.2.11", "2160x3840", "portrait", "normal", "yodeck", "online"),
        )
        conn.execute(
            "INSERT INTO screens (id, name, ip, resolution, orientation, rotation, player_mode, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("v3", "Vert Right", "192.0.2.12", "1080x1920", "portrait", "right", "yodeck", "online"),
        )
        conn.execute(
            "INSERT INTO screens (id, name, ip, resolution, orientation, rotation, player_mode, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("h1", "Horiz Normal", "192.0.2.13", "1920x1080", "landscape", "normal", "ondeck", "online"),
        )
        conn.commit()
    finally:
        conn.close()

    db.init_db(test_db)
    conn = db.get_conn(test_db)
    try:
        rows = {
            r["id"]: (r["orientation"], r["rotation"])
            for r in conn.execute("SELECT id, orientation, rotation FROM screens").fetchall()
        }
    finally:
        conn.close()

    assert rows["v1"] == ("portrait", "left")
    assert rows["v2"] == ("portrait", "left")
    assert rows["v3"] == ("portrait", "right")
    assert rows["h1"] == ("landscape", "normal")

    # 2. device-info syncs live rotation='left' into DB, and ignores empty/undetected rotation
    client = TestClient(app)
    mis = _make_cookie("mis", username="rot.admin")
    sid = "rot_sync_test"
    rc = client.post(
        "/api/screens",
        json={"id": sid, "name": "Rot Sync", "ip": "192.0.2.25", "resolution": "1920x1080", "orientation": "landscape"},
        cookies=mis,
    )
    assert rc.status_code == 200

    orig_get_info = fleet.get_device_info
    try:
        fleet.get_device_info = lambda ip: {
            "ip": ip, "ok": True, "mode": "ondeck", "installed": True,
            "services": {}, "mgmt": {},
            "info": {"display_rotation": "left"},
        }
        r1 = client.get(f"/api/screens/{sid}/device-info", cookies=mis)
        assert r1.status_code == 200

        conn = db.get_conn()
        try:
            row = conn.execute("SELECT orientation, rotation FROM screens WHERE id = ?", (sid,)).fetchone()
            assert (row["orientation"], row["rotation"]) == ("portrait", "left")
        finally:
            conn.close()

        # Undetected/empty rotation must NOT overwrite portrait back to normal/landscape
        fleet.get_device_info = lambda ip: {
            "ip": ip, "ok": True, "mode": "ondeck", "installed": True,
            "services": {}, "mgmt": {},
            "info": {"display_rotation": ""},
        }
        r2 = client.get(f"/api/screens/{sid}/device-info", cookies=mis)
        assert r2.status_code == 200

        conn = db.get_conn()
        try:
            row = conn.execute("SELECT orientation, rotation FROM screens WHERE id = ?", (sid,)).fetchone()
            assert (row["orientation"], row["rotation"]) == ("portrait", "left")
        finally:
            conn.close()
    finally:
        fleet.get_device_info = orig_get_info
        client.delete(f"/api/screens/{sid}", cookies=mis)


def test_preview_frames_match_screen_orientation():
    style_css = (ROOT_DIR / "server" / "static" / "style.css").read_text(encoding="utf-8")
    views_screens = (ROOT_DIR / "server" / "static" / "views-screens.js").read_text(encoding="utf-8")
    core_js = (ROOT_DIR / "server" / "static" / "core.js").read_text(encoding="utf-8")

    detail_port = style_css.split(".detail-preview-box.portrait {", 1)[1].split("}", 1)[0]
    modal_port = style_css.split(".preview-iframe-wrap.portrait {", 1)[1].split("}", 1)[0]
    assert "aspect-ratio: 9 / 16;" in detail_port
    assert "aspect-ratio: 9 / 16;" in modal_port
    assert 'detail-preview-box ${isPortrait ? "portrait" : ""}' in views_screens
    assert 'syncPreviewOrientation()' in views_screens
    assert 'preview-iframe-wrap ${isPortrait ? "portrait" : ""}' in core_js


def test_schedule_and_default_content_all_media_types(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]

    # Create a dedicated test screen
    sid = "sched_all_types_scr"
    assert client.post(
        "/api/screens",
        json={"id": sid, "name": "All Types Test", "ip": "192.0.2.77"},
        cookies=mis,
    ).status_code == 200

    # Grab seeded media items that are active at the tested timestamps, plus fresh URL & playlist
    from server import scheduler
    media_list = client.get("/api/media", cookies=mis).json()
    img_item = next(m for m in media_list if m["type"] == "image" and scheduler.is_media_active(m, scheduler.parse_dt("2026-12-21T09:30:00-08:00")))
    vid_item = next(m for m in media_list if m["type"] == "video" and scheduler.is_media_active(m, scheduler.parse_dt("2026-12-21T10:30:00-08:00")))
    url_res = client.post(
        "/api/media/url",
        json={"name": "Promo Dashboard", "url": "https://example.com/promo-dash"},
        cookies=mis,
    )
    assert url_res.status_code == 200
    url_item = url_res.json()
    pl_item = client.get("/api/playlists", cookies=mis).json()[0]

    # Nonexistent target must return 404
    bad = client.post(
        "/api/schedules",
        json={
            "screen_id": sid, "name": "Bad Target", "rule_type": "weekly",
            "show_id": "does_not_exist_123", "days_of_week": [0, 1, 2, 3, 4, 5, 6],
            "start_time": "00:00", "end_time": "23:59", "priority": 50,
        },
        cookies=mis,
    )
    assert bad.status_code == 404

    created_rules = []
    try:
        # 1. Schedule Playlist
        rp = client.post(
            "/api/schedules",
            json={
                "screen_id": sid, "name": "PL Rule", "rule_type": "once",
                "show_id": pl_item["id"],
                "start_at": "2026-12-21T08:00:00-08:00", "end_at": "2026-12-21T09:00:00-08:00",
                "priority": 30,
            },
            cookies=mis,
        )
        assert rp.status_code == 200
        created_rules.append(rp.json()["id"])
        mp = client.get(f"/api/player/{sid}/manifest?at=2026-12-21T08:30:00-08:00", cookies=mis).json()
        assert mp["mode"] == "show"
        assert mp["show"]["content_type"] == "playlist"
        assert mp["show"]["canvas_width"] == 0 and mp["show"]["canvas_height"] == 0
        assert len(mp["regions"]) == 1 and mp["regions"][0]["kind"] == "playlist"
        assert mp["regions"][0]["playlist_id"] == pl_item["id"]

        # 2. Schedule single Image
        ri = client.post(
            "/api/schedules",
            json={
                "screen_id": sid, "name": "Img Rule", "rule_type": "once",
                "show_id": img_item["id"],
                "start_at": "2026-12-21T09:00:00-08:00", "end_at": "2026-12-21T10:00:00-08:00",
                "priority": 30,
            },
            cookies=mis,
        )
        assert ri.status_code == 200
        created_rules.append(ri.json()["id"])
        mi = client.get(f"/api/player/{sid}/manifest?at=2026-12-21T09:30:00-08:00", cookies=mis).json()
        assert mi["mode"] == "show" and mi["show"]["content_type"] == "image"
        assert len(mi["regions"]) == 1 and mi["regions"][0]["kind"] == "playlist"
        assert mi["regions"][0]["items"][0]["media_id"] == img_item["id"]
        assert any(a["media_id"] == img_item["id"] for a in mi["assets"])

        # 3. Schedule single Video
        rv = client.post(
            "/api/schedules",
            json={
                "screen_id": sid, "name": "Vid Rule", "rule_type": "once",
                "show_id": vid_item["id"],
                "start_at": "2026-12-21T10:00:00-08:00", "end_at": "2026-12-21T11:00:00-08:00",
                "priority": 30,
            },
            cookies=mis,
        )
        assert rv.status_code == 200
        created_rules.append(rv.json()["id"])
        mv = client.get(f"/api/player/{sid}/manifest?at=2026-12-21T10:30:00-08:00", cookies=mis).json()
        assert mv["mode"] == "show" and mv["show"]["content_type"] == "video"
        assert mv["regions"][0]["items"][0]["media_id"] == vid_item["id"]
        assert mv["regions"][0]["items"][0]["duration"] == -1
        assert any(a["media_id"] == vid_item["id"] for a in mv["assets"])

        # 4. Schedule Web Page (URL)
        ru = client.post(
            "/api/schedules",
            json={
                "screen_id": sid, "name": "URL Rule", "rule_type": "once",
                "show_id": url_item["id"],
                "start_at": "2026-12-21T11:00:00-08:00", "end_at": "2026-12-21T12:00:00-08:00",
                "priority": 30,
            },
            cookies=mis,
        )
        assert ru.status_code == 200
        created_rules.append(ru.json()["id"])
        mu = client.get(f"/api/player/{sid}/manifest?at=2026-12-21T11:30:00-08:00", cookies=mis).json()
        assert mu["mode"] == "show" and mu["show"]["content_type"] == "url"
        assert len(mu["regions"]) == 1 and mu["regions"][0]["kind"] == "url"
        assert mu["regions"][0]["url"] == "https://example.com/promo-dash"

        # 5. GET /api/schedules resolves names & content_type for all rules
        scheds = client.get(f"/api/schedules?screen_id={sid}", cookies=mis).json()
        by_name = {r["name"]: r for r in scheds}
        assert by_name["PL Rule"]["content_type"] == "playlist" and by_name["PL Rule"]["show_name"] == pl_item["name"]
        assert by_name["Img Rule"]["content_type"] == "image" and by_name["Img Rule"]["show_name"] == img_item["name"]
        assert by_name["Vid Rule"]["content_type"] == "video" and by_name["Vid Rule"]["show_name"] == vid_item["name"]
        assert by_name["URL Rule"]["content_type"] == "url" and by_name["URL Rule"]["show_name"] == "Promo Dashboard"

        # 6. Default (filler) content set directly to a Web Page resolves when no rule matches
        assert client.patch(f"/api/screens/{sid}", json={"default_show_id": url_item["id"]}, cookies=mis).status_code == 200
        screens = client.get("/api/screens", cookies=mis).json()
        sc = next(s for s in screens if s["id"] == sid)
        assert sc["default_show_name"] == "Promo Dashboard"
        assert sc["default_content_type"] == "url"
        mdef = client.get(f"/api/player/{sid}/manifest?at=2026-12-21T20:00:00-08:00", cookies=mis).json()
        assert mdef["mode"] == "show" and mdef["show"]["content_type"] == "url"

        # 7. Deleting scheduled media returns 409 without force, cleans up with force=true
        d_blk = client.delete(f"/api/media/{url_item['id']}", cookies=mis)
        assert d_blk.status_code == 409
        d_ok = client.delete(f"/api/media/{url_item['id']}?force=true", cookies=mis)
        assert d_ok.status_code == 200
        scheds_after = client.get(f"/api/schedules?screen_id={sid}", cookies=mis).json()
        assert all(r["show_id"] != url_item["id"] for r in scheds_after)
    finally:
        for rid in created_rules:
            client.delete(f"/api/schedules/{rid}", cookies=mis)
        client.delete(f"/api/media/{url_item['id']}?force=true", cookies=mis)
        client.delete(f"/api/screens/{sid}", cookies=mis)


def test_fleet_display_power_supports_wayland_dpms_and_cec():
    from server import fleet

    remote = fleet.REMOTE_EXEC
    assert 'wlr-randr --output "$OUT" --off' in remote
    assert 'wlr-randr --output "$OUT" --on' in remote
    assert "xset +dpms" in remote
    assert 'cec-ctl -d "$d" --playback' in remote
    assert "/run/ondeck-wayland" in remote
    assert "enabled: yes" in remote
    assert "/sys/class/drm" in remote


def test_layout_templates_catalog_and_clone(seeded_env):
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    # Requires authentication
    assert client.get("/api/layout-templates").status_code == 401

    res = client.get("/api/layout-templates", cookies=mis)
    assert res.status_code == 200
    payload = res.json()
    categories = payload.get("categories") or []
    templates = payload.get("templates") or []
    assert len(categories) >= 5
    assert len(templates) >= 15

    ids = set()
    for tpl in templates:
        assert tpl["id"] not in ids
        ids.add(tpl["id"])
        assert tpl["name"]
        assert tpl["category"] in categories
        assert tpl["orientation"] in ("landscape", "portrait")
        assert int(tpl["canvas_width"]) > 0 and int(tpl["canvas_height"]) > 0
        assert tpl["background_color"]
        assert len(tpl["regions"]) > 0

    # Clone first template into /api/shows and clean up
    sample = templates[0]
    cr = client.post(
        "/api/shows",
        json={
            "name": f"Test Clone — {sample['name']}",
            "canvas_width": sample["canvas_width"],
            "canvas_height": sample["canvas_height"],
            "background_color": sample["background_color"],
            "regions": sample["regions"],
        },
        cookies=mis,
    )
    assert cr.status_code == 200, cr.text
    created = cr.json()
    try:
        assert len(created["regions"]) == len(sample["regions"])
    finally:
        client.delete(f"/api/shows/{created['id']}", cookies=mis)


def test_agent_resumable_download_and_wifi_resilience(tmp_path):
    import hashlib
    import http.server
    import importlib.util
    import threading
    from pathlib import Path

    # Load player/agent.py directly
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("ondeck_agent_test", root / "player" / "agent.py")
    agent_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent_mod)

    payload = (b"OnDeckResumableChunk-" * 4000) + b"END"
    expected_sha = hashlib.sha256(payload).hexdigest()
    split = len(payload) // 2
    seen_ranges = []

    class FlakyRangeHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            rng = self.headers.get("Range")
            seen_ranges.append(rng)
            if not rng:
                # Truncate first response mid-stream without closing cleanly
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(payload[:split])
                self.wfile.flush()
                return
            assert rng == f"bytes={split}-", f"Unexpected Range header: {rng}"
            rem = payload[split:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {split}-{len(payload) - 1}/{len(payload)}")
            self.send_header("Content-Length", str(len(rem)))
            self.end_headers()
            self.wfile.write(rem)

        def log_message(self, fmt, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FlakyRangeHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        cache_dir = tmp_path / "cache"
        cfg = {
            "server_url": f"http://127.0.0.1:{port}",
            "screen_id": "test_atm",
            "cache_dir": str(cache_dir),
            "device_token": "",
        }
        st = agent_mod.AgentState(cfg)
        dest = cache_dir / "videos" / "test.mp4"
        actual_sha = st._download_asset_resumable(
            f"http://127.0.0.1:{port}/media/test",
            str(dest),
            expected_sha=expected_sha,
            expected_bytes=len(payload),
            max_attempts=3,
        )
        assert actual_sha == expected_sha
        assert dest.read_bytes() == payload
        assert seen_ranges[0] is None
        assert seen_ranges[1] == f"bytes={split}-"
    finally:
        srv.shutdown()
        srv.server_close()

    # Check player.js keepalive & disconnected fallback polling + watchdog wiring
    pjs = (root / "server" / "static" / "player.js").read_text("utf-8")
    assert 'type: "ping"' in pjs
    assert "wsLastSeenAt" in pjs
    assert "/local/sync" in pjs
    assert (root / "player" / "ondeck-wifi-watchdog").is_file()
    assert "ondeck-wifi-watchdog.timer" in (root / "player" / "install.sh").read_text("utf-8")
    assert "ondeck-wifi-watchdog.timer" in (root / "server" / "provisioner.py").read_text("utf-8")
    assert "ondeck-wifi-watchdog.timer" in (root / "server" / "fleet.py").read_text("utf-8")


def test_named_schedules_crud_and_resolution(seeded_env):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    tz = ZoneInfo("America/Los_Angeles")

    shows = client.get("/api/shows", cookies=mis).json()
    assert len(shows) >= 2
    filler_show_id = shows[0]["id"]
    rule_show_id = shows[1]["id"]

    screens = client.get("/api/screens", cookies=mis).json()
    assert len(screens) >= 1
    screen_id = screens[0]["id"]
    orig_default = screens[0].get("default_show_id")

    # 1. Create named schedule
    cr = client.post(
        "/api/named-schedules",
        json={"name": "Buffet Hours Test", "filler_show_id": filler_show_id},
        cookies=mis,
    )
    assert cr.status_code == 200, cr.text
    ns = cr.json()
    sched_id = ns["id"]
    assert ns["name"] == "Buffet Hours Test"
    assert ns["filler_show_id"] == filler_show_id

    # 2. List & PATCH named schedule
    lst = client.get("/api/named-schedules", cookies=mis)
    assert lst.status_code == 200
    assert any(s["id"] == sched_id for s in lst.json())

    pr = client.patch(
        f"/api/named-schedules/{sched_id}",
        json={"name": "Buffet Hours Renamed"},
        cookies=mis,
    )
    assert pr.status_code == 200
    assert pr.json()["name"] == "Buffet Hours Renamed"

    # 3. Create weekly rule attached to named schedule (Friday 11:00-15:00)
    rr = client.post(
        "/api/schedules",
        json={
            "schedule_id": sched_id,
            "name": "Friday Lunch",
            "rule_type": "weekly",
            "days_of_week": [4],
            "start_time": "11:00",
            "end_time": "15:00",
            "show_id": rule_show_id,
            "priority": 20,
            "enabled": True,
        },
        cookies=mis,
    )
    assert rr.status_code == 200, rr.text
    rule_id = rr.json()["id"]

    rules_resp = client.get(f"/api/schedules?schedule_id={sched_id}", cookies=mis)
    assert rules_resp.status_code == 200
    assert any(r["id"] == rule_id and r["schedule_id"] == sched_id for r in rules_resp.json())

    # 4. Assign named schedule as screen default_show_id
    ur = client.patch(
        f"/api/screens/{screen_id}",
        json={"default_show_id": sched_id},
        cookies=mis,
    )
    assert ur.status_code == 200, ur.text

    screens_after = client.get("/api/screens", cookies=mis).json()
    sc = next(s for s in screens_after if s["id"] == screen_id)
    assert sc["default_content_type"] == "schedule"
    assert sc["default_show_name"] == "Buffet Hours Renamed"
    assert sc["schedule_rule_count"] >= 1

    # 5. Verify resolve_screen_state picks rule inside window and filler outside window
    conn = db.get_conn()
    try:
        # Inside Friday 11:00-15:00 (2026-12-25 is a Friday)
        in_win = scheduler.resolve_screen_state(conn, screen_id, now=datetime(2026, 12, 25, 12, 30, tzinfo=tz))
        assert in_win is not None
        assert in_win["named_schedule"]["id"] == sched_id
        assert in_win["show"]["id"] == rule_show_id

        # Outside window (Tuesday 09:00)
        out_win = scheduler.resolve_screen_state(conn, screen_id, now=datetime(2026, 12, 22, 9, 0, tzinfo=tz))
        assert out_win is not None
        assert out_win["named_schedule"]["id"] == sched_id
        assert out_win["show"]["id"] == filler_show_id
    finally:
        conn.close()

    # 6. Delete named schedule clears screen assignment and removes rules
    dr = client.delete(f"/api/named-schedules/{sched_id}", cookies=mis)
    assert dr.status_code == 200
    assert client.get(f"/api/schedules?schedule_id={sched_id}", cookies=mis).json() == []
    sc_after_del = next(s for s in client.get("/api/screens", cookies=mis).json() if s["id"] == screen_id)
    assert sc_after_del["default_show_id"] is None

    # Restore original default_show_id to keep fixture tidy
    client.patch(f"/api/screens/{screen_id}", json={"default_show_id": orig_default}, cookies=mis)


def test_security_hardening_five_fixes(seeded_env, monkeypatch, tmp_path):
    import base64
    import hashlib
    import importlib.util
    from server import config, fleet, ws_hub

    # 1. Verify fleet.py sudo -S stdin fix, strict known_hosts, and password fallback gating
    src = fleet.REMOTE_EXEC
    assert "inner_cmd = f\"({cmd}) < {shlex.quote(tmp_in)}\"" in src
    assert "sudo -S -p '' env LC_ALL=C bash -c {shlex.quote(cmd)} < {shlex.quote(tmp_in)}" not in src
    assert "if not allow_password_fallback:" in src
    assert "StrictHostKeyChecking=yes" in src
    assert "RejectPolicy()" in src

    # Fail closed if ONDECK_SSH_KNOWN_HOSTS points to a missing file
    monkeypatch.setattr(config, "SSH_KNOWN_HOSTS", str(tmp_path / "does_not_exist_kh"))
    monkeypatch.setattr(config, "JUMP_HOST", "jump@192.0.2.1")
    res_kh = fleet.get_player_status("192.0.2.50")
    assert res_kh["ok"] is False and res_kh["auth"] == "host_key_missing"

    # 2. Verify ECDSA P-256 update signature enforcement in SelfUpdater
    priv = tmp_path / "ec_priv.pem"
    pub = tmp_path / "ec_pub.pem"
    subprocess.check_call(
        ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(priv)],
        stderr=subprocess.DEVNULL,
    )
    subprocess.check_call(
        ["openssl", "ec", "-in", str(priv), "-pubout", "-out", str(pub)],
        stderr=subprocess.DEVNULL,
    )
    pub_pem = pub.read_text(encoding="utf-8")

    spec = importlib.util.spec_from_file_location("ondeck_agent_sig", str(ROOT_DIR / "player" / "agent.py"))
    agent_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent_mod)

    ag_file = tmp_path / "agent.py"
    ag_file.write_text("AGENT_VERSION = '1.0.0'\ndef main():\n    pass\n", encoding="utf-8")
    new_file = tmp_path / "new_agent.py"
    new_bytes = b"AGENT_VERSION = '9.9.9'\ndef main():\n    return 42\n"
    new_file.write_bytes(new_bytes)
    new_sha = hashlib.sha256(new_bytes).hexdigest()
    sig_bin = tmp_path / "new_agent.sig"
    subprocess.check_call(
        ["openssl", "dgst", "-sha256", "-sign", str(priv), "-out", str(sig_bin), str(new_file)],
        stderr=subprocess.DEVNULL,
    )
    sig_b64 = base64.b64encode(sig_bin.read_bytes()).decode("ascii")

    upd = agent_mod.SelfUpdater(
        {
            "server_url": "https://ondeck.example.test",
            "cache_dir": str(tmp_path / "cache"),
            "auto_update": True,
            "update_signing_pubkey_pem": pub_pem,
        },
        agent_path=str(ag_file),
        jitter=False,
    )
    def _fake_download(filename, dest_tmp):
        Path(dest_tmp).write_bytes(new_bytes)
    upd._download_file = _fake_download

    # Missing signature fails closed
    assert upd._update_agent(new_sha, "9.9.9", "") is False
    assert b"9.9.9" not in ag_file.read_bytes()
    upd.failed_hashes.clear()

    # Tampered signature fails closed
    bad_sig = base64.b64encode(bytes([b ^ 0xFF for b in sig_bin.read_bytes()[:4]]) + sig_bin.read_bytes()[4:]).decode("ascii")
    assert upd._update_agent(new_sha, "9.9.9", bad_sig) is False
    assert b"9.9.9" not in ag_file.read_bytes()
    upd.failed_hashes.clear()

    # Valid signature succeeds and arms pending_sha for post-update rollback
    assert upd._update_agent(new_sha, "9.9.9", sig_b64) is True
    assert ag_file.read_bytes() == new_bytes
    boot_data = json.loads((tmp_path / "cache" / "boot_health.json").read_text(encoding="utf-8"))
    assert boot_data["pending_sha"] == new_sha
    assert boot_data["crash_count"] == 0

    # 3. Verify REQUIRE_PLAYER_TOKEN enforcement + isolated admin preview WS
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    screens = client.get("/api/screens", cookies=mis).json()
    sc_id = screens[0]["id"]
    raw_tok = "tok-" + ("a" * 40)
    tok_hash = hashlib.sha256(raw_tok.encode("utf-8")).hexdigest()

    conn = db.get_conn()
    try:
        conn.execute("UPDATE screens SET device_token_hash = ?, status = 'offline' WHERE id = ?", (tok_hash, sc_id))
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(config, "REQUIRE_PLAYER_TOKEN", True)

    # Unauthenticated manifest/heartbeat rejected
    assert client.get(f"/api/player/{sc_id}/manifest").status_code == 401
    assert client.post(f"/api/player/{sc_id}/heartbeat", json={"player_mode": "ondeck"}).status_code == 401

    # Valid device_token succeeds
    assert client.get(f"/api/player/{sc_id}/manifest", headers={"X-OnDeck-Device-Token": raw_tok}).status_code == 200
    assert client.post(f"/api/player/{sc_id}/heartbeat", json={"player_mode": "ondeck"}, headers={"X-OnDeck-Device-Token": raw_tok}).status_code == 200

    # Admin session cookie can still preview manifest
    assert client.get(f"/api/player/{sc_id}/manifest", cookies=mis).status_code == 200

    # Reset screen offline to prove preview WS never flips status online or steals real player slots
    conn = db.get_conn()
    try:
        conn.execute("UPDATE screens SET status = 'offline' WHERE id = ?", (sc_id,))
        conn.commit()
    finally:
        conn.close()

    # Unauthenticated WS rejected
    with pytest.raises(Exception):
        with client.websocket_connect(f"/ws/player/{sc_id}") as ws:
            ws.receive_text()

    # Preview WS with admin cookie connects, does NOT mark screen online, does NOT occupy real slots
    with client.websocket_connect(f"/ws/player/{sc_id}?preview=1", cookies=mis) as pws:
        msg = json.loads(pws.receive_text())
        assert msg["type"] == "connected" and msg["preview"] is True
        assert ws_hub.hub.is_connected(sc_id) is False
        conn = db.get_conn()
        try:
            assert conn.execute("SELECT status FROM screens WHERE id = ?", (sc_id,)).fetchone()["status"] == "offline"
        finally:
            conn.close()

    # Real player WS with valid token connects and IS tracked by hub
    with client.websocket_connect(f"/ws/player/{sc_id}?token={raw_tok}") as rws:
        msg = json.loads(rws.receive_text())
        assert msg["type"] == "connected" and msg["preview"] is False
        assert ws_hub.hub.is_connected(sc_id) is True

    # Release meta exposes signature fields once signed
    meta = client.get("/api/player/agent/meta").json()
    assert meta["version"] == "1.4.2"
    assert meta["sig_alg"] == "ecdsa-sha256"
    assert meta["agent_sig_b64"]
    assert meta["switch_sig_b64"]


def test_frontend_media_teardown_and_hash_persistence():
    script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const files = [
  "server/static/core.js",
  "server/static/views-dashboard.js",
  "server/static/views-screens.js",
  "server/static/views-content.js",
  "server/static/views-layout-editor.js",
  "server/static/views-schedules-alerts.js",
];

const html = fs.readFileSync("server/static/index.html", "utf8");
const ids = new Set([...html.matchAll(/id="([^"]+)"/g)].map(m => m[1]));

function makeEl(id = "") {
  return {
    id, innerHTML: "", textContent: "", value: "", checked: false, disabled: false,
    style: {}, dataset: {}, className: "", children: [], _iframes: [], _media: [],
    classList: {
      _set: new Set(),
      add(...c) { c.forEach(x => this._set.add(x)); },
      remove(...c) { c.forEach(x => this._set.delete(x)); },
      toggle(c, force) {
        if (force === undefined) this._set.has(c) ? this._set.delete(c) : this._set.add(c);
        else if (force) this._set.add(c);
        else this._set.delete(c);
      },
      contains(c) { return this._set.has(c); },
    },
    addEventListener() {}, removeEventListener() {},
    setAttribute() {}, getAttribute() { return null; }, removeAttribute() {},
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren() { this.children = []; },
    querySelector(sel) { return makeEl(sel); },
    querySelectorAll(sel) {
      if (sel === "iframe") return this._iframes;
      if (sel === "video, audio") return this._media;
      return [];
    },
    closest() { return null; }, focus() {}, click() {},
    getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; },
    play() { return Promise.resolve(); }, pause() {}, load() {},
  };
}

const elMap = new Map();
for (const id of ids) elMap.set(id, makeEl(id));
const viewEls = ["dashboard","screens","media","playlists","layouts","schedules","alerts","activity"].map(v => elMap.get(`view-${v}`));

const pushed = [];
const mockApi = {
  "/api/auth/me": { auth_enabled: true, user: { username: "admin", display_name: "Admin", role: "mis" } },
  "/api/health": { status: "ok", timezone: "America/Los_Angeles", active_alert: false, dirty: false },
  "/api/screens": [{ id: "1", name: "Screen 1", ip: "192.0.2.10", status: "online", player_mode: "ondeck", groups: ["lobby"], resolution: "1920x1080", orientation: "landscape" }],
  "/api/groups": [{ id: 1, key: "lobby", name: "Lobby", screen_ids: ["1"] }],
  "/api/playlists": [],
  "/api/shows": [],
  "/api/media": [],
  "/api/named-schedules": [],
  "/api/schedules": [],
  "/api/alerts": [],
  "/api/activities?limit=200": [],
  "/api/provision/defaults": { server_url: "https://example.test", timezone: "America/Los_Angeles" },
};

const ctx = {
  console,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
  requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
  addEventListener: () => {}, removeEventListener: () => {},
  URL, URLSearchParams, Date, Math, JSON, Array, Object, String, Number, Boolean, RegExp, Error, Promise, Map, Set,
  parseInt, parseFloat, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
  location: { href: "https://example.test/#screens/1?tab=network", origin: "https://example.test", pathname: "/", search: "", hash: "#screens/1?tab=network", replace() {}, reload() {} },
  history: {
    replaceState(_s, _t, u) { ctx.location.hash = String(u); pushed.push(["replace", String(u)]); },
    pushState(_s, _t, u) { ctx.location.hash = String(u); pushed.push(["push", String(u)]); },
  },
  navigator: { clipboard: { writeText: async () => {} } },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  fetch: async (url) => {
    const data = Object.prototype.hasOwnProperty.call(mockApi, url) ? mockApi[url] : {};
    const bodyText = JSON.stringify(data);
    return { ok: true, status: 200, json: async () => data, text: async () => bodyText, headers: { get: () => "application/json" } };
  },
  alert: () => {}, confirm: () => true, prompt: () => "",
  CustomEvent: class CustomEvent {}, Event: class Event {}, FormData: class FormData { append() {} }, Blob: class Blob {},
  DOMParser: class DOMParser { parseFromString() { return { body: makeEl("body") }; } },
  document: {
    getElementById: (id) => elMap.get(id) || null,
    querySelector: (sel) => (sel.startsWith("#") ? elMap.get(sel.slice(1)) || null : null),
    querySelectorAll: (sel) => (sel === ".view" ? viewEls : []),
    createElement: (tag) => makeEl(tag),
    createTextNode: (t) => ({ textContent: t }),
    addEventListener: () => {}, removeEventListener: () => {},
    body: makeEl("body"), documentElement: makeEl("html"), title: "OnDeck", activeElement: null,
  },
};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
for (const f of files) vm.runInContext(fs.readFileSync(f, "utf8"), ctx, { filename: f });

const O = ctx.window.OnDeck;
(async () => {
  for (let i = 0; i < 6; i++) await new Promise(r => setImmediate(r));
  // 1. Hash persisted on refresh restored screen detail + network tab
  assert.strictEqual(O.state.view, "screens");
  assert.strictEqual(O.state.selectedScreenId, "1");
  assert.strictEqual(O.state.screenTab, "network");

  // 2. Teardown kills iframe & video audio when navigating away from screens
  const vs = elMap.get("view-screens");
  let removed = false, paused = false, loaded = false;
  const fakeIframe = { src: "/player/1?preview=1", remove() { removed = true; } };
  const fakeVideo = { pause() { paused = true; }, removeAttribute() {}, load() { loaded = true; } };
  vs._iframes = [fakeIframe];
  vs._media = [fakeVideo];

  O.navigate("dashboard");
  assert.strictEqual(fakeIframe.src, "about:blank");
  assert.strictEqual(removed, true);
  assert.strictEqual(paused, true);
  assert.strictEqual(loaded, true);
  assert.strictEqual(vs.innerHTML, "");
  assert.strictEqual(ctx.location.hash, "#dashboard");
  assert(pushed.some(([m, u]) => m === "push" && u === "#dashboard"));
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
    proc = subprocess.run(["node", "-e", script], cwd=str(ROOT_DIR), capture_output=True, text=True)
    assert proc.returncode == 0, f"Frontend teardown/hash test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_schedule_skip_dates_single_occurrence(seeded_env):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    tz = ZoneInfo("America/Los_Angeles")

    shows = client.get("/api/shows", cookies=mis).json()
    filler_id = shows[0]["id"]
    friday_id = shows[1]["id"]
    sc = client.get("/api/screens", cookies=mis).json()[0]
    sc_id = sc["id"]
    orig_default = sc.get("default_show_id")

    ns = client.post("/api/named-schedules", json={"name": "Skip Date Test", "filler_show_id": filler_id}, cookies=mis).json()
    ns_id = ns["id"]
    try:
        client.patch(f"/api/screens/{sc_id}", json={"default_show_id": ns_id}, cookies=mis)
        rule = client.post(
            "/api/schedules",
            json={
                "schedule_id": ns_id,
                "name": "Friday Lunch",
                "rule_type": "weekly",
                "days_of_week": [4],
                "start_time": "11:00",
                "end_time": "15:00",
                "show_id": friday_id,
                "priority": 20,
                "enabled": True,
            },
            cookies=mis,
        ).json()
        rid = rule["id"]

        # Invalid date -> 422
        assert client.post(f"/api/schedules/{rid}/skip-date", json={"date": "2026-13-45"}, cookies=mis).status_code == 422
        # Skip Christmas Day 2026 (Friday)
        sk = client.post(f"/api/schedules/{rid}/skip-date", json={"date": "2026-12-25"}, cookies=mis)
        assert sk.status_code == 200, sk.text
        assert sk.json()["skip_dates"] == ["2026-12-25"]

        conn = db.get_conn()
        try:
            # Christmas Friday 12:30 -> filler (skipped!)
            m_xmas = scheduler.resolve_screen_state(conn, sc_id, now=datetime(2026, 12, 25, 12, 30, tzinfo=tz))
            assert m_xmas["show"]["id"] == filler_id
            # Next Friday 2027-01-01 12:30 -> Friday Lunch (still active!)
            m_jan1 = scheduler.resolve_screen_state(conn, sc_id, now=datetime(2027, 1, 1, 12, 30, tzinfo=tz))
            assert m_jan1["show"]["id"] == friday_id
        finally:
            conn.close()

        # PUT omitting skip_dates preserves existing skip_dates
        upd_keep = client.put(
            f"/api/schedules/{rid}",
            json={
                "schedule_id": ns_id,
                "name": "Friday Lunch",
                "rule_type": "weekly",
                "days_of_week": [4],
                "start_time": "11:00",
                "end_time": "15:00",
                "show_id": friday_id,
                "priority": 25,
                "enabled": True,
            },
            cookies=mis,
        )
        assert upd_keep.status_code == 200
        assert upd_keep.json()["skip_dates"] == ["2026-12-25"]

        # PUT with skip_dates: [] restores Christmas Friday
        upd_clr = client.put(
            f"/api/schedules/{rid}",
            json={
                "schedule_id": ns_id,
                "name": "Friday Lunch",
                "rule_type": "weekly",
                "days_of_week": [4],
                "start_time": "11:00",
                "end_time": "15:00",
                "show_id": friday_id,
                "priority": 25,
                "enabled": True,
                "skip_dates": [],
            },
            cookies=mis,
        )
        assert upd_clr.status_code == 200
        assert upd_clr.json()["skip_dates"] == []

        # Overnight rule skip_dates skips both pre-midnight and post-midnight segments
        ov_rule = {
            "rule_type": "weekly",
            "enabled": True,
            "days_of_week": [4],
            "start_time": "22:00",
            "end_time": "02:00",
            "skip_dates": ["2026-12-25"],
        }
        assert scheduler._rule_matches_now(ov_rule, scheduler.parse_dt("2026-12-25T23:30:00-08:00")) is False
        assert scheduler._rule_matches_now(ov_rule, scheduler.parse_dt("2026-12-26T01:30:00-08:00")) is False
        assert scheduler._rule_matches_now(ov_rule, scheduler.parse_dt("2027-01-01T23:30:00-08:00")) is True
        assert scheduler._rule_matches_now(ov_rule, scheduler.parse_dt("2027-01-02T01:30:00-08:00")) is True
    finally:
        client.delete(f"/api/named-schedules/{ns_id}", cookies=mis)
        client.patch(f"/api/screens/{sc_id}", json={"default_show_id": orig_default}, cookies=mis)


def test_ws_log_redaction_and_subprotocol_auth(seeded_env, monkeypatch):
    import hashlib
    import logging
    from starlette.websockets import WebSocketDisconnect
    from server import config, db, main

    filt = main._RedactTokenFilter()
    rec = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("10.1.10.5:1234", "GET", "/ws/player/s1?token=supersecret123&foo=bar", "1.1", 101),
        exc_info=None,
    )
    assert filt.filter(rec) is True
    assert "supersecret123" not in rec.getMessage()
    assert "token=[REDACTED]" in rec.getMessage()
    assert "foo=bar" in rec.getMessage()

    client = seeded_env["client"]
    sc_id = client.get("/api/screens", cookies=seeded_env["mis_cookies"]).json()[0]["id"]
    raw_tok = "tok_subproto_test_0123456789abcdef"
    tok_hash = hashlib.sha256(raw_tok.encode("utf-8")).hexdigest()
    conn = db.get_conn()
    try:
        conn.execute("UPDATE screens SET device_token_hash = ? WHERE id = ?", (tok_hash, sc_id))
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(config, "REQUIRE_PLAYER_TOKEN", True)

    with client.websocket_connect(f"/ws/player/{sc_id}", subprotocols=["ondeck.v1", f"ondeck-token.{raw_tok}"]) as ws:
        msg = ws.receive_json()
        assert msg["type"] == "connected"
        assert msg["screen_id"] == sc_id

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/player/{sc_id}", subprotocols=["ondeck.v1", "ondeck-token.wrong"]):
            pass


def test_idempotent_signing_script_includes_watchdog(tmp_path):
    import json
    import shutil
    import subprocess

    key = tmp_path / "test-key.pem"
    pub = tmp_path / "test-pub.pem"
    out = tmp_path / "release_sigs.json"
    subprocess.run(
        ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key)],
        check=True,
    )
    subprocess.run(
        ["openssl", "ec", "-in", str(key), "-pubout", "-out", str(pub)],
        check=True,
        capture_output=True,
    )
    script = Path(__file__).resolve().parent.parent / "scripts" / "sign_player_release.py"
    r1 = subprocess.run([sys.executable, str(script), "--key", str(key), "--pub", str(pub), "--out", str(out)], capture_output=True, text=True, check=True)
    assert "Signed 3 changed file(s)" in r1.stdout
    data = json.loads(out.read_text("utf-8"))
    assert set(data["files"].keys()) == {"agent.py", "ondeck-switch", "ondeck-wifi-watchdog"}
    first_bytes = out.read_bytes()

    # Second run must be a no-op (identical file bytes, no resigning)
    r2 = subprocess.run([sys.executable, str(script), "--key", str(key), "--pub", str(pub), "--out", str(out)], capture_output=True, text=True, check=True)
    assert "already up to date" in r2.stdout
    assert out.read_bytes() == first_bytes

    r3 = subprocess.run([sys.executable, str(script), "--pub", str(pub), "--out", str(out), "--verify-only"], capture_output=True, text=True, check=True)
    assert "[OK] Verified" in r3.stdout
    assert shutil.which("bash") is not None


def test_backups_archive_and_api_crud(seeded_env, monkeypatch):
    import io
    import json
    import sqlite3
    import tarfile
    from server import config

    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    monkeypatch.setattr(config, "API_TOKEN", "bkp_test_token_xyz")

    # API token auth works for off-PVC CronJob download
    r_tok = client.get("/api/admin/backup", headers={"Authorization": "Token bkp_test_token_xyz"})
    assert r_tok.status_code == 200
    assert r_tok.headers["content-type"].startswith("application/gzip")
    with tarfile.open(fileobj=io.BytesIO(r_tok.content), mode="r:gz") as tf:
        names = set(tf.getnames())
        assert "ondeck.db" in names
        assert "manifest.json" in names
        manifest = json.loads(tf.extractfile("manifest.json").read().decode("utf-8"))
        assert manifest["screen_count"] >= 1
        db_bytes = tf.extractfile("ondeck.db").read()
        tmp_db = Path(config.DATA_DIR) / "_verify_bkp.db"
        tmp_db.write_bytes(db_bytes)
        c = sqlite3.connect(str(tmp_db))
        try:
            assert c.execute("SELECT COUNT(*) FROM screens").fetchone()[0] >= 1
        finally:
            c.close()
            tmp_db.unlink(missing_ok=True)

    # Unauthenticated backup request rejected; MIS cookie accepted
    assert client.get("/api/admin/backup").status_code == 401
    assert client.get("/api/admin/backup", cookies=mis).status_code == 200
    assert client.get("/api/admin/backup", cookies=seeded_env["mktg_cookies"]).status_code == 403

    # Snapshot run / list / settings / download / delete
    r_run = client.post("/api/admin/backups/run", cookies=mis)
    assert r_run.status_code == 200
    fn = r_run.json()["filename"]
    lst = client.get("/api/admin/backups", cookies=mis)
    assert lst.status_code == 200
    assert any(s["filename"] == fn for s in lst.json()["snapshots"])
    assert client.put("/api/admin/backups/settings", json={"auto_daily": False, "retain_count": 7}, cookies=mis).json()["settings"]["retain_count"] == 7
    assert client.get(f"/api/admin/backups/{fn}", cookies=mis).status_code == 200
    assert client.delete(f"/api/admin/backups/{fn}", cookies=mis).status_code == 200
    assert client.get("/api/admin/backups/../../etc/passwd", cookies=mis).status_code in (400, 404)


def test_telemetry_working_hours_and_takeovers(seeded_env):
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    tz = ZoneInfo("America/Los_Angeles")
    screens = client.get("/api/screens", cookies=mis).json()
    sc = screens[0]
    sc_id = sc["id"]
    orig_default = sc.get("default_show_id")

    # Heartbeat telemetry stored & surfaced in /api/screens
    hb = client.post(
        f"/api/player/{sc_id}/heartbeat",
        json={
            "ip": sc.get("ip") or "192.0.2.99",
            "player_mode": "ondeck",
            "agent_version": "1.4.0 (abcdef01)",
            "telemetry": {
                "cpu_temp_c": 61.4,
                "disk_free_mb": 12000,
                "disk_total_mb": 24000,
                "disk_used_pct": 50.0,
                "mem_used_pct": 38.2,
                "net_type": "wifi",
                "wifi_ssid": "MEDIA",
                "wifi_rssi_dbm": -68,
                "wifi_freq_mhz": 5280,
                "wifi_band": "5GHz",
                "hdmi_connected": True,
                "display_power": "on",
                "watchdog_allow_reboot": True,
            },
        },
    )
    assert hb.status_code == 200
    hb_json = hb.json()
    assert "watchdog_sha256" in hb_json and "watchdog_sig_b64" in hb_json

    sc_after = next(s for s in client.get("/api/screens", cookies=mis).json() if s["id"] == sc_id)
    assert sc_after["telemetry"]["wifi_rssi_dbm"] == -68
    assert sc_after["telemetry"]["cpu_temp_c"] == 61.4
    assert sc_after["watchdog_allow_reboot"] is True

    # Working hours resolution (group inheritance + overnight + alert forces ON)
    conn = db.get_conn()
    try:
        wh_overnight = {"enabled": True, "windows": [{"days": [4], "start": "20:00", "end": "02:00"}]}
        grp_res = scheduler._eval_working_hours_dict(wh_overnight, datetime(2026, 12, 25, 21, 0, tzinfo=tz))
        assert grp_res is True
        assert scheduler._eval_working_hours_dict(wh_overnight, datetime(2026, 12, 26, 1, 0, tzinfo=tz)) is True
        assert scheduler._eval_working_hours_dict(wh_overnight, datetime(2026, 12, 26, 12, 0, tzinfo=tz)) is False

        # Set screen working hours OFF at noon and verify manifest honors it
        conn.execute(
            "UPDATE screens SET working_hours_json = ? WHERE id = ?",
            ('{"enabled": true, "windows": [{"days": [0,1,2,3,4,5,6], "start": "08:00", "end": "10:00"}]}', sc_id),
        )
        conn.commit()
        m_off = scheduler.resolve_screen_state(conn, sc_id, now=datetime(2026, 12, 23, 12, 0, tzinfo=tz))
        assert m_off["display_should_be_on"] is False

        # Active alert must force display_should_be_on = True
        alerts = client.get("/api/alerts", cookies=mis).json()
        if alerts:
            aid = alerts[0]["id"]
            conn.execute(
                "UPDATE emergency_alerts SET active = 1, target_type = 'screens', target_screen_ids_json = ?, start_time = ?, end_time = ? WHERE id = ?",
                (f'["{sc_id}"]', (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(), aid),
            )
            conn.commit()
            m_al = scheduler.resolve_screen_state(conn, sc_id, now=datetime(2026, 12, 23, 12, 0, tzinfo=tz))
            assert m_al["mode"] == "alert"
            assert m_al["display_should_be_on"] is True
            conn.execute("UPDATE emergency_alerts SET active = 0, start_time = NULL, end_time = NULL WHERE id = ?", (aid,))
            conn.commit()
    finally:
        conn.close()

    # Temporary message takeover preempts schedule and reverts when deleted
    tk_r = client.post(
        "/api/takeovers",
        json={
            "target_type": "screen",
            "target_id": sc_id,
            "content_type": "message",
            "message_title": "VIP Party",
            "message_body": "Lounge closed until 9 PM",
            "duration_minutes": 45,
        },
        cookies=mis,
    )
    assert tk_r.status_code == 200
    tk_id = tk_r.json()["id"]
    m_tk = client.get(f"/api/player/{sc_id}/manifest").json()
    assert m_tk["mode"] == "takeover"
    assert m_tk["takeover"]["id"] == tk_id
    assert "VIP Party" in m_tk["regions"][0]["html"]
    assert client.delete(f"/api/takeovers/{tk_id}", cookies=mis).status_code == 200
    m_post = client.get(f"/api/player/{sc_id}/manifest").json()
    assert m_post["mode"] != "takeover"
    # Clean up working_hours
    client.patch(f"/api/screens/{sc_id}", json={"default_show_id": orig_default, "working_hours": {"enabled": False, "windows": []}}, cookies=mis)


def test_playlist_item_dates_override_and_simulator(seeded_env):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    tz = ZoneInfo("America/Los_Angeles")
    media_list = [m for m in client.get("/api/media", cookies=mis).json() if not m.get("valid_after") and not m.get("valid_before") and not m.get("valid_slots")]
    assert len(media_list) >= 2
    m1, m2 = media_list[0]["id"], media_list[1]["id"]
    shows = client.get("/api/shows", cookies=mis).json()
    sh_override = shows[0]["id"]
    sh_parent = shows[1]["id"]

    # Playlist item valid_from / valid_until filtering
    pl_r = client.post(
        "/api/playlists",
        json={
            "name": "Promo Expiry Test",
            "items": [
                {"media_id": m1, "duration": 10, "valid_from": "2026-12-01", "valid_until": "2026-12-31"},
                {"media_id": m2, "duration": 10, "valid_from": "2027-01-01", "valid_until": "2027-01-31"},
            ],
        },
        cookies=mis,
    )
    assert pl_r.status_code == 200
    pl_id = pl_r.json()["id"]
    sc_id = client.get("/api/screens", cookies=mis).json()[0]["id"]
    orig_def = client.get("/api/screens", cookies=mis).json()[0].get("default_show_id")
    client.patch(f"/api/screens/{sc_id}", json={"default_show_id": pl_id}, cookies=mis)

    conn = db.get_conn()
    try:
        dec = scheduler.resolve_screen_state(conn, sc_id, now=datetime(2026, 12, 15, 12, 0, tzinfo=tz))
        dec_ids = [it["media_id"] for it in dec["regions"][0]["items"]]
        assert m1 in dec_ids and m2 not in dec_ids
        jan = scheduler.resolve_screen_state(conn, sc_id, now=datetime(2027, 1, 15, 12, 0, tzinfo=tz))
        jan_ids = [it["media_id"] for it in jan["regions"][0]["items"]]
        assert m2 in jan_ids and m1 not in jan_ids
    finally:
        conn.close()

    # Single-occurrence override-date + simulator
    ns = client.post("/api/named-schedules", json={"name": "Sim Test Sched", "filler_show_id": sh_parent}, cookies=mis).json()
    ns_id = ns["id"]
    rr = client.post(
        "/api/schedules",
        json={
            "schedule_id": ns_id,
            "name": "Regular Friday",
            "rule_type": "weekly",
            "days_of_week": [4],
            "start_time": "11:00",
            "end_time": "15:00",
            "show_id": sh_parent,
            "priority": 20,
            "enabled": True,
        },
        cookies=mis,
    ).json()
    ov = client.post(
        f"/api/schedules/{rr['id']}/override-date",
        json={
            "date": "2026-12-25",
            "name": "Christmas Brunch",
            "start_at": "2026-12-25T11:00:00",
            "end_at": "2026-12-25T15:00:00",
            "show_id": sh_override,
            "priority": 30,
        },
        cookies=mis,
    )
    assert ov.status_code == 200
    assert "2026-12-25" in ov.json()["parent"]["skip_dates"]

    sim = client.get(f"/api/schedules/simulate?target_type=schedule&target_id={ns_id}&at=2026-12-25T12:30:00", cookies=mis)
    assert sim.status_code == 200
    sj = sim.json()
    assert sj["winning_content"]["id"] == sh_override
    parent_eval = next(e for e in sj["evaluated_rules"] if e["id"] == rr["id"])
    assert "Skipped via exception date 2026-12-25" in parent_eval["reason"]

    client.delete(f"/api/named-schedules/{ns_id}", cookies=mis)
    client.patch(f"/api/screens/{sc_id}", json={"default_show_id": orig_def}, cookies=mis)
    client.delete(f"/api/playlists/{pl_id}", cookies=mis)


def test_media_folders_usage_unused_and_optimizer(seeded_env, tmp_path):
    import subprocess
    from server import thumbs

    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    media_list = client.get("/api/media", cookies=mis).json()
    mid = media_list[0]["id"]

    # Folder CRUD + bulk move
    assert client.post("/api/media-folders", json={"name": "Holidays"}, cookies=mis).status_code == 200
    assert any(f["name"] == "Holidays" for f in client.get("/api/media-folders", cookies=mis).json())
    mv = client.post("/api/media/bulk-move", json={"media_ids": [mid], "folder": "Holidays"}, cookies=mis)
    assert mv.status_code == 200 and mv.json()["moved"] == 1
    assert client.delete("/api/media-folders/Holidays", cookies=mis).status_code == 200
    m_after = next(m for m in client.get("/api/media", cookies=mis).json() if m["id"] == mid)
    assert m_after["folder"] == ""

    # Usage & unused endpoints
    u = client.get(f"/api/media/{mid}/usage", cookies=mis)
    assert u.status_code == 200 and "total_refs" in u.json()
    un = client.get("/api/media/unused", cookies=mis)
    assert un.status_code == 200 and "total_unused_bytes" in un.json()

    # Auto-optimizer downsizes a 2400x1600 synthetic JPEG via ffmpeg
    if Path(thumbs.FFMPEG_BIN).exists():
        img = tmp_path / "big.jpg"
        subprocess.run(
            [thumbs.FFMPEG_BIN, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=2400x1600:rate=1", "-frames:v", "1", "-q:v", "1", str(img)],
            check=True,
        )
        orig_sz = img.stat().st_size
        res = thumbs.optimize_uploaded_media(img, "image", max_dimension=1920)
        assert res["optimized"] is True
        assert res["new_bytes"] < orig_sz
        meta = thumbs.probe_media_metadata(img)
        assert max(meta["width"], meta["height"]) <= 1920


def test_widgets_weather_monitor_and_agent_helpers(seeded_env, monkeypatch):
    import importlib.util
    import io
    import json
    import urllib.request
    from datetime import datetime, timedelta, timezone
    from server import alerts_monitor, sanitize, weather

    # Widget sanitizer
    for wt, wcfg in [
        ("clock", {"format": "24h", "show_seconds": True, "color": "#fff"}),
        ("countdown", {"title": "NYE", "target_iso": "2027-01-01T00:00", "accent_color": "javascript:bad"}),
        ("qrcode", {"value": "https://featherfallscasino.com", "label": "Scan"}),
        ("ticker", {"text": "Hello casino!", "speed_px_sec": 999}),
        ("weather", {"location": "Oroville, CA", "lat": 39.486, "lon": -121.522, "units": "fahrenheit"}),
    ]:
        clean = sanitize.sanitize_region({"kind": "widget", "widget_type": wt, "width": 400, "height": 180, "widget_config": wcfg})
        assert clean["kind"] == "widget" and clean["widget_type"] == wt
    bad_cd = sanitize.sanitize_widget_region({"kind": "widget", "widget_type": "countdown", "widget_config": {"accent_color": "javascript:bad"}})
    assert bad_cd["widget_config"]["accent_color"] == "#f97316"
    fast_tk = sanitize.sanitize_widget_region({"kind": "widget", "widget_type": "ticker", "widget_config": {"speed_px_sec": 999}})
    assert fast_tk["widget_config"]["speed_px_sec"] == 400

    # Weather proxy mocking Open-Meteo
    fake_api = json.dumps({
        "current": {"temperature_2m": 72.4, "apparent_temperature": 71.0, "relative_humidity_2m": 40, "wind_speed_10m": 5.2, "weather_code": 0, "is_day": 1},
        "daily": {"time": ["2026-12-23", "2026-12-24"], "weather_code": [0, 61], "temperature_2m_max": [75, 62], "temperature_2m_min": [50, 45]},
    }).encode("utf-8")
    calls = []

    class _FakeResp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_urlopen(req, timeout=8):
        calls.append(req.full_url)
        return _FakeResp(fake_api)

    weather._mem_cache.clear()
    for _fp in weather._cache_dir().glob("*.json"):
        _fp.unlink(missing_ok=True)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    w1 = weather.get_weather(39.486, -121.522, "fahrenheit")
    w2 = weather.get_weather(39.486, -121.522, "fahrenheit")
    assert w1["current"]["temp"] == 72 and w1["current"]["label"] == "Clear"
    assert w2["current"]["temp"] == 72
    assert len(calls) == 1  # served from cache on second call

    # Fleet health monitor evaluation & API settings redaction
    client = seeded_env["client"]
    mis = seeded_env["mis_cookies"]
    sc_id = client.get("/api/screens", cookies=mis).json()[0]["id"]
    conn = db.get_conn()
    try:
        conn.execute(
            "UPDATE screens SET player_mode = 'ondeck', last_seen = ?, agent_version = '1.3.0', telemetry_json = ? WHERE id = ?",
            (datetime.now(timezone.utc).isoformat(), json.dumps({"cpu_temp_c": 85.0, "hdmi_connected": False}), sc_id),
        )
        conn.commit()
        settings = dict(alerts_monitor.DEFAULT_MONITOR_SETTINGS, enabled=True, alert_on_hdmi_disconnect=True, alert_on_high_temp_c=80, alert_on_agent_drift=True)
        issues = alerts_monitor.evaluate_fleet_health(conn, "1.4.0", settings_override=settings)
        kinds = {i["kind"] for i in issues if i["screen_id"] == sc_id}
        assert {"hdmi_disconnected", "high_temp", "agent_drift"}.issubset(kinds)
    finally:
        conn.close()

    r_put = client.put("/api/admin/monitor-settings", json={"enabled": False, "smtp_password": "secret_pw_change_me"}, cookies=mis)
    assert r_put.status_code == 200
    assert r_put.json()["settings"]["smtp_password"] == ""
    assert r_put.json()["settings"]["has_smtp_password"] is True

    # Agent helpers
    agent_path = Path(__file__).resolve().parent.parent / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_v140", agent_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.AGENT_VERSION == "1.4.2"
    telem = mod.collect_telemetry()
    assert isinstance(telem, dict)
    assert "watchdog_allow_reboot" in telem
    assert mod._eval_working_hours_local({"enabled": False}) is None
    assert mod._eval_working_hours_local({"enabled": True, "windows": [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "00:00", "end": "00:00"}]}) is True


def test_kiosk_resolution_selection_and_fleet_persistence(tmp_path):
    import importlib.util
    from server import fleet

    agent_path = Path(__file__).resolve().parent.parent / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_v141", agent_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.AGENT_VERSION == "1.4.2"

    # Explicit 1920x1080
    s1 = mod._write_kiosk_xinit_script(
        "/usr/bin/chromium-browser", str(tmp_path / "p1"), "http://127.0.0.1:8787/player", "3",
        rotation="normal", resolution="1920x1080", script_path=str(tmp_path / "k1.sh"),
    )
    txt1 = Path(s1).read_text("utf-8")
    assert "REQ_MODE=1920x1080" in txt1
    assert "--rate 60" in txt1

    # Default / auto-1080p caps 4K TVs at 1920x1080@60
    s2 = mod._write_kiosk_xinit_script(
        "/usr/bin/chromium-browser", str(tmp_path / "p2"), "http://127.0.0.1:8787/player", "3",
        rotation="", resolution="", script_path=str(tmp_path / "k2.sh"),
    )
    txt2 = Path(s2).read_text("utf-8")
    assert '"$cur_w" -gt 1920' in txt2
    assert "--mode 1920x1080 --rate 60" in txt2

    # Explicit 3840x2160 honored
    s3 = mod._write_kiosk_xinit_script(
        "/usr/bin/chromium-browser", str(tmp_path / "p3"), "http://127.0.0.1:8787/player", "3",
        rotation="normal", resolution="3840x2160", script_path=str(tmp_path / "k3.sh"),
    )
    assert "REQ_MODE=3840x2160" in Path(s3).read_text("utf-8")

    # Fleet set_display persists resolution & dispatches set_watchdog
    assert "d['resolution'] =" in fleet.REMOTE_EXEC
    assert '"set_display", "set_watchdog"' in fleet.REMOTE_EXEC


def test_omxplayer_uses_physical_unrotated_dimensions_on_portrait(monkeypatch, tmp_path):
    import importlib.util
    import subprocess

    agent_path = Path(__file__).resolve().parent.parent / "player" / "agent.py"
    spec = importlib.util.spec_from_file_location("ondeck_agent_v142", agent_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.AGENT_VERSION == "1.4.2"

    class _FakeState:
        cfg = {"rotation": "left", "resolution": "1080x1920", "display": ":0"}

    # Case 1: tvservice returns physical 1920x1080 even when rotated left
    def _fake_tv(cmd, **kw):
        if cmd[0] == "tvservice":
            return b"state 0xa [HDMI CUSTOM RGB lim 16:9], 1920x1080 @ 60.00Hz, progressive\n"
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(subprocess, "check_output", _fake_tv)
    hw = mod.HardwareVideoPlayer(_FakeState())
    assert (hw.width, hw.height) == (1920, 1080)
    assert hw.orientation == 270
    cmd = hw.build_command("/ds_storage/ondeck/cache/videos/v.mp4", fit="fit", mute=True)
    assert cmd[cmd.index("--win") + 1] == "0 0 1920 1080"
    assert cmd[cmd.index("--orientation") + 1] == "270"

    # Case 2: tvservice unavailable -> xrandr active mode line (NOT rotated 'current 1080 x 1920')
    def _fake_xr(cmd, **kw):
        if cmd[0] == "tvservice":
            raise FileNotFoundError("tvservice")
        if cmd[0] == "xrandr":
            return (
                b"Screen 0: minimum 320 x 200, current 1080 x 1920, maximum 7680 x 7680\n"
                b"HDMI-1 connected primary 1080x1920+0+0 left (normal left inverted right)\n"
                b"   3840x2160     30.00 +\n"
                b"   1920x1080     60.00*   50.00\n"
            )
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(subprocess, "check_output", _fake_xr)
    assert hw._detect_dimensions() == (1920, 1080)

    # Case 3: both unavailable -> cfg resolution swapped to landscape physical
    def _fake_none(cmd, **kw):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(subprocess, "check_output", _fake_none)
    assert hw._detect_dimensions() == (1920, 1080)








