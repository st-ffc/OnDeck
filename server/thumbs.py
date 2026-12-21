"""Server-side thumbnail generation and media probing using ffmpeg/ffprobe."""

import concurrent.futures
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from . import config, db

FFMPEG_BIN = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
FFPROBE_BIN = shutil.which("ffprobe") or "/usr/bin/ffprobe"


def thumb_path_for(media_id: str) -> Path:
    return config.THUMBS_DIR / f"{media_id}.jpg"


def probe_media_metadata(file_path: Path) -> Dict[str, Any]:
    """Extract width, height, and duration (seconds) using ffprobe."""
    meta: Dict[str, Any] = {"width": None, "height": None, "duration": None}
    if not Path(FFPROBE_BIN).exists() or not file_path.is_file():
        return meta
    try:
        r = subprocess.run(
            [
                FFPROBE_BIN,
                "-v", "quiet",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                str(file_path),
            ],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode != 0 or not r.stdout:
            return meta
        info = json.loads(r.stdout)
        fmt = info.get("format") or {}
        if fmt.get("duration") is not None:
            try:
                meta["duration"] = round(float(fmt["duration"]), 2)
            except (TypeError, ValueError):
                pass
        for st in info.get("streams") or []:
            if st.get("codec_type") == "video":
                if st.get("width"):
                    meta["width"] = int(st["width"])
                if st.get("height"):
                    meta["height"] = int(st["height"])
                if meta["duration"] is None and st.get("duration") is not None:
                    try:
                        meta["duration"] = round(float(st["duration"]), 2)
                    except (TypeError, ValueError):
                        pass
                break
    except Exception:
        pass
    return meta


def generate_thumbnail(media_id: str, media_type: str, local_path: Optional[str]) -> Optional[Path]:
    """Generate a 320px-wide JPEG thumbnail for a video or image asset."""
    if media_type not in ("video", "image") or not local_path:
        return None
    if not Path(FFMPEG_BIN).exists():
        return None

    media_root = config.MEDIA_DIR.resolve()
    src = (media_root / local_path).resolve()
    if media_root not in src.parents or not src.is_file():
        return None

    config.THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    dest = thumb_path_for(media_id)
    tmp = dest.with_suffix(".tmp.jpg")

    attempts = (["-ss", "1"], ["-ss", "0"]) if media_type == "video" else ([],)
    for seek in attempts:
        try:
            cmd = [FFMPEG_BIN, "-y", "-loglevel", "error", *seek, "-i", str(src), "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", str(tmp)]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
            if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                tmp.replace(dest)
                return dest
        except Exception:
            pass
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except Exception:
                    pass
    return None


def _process_row(row: Dict[str, Any]) -> Dict[str, Any]:
    mid = row["id"]
    mtype = row["type"]
    local_path = row.get("local_path")
    dest = thumb_path_for(mid)
    thumb_ok = dest.exists() and dest.stat().st_size > 0
    if not thumb_ok:
        res = generate_thumbnail(mid, mtype, local_path)
        thumb_ok = res is not None and res.exists() and res.stat().st_size > 0

    meta: Dict[str, Any] = {}
    if local_path and (row.get("duration") is None or row.get("width") is None or row.get("height") is None):
        src = (config.MEDIA_DIR.resolve() / local_path).resolve()
        if src.is_file():
            meta = probe_media_metadata(src)

    return {"id": mid, "thumb_ok": thumb_ok, "meta": meta}


def generate_missing_thumbnails(db_path: Optional[Path] = None, max_workers: int = 4) -> Dict[str, Any]:
    config.ensure_dirs()
    conn = db.get_conn(db_path)
    try:
        rows = [
            db.row_to_media(r)
            for r in conn.execute("SELECT * FROM media WHERE type IN ('video', 'image')").fetchall()
        ]
    finally:
        conn.close()

    ok_count = 0
    fail_ids = []
    meta_updates = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        for res in ex.map(_process_row, rows):
            if res["thumb_ok"]:
                ok_count += 1
            else:
                fail_ids.append(res["id"])
            m = res["meta"]
            if m and any(m.get(k) is not None for k in ("width", "height", "duration")):
                meta_updates.append((m.get("width"), m.get("height"), m.get("duration"), res["id"]))

    if meta_updates:
        conn = db.get_conn(db_path)
        try:
            for w, h, dur, mid in meta_updates:
                conn.execute(
                    """UPDATE media
                       SET width = COALESCE(width, ?),
                           height = COALESCE(height, ?),
                           duration = COALESCE(duration, ?)
                       WHERE id = ?""",
                    (w, h, dur, mid),
                )
            conn.commit()
        finally:
            conn.close()

    return {"total": len(rows), "ok": ok_count, "failed": fail_ids, "probed": len(meta_updates)}


if __name__ == "__main__":
    print(json.dumps(generate_missing_thumbnails(), indent=2))
