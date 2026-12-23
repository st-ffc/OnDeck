#!/usr/bin/env python3
"""
Export all resources from the Yodeck REST API v2 and optionally import any
missing images and videos directly into OnDeck's media library.

Usage:
  YODECK_API_TOKEN=yodeck:... python3 scripts/export_yodeck_api.py \
      --export-dir migration/yodeck_api_export

  YODECK_API_TOKEN=yodeck:... python3 scripts/export_yodeck_api.py \
      --import-ondeck
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("America/Los_Angeles")
AUTO_SUFFIX_RE = re.compile(r"\(auto-[^)]+\)$")

BASE_URL = "https://app.yodeck.com/api/v2"
RESOURCES = ("media", "playlists", "layouts", "schedules", "screens")
SAFE_EXT_RE = re.compile(r"^[a-z0-9]{1,8}$")


def fetch_paginated(path: str, token: str, limit: int = 100) -> list:
    items = []
    sep = "&" if "?" in path else "?"
    url = f"{BASE_URL}{path}{sep}limit={limit}"
    while url:
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Token {token}",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, list):
            items.extend(data)
            break
        items.extend(data.get("results") or [])
        url = data.get("next")
    return items


def safe_ext(raw_ext: str, url: str, default: str) -> str:
    cand = (raw_ext or "").strip().lower().lstrip(".")
    if SAFE_EXT_RE.match(cand):
        return cand
    try:
        parsed_path = urllib.parse.urlparse(url).path
        suffix = Path(parsed_path).suffix.lower().lstrip(".")
        if SAFE_EXT_RE.match(suffix):
            return suffix
    except Exception:
        pass
    return default


def download_file(url: str, dest: Path, retries: int = 2) -> tuple:
    """Download URL atomically to dest, returning (sha256_hex, size_bytes)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp")
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OnDeck-Exporter/1.0"})
            h = hashlib.sha256()
            total = 0
            with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    total += len(chunk)
            if total == 0:
                raise RuntimeError("Downloaded 0 bytes")
            os.replace(tmp, dest)
            return h.hexdigest(), total
        except Exception as exc:
            last_err = exc
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed after {retries + 1} attempts: {last_err}")


def export_metadata(token: str, export_dir: Path) -> dict:
    export_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    media_items = []
    for res in RESOURCES:
        data = fetch_paginated(f"/{res}/", token)
        (export_dir / f"{res}.json").write_text(json.dumps(data, indent=2) + "\n")
        counts[res] = len(data)
        if res == "media":
            media_items = data

    breakdown = dict(
        Counter(
            f"{(m.get('media_origin') or {}).get('type') or 'unknown'}/"
            f"{(m.get('media_origin') or {}).get('source') or 'none'}"
            for m in media_items
        )
    )
    summary = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "media_breakdown": breakdown,
    }
    (export_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def _fetch_json(path: str, token: str) -> dict:
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        headers={
            "Authorization": f"Token {token}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _import_server_modules():
    root_dir = Path(__file__).resolve().parent.parent
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))
    if "/app" not in sys.path and Path("/app/server").is_dir():
        sys.path.insert(0, "/app")
    from server import config, db, sanitize, thumbs  # noqa: E402
    return config, db, sanitize, thumbs


def _shape_css_from_yodeck(cd: dict) -> tuple:
    st = (cd.get("shape_type") or "rect").strip().lower()
    if st in ("circle", "ellipse", "oval"):
        shape = "circle"
        radius = "9999px"
    elif st == "line":
        shape = "line"
        radius = "0px"
    else:
        shape = "rect"
        radius = "0px"
    fill = (cd.get("fill") or "transparent").strip()
    stroke = (cd.get("stroke") or "#ffffff").strip()
    try:
        sw = int(float(cd.get("strokeWidth") or 0))
    except (TypeError, ValueError):
        sw = 0
    if shape == "line" and fill.lower() in ("transparent", "rgba(255,255,255,0)", "rgba(0,0,0,0)"):
        fill = stroke
    css_parts = [f"background-color: {fill}", f"border-radius: {radius}"]
    if sw > 0:
        css_parts.append(f"border: {sw}px solid {stroke}")
    else:
        css_parts.append("border: 0px solid #ffffff")
    return shape, "; ".join(css_parts) + ";"


def _ensure_layout_image_media(token: str, img_id: int, existing_ids: set, config, db, thumbs) -> tuple:
    """Ensure image_{img_id} exists in OnDeck media & pl_layout_img_{img_id} playlist exists."""
    mid = f"image_{img_id}"
    downloaded = False
    size_bytes = 0
    if mid not in existing_ids:
        raw = _fetch_json(f"/media/{img_id}", token)
        args = raw.get("arguments") or {}
        dl_url = raw.get("thumbnail_url") or args.get("download_from_url")
        if not dl_url or not str(dl_url).lower().startswith(("http://", "https://")):
            raise RuntimeError(f"No HTTP download URL for layout image {img_id}")
        ext = safe_ext(raw.get("file_extension"), dl_url, "png")
        local_path = f"images/{mid}.{ext}"
        dest = config.MEDIA_DIR / local_path
        sha, size_bytes = download_file(dl_url, dest)
        meta = thumbs.probe_media_metadata(dest)
        thumbs.generate_thumbnail(mid, "image", local_path)
        name = raw.get("name") or f"Layout Image {img_id}"
        conn = db.get_conn(config.DB_PATH)
        try:
            db.begin_immediate(conn)
            conn.execute(
                """INSERT OR IGNORE INTO media
                   (id, type, name, file_id, local_path, url, width, height, duration,
                    valid_after, valid_before, valid_slots_json, sha256, bytes)
                   VALUES (?, 'image', ?, ?, ?, NULL, ?, ?, NULL, NULL, NULL, NULL, ?, ?)""",
                (mid, name, mid, local_path, meta.get("width"), meta.get("height"), sha, size_bytes),
            )
            conn.commit()
        finally:
            conn.close()
        existing_ids.add(mid)
        downloaded = True

    pl_id = f"pl_layout_img_{img_id}"
    conn = db.get_conn(config.DB_PATH)
    try:
        row = conn.execute("SELECT name FROM media WHERE id = ?", (mid,)).fetchone()
        mname = row[0] if row else f"Layout Image {img_id}"
        items_json = json.dumps([{"media_id": mid, "duration": 60, "transition": "none"}])
        db.begin_immediate(conn)
        conn.execute(
            """INSERT OR IGNORE INTO playlists (id, name, shuffle, type, items_json)
               VALUES (?, ?, 0, 'images', ?)""",
            (pl_id, f"[Layout Asset] {mname}", items_json),
        )
        conn.commit()
    finally:
        conn.close()
    return pl_id, downloaded, size_bytes


def import_missing_layouts(token: str) -> dict:
    config, db, sanitize, thumbs = _import_server_modules()
    layouts = fetch_paginated("/layouts/", token)
    db.init_db(config.DB_PATH)
    conn = db.get_conn(config.DB_PATH)
    try:
        existing_shows = {r[0] for r in conn.execute("SELECT id FROM shows").fetchall()}
        existing_media = {r[0] for r in conn.execute("SELECT id FROM media").fetchall()}
    finally:
        conn.close()

    imported = []
    skipped_existing = 0
    downloaded_images = 0
    total_img_bytes = 0
    skipped_widgets = 0
    failed = []

    for l in layouts:
        lid = l["id"]
        show_id = f"show_{lid}"
        if show_id in existing_shows:
            skipped_existing += 1
            continue

        raw_regions = sorted(l.get("regions") or [], key=lambda r: (r.get("zindex") or 0, r.get("order") or 0))
        cw = l.get("resolution_width") or (raw_regions[0].get("res_width") if raw_regions else None) or 1920
        ch = l.get("resolution_height") or (raw_regions[0].get("res_height") if raw_regions else None) or 1080
        bg_raw = (l.get("background_color") or "#000000").strip()
        bg_color = "#000000" if bg_raw.lower() == "transparent" else bg_raw

        out_regions = []
        layout_widgets_skipped = 0
        for r in raw_regions:
            cd = r.get("content_data")
            item = r.get("item")
            geom = {
                "left": int(round(float(r.get("left") or 0))),
                "top": int(round(float(r.get("top") or 0))),
                "width": max(2, int(round(float(r.get("width") or cw)))),
                "height": max(2, int(round(float(r.get("height") or ch)))),
                "zindex": int(r.get("zindex") or (len(out_regions) + 2)),
            }
            if isinstance(cd, dict) and cd.get("type") == "text":
                fonts = cd.get("fonts") if isinstance(cd.get("fonts"), list) and cd.get("fonts") else ["Arial"]
                reg = {
                    "kind": "html",
                    **geom,
                    "transparent": bool(cd.get("enable_transparency", r.get("enable_transparency", True))),
                    "opacity": 1,
                    "fonts": fonts,
                    "css": cd.get("css") or "",
                    "html": cd.get("html") or "",
                }
                out_regions.append(sanitize.sanitize_region(reg))
            elif isinstance(cd, dict) and cd.get("type") == "shape":
                shape_kind, css_str = _shape_css_from_yodeck(cd)
                reg = {
                    "kind": "html",
                    "shape": shape_kind,
                    **geom,
                    "transparent": False,
                    "opacity": 1,
                    "css": css_str,
                    "html": "",
                }
                out_regions.append(sanitize.sanitize_region(reg))
            elif isinstance(item, dict) and item.get("type") == "image":
                iid = item.get("id")
                if not iid:
                    continue
                try:
                    pl_id, was_dl, sz = _ensure_layout_image_media(token, int(iid), existing_media, config, db, thumbs)
                    if was_dl:
                        downloaded_images += 1
                        total_img_bytes += sz
                    out_regions.append({
                        "kind": "playlist",
                        "playlist_id": pl_id,
                        **geom,
                        "transparent": bool(r.get("enable_transparency", True)),
                        "fit": "fit" if r.get("fit") == "fit" else "crop",
                        "mute": True,
                        "gapless": True,
                    })
                except Exception as exc:
                    failed.append({"layout": show_id, "image_id": iid, "error": str(exc)})
            elif isinstance(item, dict) and item.get("type") == "widget":
                layout_widgets_skipped += 1
                skipped_widgets += 1

        conn = db.get_conn(config.DB_PATH)
        try:
            db.begin_immediate(conn)
            conn.execute(
                """INSERT OR IGNORE INTO shows (id, name, canvas_width, canvas_height, background_color, regions_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (show_id, l.get("name") or f"Layout {lid}", int(cw), int(ch), bg_color, json.dumps(out_regions)),
            )
            conn.commit()
        finally:
            conn.close()
        existing_shows.add(show_id)
        imported.append({
            "id": show_id,
            "name": l.get("name"),
            "resolution": f"{int(cw)}x{int(ch)}",
            "regions": len(out_regions),
            "skipped_widgets": layout_widgets_skipped,
        })

    return {
        "yodeck_layouts_total": len(layouts),
        "skipped_existing": skipped_existing,
        "imported_layouts": len(imported),
        "layouts": imported,
        "downloaded_images": downloaded_images,
        "downloaded_images_mb": round(total_img_bytes / (1024 * 1024), 2),
        "skipped_widgets": skipped_widgets,
        "failed": failed,
    }


def import_missing_media(token: str, workers: int = 8) -> dict:
    config, db, _sanitize, thumbs = _import_server_modules()

    media_items = fetch_paginated("/media/", token)
    db.init_db(config.DB_PATH)
    conn = db.get_conn(config.DB_PATH)
    try:
        existing_ids = {r[0] for r in conn.execute("SELECT id FROM media").fetchall()}
    finally:
        conn.close()

    to_import = []
    skipped_existing = 0
    skipped_other = []

    for m in media_items:
        mid = m["id"]
        mtype = ((m.get("media_origin") or {}).get("type") or "").strip().lower()
        cand_ids = {f"image_{mid}", f"video_{mid}", f"url_{mid}", str(mid)}
        if cand_ids & existing_ids:
            skipped_existing += 1
            continue

        args = m.get("arguments") or {}
        if mtype == "image":
            dl_url = m.get("thumbnail_url") or args.get("download_from_url")
            if not dl_url:
                skipped_other.append({"id": mid, "type": mtype, "name": m.get("name"), "reason": "no_url"})
                continue
            ext = safe_ext(m.get("file_extension"), dl_url, "jpg")
            to_import.append({
                "yodeck_id": mid,
                "id": f"image_{mid}",
                "type": "image",
                "name": m.get("name") or f"Image {mid}",
                "file_id": f"image_{mid}",
                "local_path": f"images/image_{mid}.{ext}",
                "download_url": dl_url,
                "raw": m,
            })
        elif mtype == "video":
            msrc = ((m.get("media_origin") or {}).get("source") or "").strip().lower()
            dl_url = args.get("play_from_url")
            if msrc == "stream" or (dl_url and not str(dl_url).lower().startswith(("http://", "https://"))):
                skipped_other.append({"id": mid, "type": f"{mtype}/{msrc or 'stream'}", "name": m.get("name"), "reason": "non_http_stream"})
                continue
            if not dl_url:
                skipped_other.append({"id": mid, "type": mtype, "name": m.get("name"), "reason": "no_url"})
                continue
            ext = safe_ext("", dl_url, "mp4")
            to_import.append({
                "yodeck_id": mid,
                "id": f"video_{mid}",
                "type": "video",
                "name": m.get("name") or f"Video {mid}",
                "file_id": f"video_{mid}_1080p",
                "local_path": f"videos/video_{mid}_1080p.{ext}",
                "download_url": dl_url,
                "raw": m,
            })
        else:
            skipped_other.append({"id": mid, "type": mtype, "name": m.get("name"), "reason": "non_binary_type"})

    def _process(entry: dict) -> dict:
        dest = config.MEDIA_DIR / entry["local_path"]
        sha, size_bytes = download_file(entry["download_url"], dest)
        meta = thumbs.probe_media_metadata(dest)
        thumbs.generate_thumbnail(entry["id"], entry["type"], entry["local_path"])
        raw = entry["raw"]
        args = raw.get("arguments") or {}
        avail = raw.get("availability_schedule") or {}
        valid_after = avail.get("available_after") if avail.get("enable") is True else None
        valid_before = avail.get("available_before") if avail.get("enable") is True else None
        width = meta.get("width") or args.get("resolution_width")
        height = meta.get("height") or args.get("resolution_height")
        duration = meta.get("duration")
        if duration is None:
            raw_dur = args.get("duration") if args.get("duration") is not None else raw.get("default_duration")
            try:
                duration = float(raw_dur) if raw_dur is not None else None
            except (TypeError, ValueError):
                duration = None
        return {
            "id": entry["id"],
            "type": entry["type"],
            "name": entry["name"],
            "file_id": entry["file_id"],
            "local_path": entry["local_path"],
            "url": None,
            "width": width,
            "height": height,
            "duration": duration,
            "valid_after": valid_after,
            "valid_before": valid_before,
            "valid_slots_json": None,
            "sha256": sha,
            "bytes": size_bytes,
        }

    imported_rows = []
    failed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(_process, e): e for e in to_import}
        for fut in concurrent.futures.as_completed(futs):
            entry = futs[fut]
            try:
                row = fut.result()
                imported_rows.append(row)
            except Exception as exc:
                failed.append({"id": entry["id"], "type": entry["type"], "name": entry["name"], "error": str(exc)})

    if imported_rows:
        conn = db.get_conn(config.DB_PATH)
        try:
            db.begin_immediate(conn)
            for r in imported_rows:
                conn.execute(
                    """INSERT OR IGNORE INTO media
                       (id, type, name, file_id, local_path, url, width, height, duration,
                        valid_after, valid_before, valid_slots_json, sha256, bytes)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        r["id"], r["type"], r["name"], r["file_id"], r["local_path"],
                        r["url"], r["width"], r["height"], r["duration"],
                        r["valid_after"], r["valid_before"], r["valid_slots_json"],
                        r["sha256"], r["bytes"],
                    ),
                )
            conn.commit()
        finally:
            conn.close()

    total_bytes = sum(r["bytes"] for r in imported_rows)
    return {
        "yodeck_total": len(media_items),
        "skipped_existing": skipped_existing,
        "skipped_other": skipped_other,
        "imported": len(imported_rows),
        "imported_by_type": dict(Counter(r["type"] for r in imported_rows)),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "failed": failed,
    }


def _clean_source_name(name: str) -> str:
    return AUTO_SUFFIX_RE.sub("", (name or "").strip()).strip()


def _parse_yodeck_local_dt(raw: str) -> datetime:
    """Yodeck schedule `start` values are already local wall-clock time labeled with 'Z'."""
    s = (raw or "").strip()
    if s.endswith("Z"):
        s = s[:-1]
    if "+" in s[10:]:
        s = s[: s.index("+", 10)]
    elif "-" in s[10:]:
        s = s[: s.index("-", 10)]
    return datetime.fromisoformat(s)


def import_schedules(export_dir: Path, db_path: Path | None = None) -> dict:
    """Import missing Yodeck playlists and all named schedules/rules from local export JSON."""
    config, db, _sanitize, _thumbs = _import_server_modules()
    target_db = Path(db_path) if db_path else config.DB_PATH
    db.init_db(target_db)

    playlists_path = export_dir / "playlists.json"
    schedules_path = export_dir / "schedules.json"
    y_playlists = json.loads(playlists_path.read_text(encoding="utf-8")) if playlists_path.is_file() else []
    y_schedules = json.loads(schedules_path.read_text(encoding="utf-8")) if schedules_path.is_file() else []

    conn = db.get_conn(target_db)
    try:
        db.begin_immediate(conn)

        shows = {r["id"] for r in conn.execute("SELECT id FROM shows").fetchall()}
        show_names = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM shows").fetchall()}
        media_types = {r["id"]: r["type"] for r in conn.execute("SELECT id, type FROM media").fetchall()}
        playlists = {r["id"] for r in conn.execute("SELECT id FROM playlists").fetchall()}

        def resolve_media_id(yid) -> tuple:
            for prefix in ("image_", "video_", "url_", "media_"):
                cand = f"{prefix}{yid}"
                if cand in media_types:
                    return cand, media_types[cand]
            return None, None

        def resolve_target(src: dict | None) -> str | None:
            if not src:
                return None
            st = src.get("source_type")
            sid = src.get("source_id")
            sname = src.get("source_name") or ""
            if not st or not sid:
                return None
            if st == "layout":
                cand = f"show_{sid}"
                return cand if cand in shows else show_names.get(sname)
            if st == "playlist":
                cand = f"playlist_{sid}"
                if cand in playlists:
                    return cand
                return show_names.get(sname)
            if st == "media":
                mid, _ = resolve_media_id(sid)
                if mid:
                    return mid
                return show_names.get(sname)
            return None

        imported_playlists = []
        skipped_playlist_items = []
        for p in y_playlists:
            pid = f"playlist_{p['id']}"
            if pid in playlists:
                continue
            raw_items = sorted(p.get("items") or [], key=lambda it: it.get("priority", 0))
            items_out = []
            for order_idx, it in enumerate(raw_items):
                if it.get("type") == "media":
                    mid, mtype = resolve_media_id(it.get("id"))
                    if not mid:
                        skipped_playlist_items.append({"playlist": pid, "item": it.get("id"), "name": it.get("name")})
                        continue
                    item_type = "anyvideo" if mtype == "video" else mtype
                    dur = -1 if mtype == "video" else int(it.get("duration") or 10)
                    items_out.append({"order": order_idx, "media_id": mid, "type": item_type, "duration": dur})
                else:
                    skipped_playlist_items.append({"playlist": pid, "item": it.get("id"), "type": it.get("type"), "name": it.get("name")})
            ptype = p.get("type") or ("single" if len(items_out) == 1 else "mixed")
            shuffle = 1 if (p.get("playback_options") or {}).get("random_playback") else 0
            conn.execute(
                """INSERT INTO playlists (id, name, shuffle, type, items_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (pid, p.get("name") or pid, shuffle, ptype, json.dumps(items_out)),
            )
            playlists.add(pid)
            imported_playlists.append({"id": pid, "name": p.get("name"), "items": len(items_out)})

        cutoff_once = datetime(2026, 12, 1)
        imported_schedules = []
        total_rules = 0
        skipped_expired = 0
        unresolved_targets = []

        for s in y_schedules:
            sched_id = f"schedule_{s['id']}"
            sname = (s.get("name") or sched_id).strip()
            filler_raw = s.get("filler_content") or {}
            filler_id = resolve_target(filler_raw)
            if filler_raw.get("source_id") and not filler_id:
                unresolved_targets.append({
                    "schedule": sname, "role": "filler", "source": filler_raw,
                })

            conn.execute(
                """INSERT INTO schedules (id, name, filler_show_id)
                   VALUES (?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET name = excluded.name, filler_show_id = excluded.filler_show_id""",
                (sched_id, sname, filler_id),
            )
            conn.execute("DELETE FROM schedule_rules WHERE schedule_id = ?", (sched_id,))

            sched_rules = 0
            for ev in s.get("events") or []:
                rec = ev.get("recurrence")
                start_raw = ev.get("start") or ""
                if not start_raw:
                    continue
                start_dt = _parse_yodeck_local_dt(start_raw)
                dur_min = int(ev.get("duration") or 0)
                end_dt = start_dt + timedelta(minutes=dur_min)

                src = ev.get("source") or {}
                show_id = resolve_target(src)
                if not show_id:
                    if rec == "w" or end_dt >= cutoff_once:
                        unresolved_targets.append({
                            "schedule": sname, "event_id": ev.get("id"), "start": start_raw, "source": src,
                        })
                    continue

                rule_name = _clean_source_name(src.get("source_name") or f"Event {ev.get('id')}") or f"Event {ev.get('id')}"
                priority = int(ev.get("priority") or 10)

                if rec == "w":
                    bits = (ev.get("days_of_week") or "1111111").strip()
                    days = [i for i, ch in enumerate(bits) if ch == "1"]
                    if not days:
                        continue
                    skip_dates = sorted({
                        ex["skip_on"] for ex in (ev.get("exceptions") or [])
                        if isinstance(ex, dict) and ex.get("skip_on")
                    })
                    conn.execute(
                        """INSERT INTO schedule_rules
                           (screen_id, schedule_id, name, rule_type, days_of_week_json, start_time, end_time, start_at, end_at, skip_dates_json, show_id, priority, enabled)
                           VALUES (?, ?, ?, 'weekly', ?, ?, ?, NULL, NULL, ?, ?, ?, 1)""",
                        (
                            "", sched_id, rule_name, json.dumps(days),
                            start_dt.strftime("%H:%M"), end_dt.strftime("%H:%M"),
                            json.dumps(skip_dates),
                            show_id, priority,
                        ),
                    )
                    sched_rules += 1
                    total_rules += 1
                elif rec == "o":
                    if end_dt < cutoff_once:
                        skipped_expired += 1
                        continue
                    st_aware = start_dt.replace(tzinfo=LOCAL_TZ)
                    en_aware = end_dt.replace(tzinfo=LOCAL_TZ)
                    conn.execute(
                        """INSERT INTO schedule_rules
                           (screen_id, schedule_id, name, rule_type, days_of_week_json, start_time, end_time, start_at, end_at, show_id, priority, enabled)
                           VALUES (?, ?, ?, 'once', NULL, NULL, NULL, ?, ?, ?, ?, 1)""",
                        (
                            "", sched_id, rule_name,
                            st_aware.isoformat(), en_aware.isoformat(),
                            show_id, priority,
                        ),
                    )
                    sched_rules += 1
                    total_rules += 1

            imported_schedules.append({
                "id": sched_id,
                "name": sname,
                "filler_show_id": filler_id,
                "rules": sched_rules,
            })

        db.bump_pending_changes(conn)
        conn.commit()
    finally:
        conn.close()

    return {
        "db_path": str(target_db),
        "playlists_imported": len(imported_playlists),
        "playlists": imported_playlists,
        "skipped_playlist_items": skipped_playlist_items,
        "schedules_imported": len(imported_schedules),
        "rules_imported": total_rules,
        "skipped_expired_once": skipped_expired,
        "unresolved_targets": unresolved_targets,
        "schedules": imported_schedules,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Yodeck API v2 resources and import missing media/layouts/schedules into OnDeck.")
    parser.add_argument("--token", default="", help="Yodeck API token (defaults to YODECK_API_TOKEN env var).")
    parser.add_argument("--export-dir", type=Path, default=None, help="Directory to save/read paginated JSON exports.")
    parser.add_argument("--db", type=Path, default=None, help="Target SQLite DB path for --import-schedules.")
    parser.add_argument("--import-ondeck", action="store_true", help="Download and import missing images/videos into OnDeck.")
    parser.add_argument("--import-layouts", action="store_true", help="Import missing saved Yodeck layouts (and embedded images) into OnDeck.")
    parser.add_argument("--import-schedules", action="store_true", help="Import missing playlists and all named schedules from --export-dir.")
    parser.add_argument("--workers", type=int, default=8, help="Concurrent download workers for --import-ondeck.")
    args = parser.parse_args()

    if not args.export_dir and not args.import_ondeck and not args.import_layouts and not args.import_schedules:
        print("Error: specify --export-dir, --import-ondeck, --import-layouts, and/or --import-schedules.", file=sys.stderr)
        return 1

    needs_token = bool(args.import_ondeck or args.import_layouts or (args.export_dir and not args.import_schedules))
    token = (args.token or os.environ.get("YODECK_API_TOKEN") or "").strip()
    if needs_token and not token:
        print("Error: set YODECK_API_TOKEN env var or pass --token.", file=sys.stderr)
        return 1

    result = {}
    if args.export_dir and not (args.import_schedules and not args.import_ondeck and not args.import_layouts and not token):
        result["export"] = export_metadata(token, args.export_dir)
    if args.import_ondeck:
        result["import"] = import_missing_media(token, workers=args.workers)
    if args.import_layouts:
        result["import_layouts"] = import_missing_layouts(token)
    if args.import_schedules:
        if not args.export_dir:
            print("Error: --import-schedules requires --export-dir pointing to Yodeck JSON exports.", file=sys.stderr)
            return 1
        result["import_schedules"] = import_schedules(args.export_dir, db_path=args.db)

    print(json.dumps(result, indent=2))
    if (args.import_ondeck and result["import"]["failed"]) or (args.import_layouts and result["import_layouts"]["failed"]):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
