"""Server-side thumbnail generation and media probing using ffmpeg/ffprobe."""

import concurrent.futures
import json
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from . import config, db

FFMPEG_BIN = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
FFPROBE_BIN = shutil.which("ffprobe") or "/usr/bin/ffprobe"


def thumb_path_for(media_id: str) -> Path:
    thumbs_root = config.THUMBS_DIR.resolve()
    safe_id = Path(str(media_id or "")).name
    if not safe_id or safe_id in (".", "..") or "/" in safe_id or "\\" in safe_id:
        raise ValueError(f"Invalid media_id for thumbnail: {media_id!r}")
    dest = (thumbs_root / f"{safe_id}.jpg").resolve()
    if thumbs_root not in dest.parents:
        raise ValueError(f"Thumbnail path escapes THUMBS_DIR: {media_id!r}")
    return dest


def probe_media_metadata(file_path: Path) -> Dict[str, Any]:
    """Extract width, height, and duration (seconds) using ffprobe (local file protocol only)."""
    meta: Dict[str, Any] = {"width": None, "height": None, "duration": None}
    if not Path(FFPROBE_BIN).exists() or not file_path.is_file():
        return meta
    try:
        r = subprocess.run(
            [
                FFPROBE_BIN,
                "-v", "quiet",
                "-protocol_whitelist", "file",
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


def optimize_uploaded_media(file_path: Path, media_type: str, max_dimension: int = 1920) -> Dict[str, Any]:
    """Auto-resize/compress oversized image or video uploads using ffmpeg.

    Only replaces `file_path` if transcoding succeeds AND produces a strictly smaller file.
    Skips animated GIFs and videos longer than 5 minutes.
    """
    orig_bytes = file_path.stat().st_size if file_path.is_file() else 0
    result: Dict[str, Any] = {
        "optimized": False,
        "original_bytes": orig_bytes,
        "new_bytes": orig_bytes,
        "new_path": file_path,
    }
    if not file_path.is_file() or not Path(FFMPEG_BIN).exists():
        return result

    ext = file_path.suffix.lower()
    max_dim = max(640, min(3840, int(max_dimension or 1920)))

    if media_type == "image":
        if ext == ".gif":
            return result
        meta = probe_media_metadata(file_path)
        w = meta.get("width") or 0
        h = meta.get("height") or 0
        oversized = (max(w, h) > max_dim) or (orig_bytes > 4 * 1024 * 1024)
        if not oversized:
            return result
        tmp = file_path.with_name(f".{file_path.stem}.opt.{uuid.uuid4().hex[:6]}{ext}")
        scale_filter = f"scale='if(gte(iw,ih),min({max_dim},iw),-2)':'if(gte(iw,ih),-2,min({max_dim},ih))'"
        enc_args = []
        if ext in (".jpg", ".jpeg"):
            enc_args = ["-q:v", "3"]
        elif ext == ".png":
            enc_args = ["-compression_level", "9"]
        elif ext == ".webp":
            enc_args = ["-quality", "82"]
        try:
            r = subprocess.run(
                [
                    FFMPEG_BIN, "-y", "-loglevel", "error",
                    "-protocol_whitelist", "file",
                    "-i", str(file_path),
                    "-vf", scale_filter,
                    *enc_args,
                    str(tmp),
                ],
                capture_output=True, text=True, timeout=60,
            )
            if r.returncode == 0 and tmp.is_file():
                new_bytes = tmp.stat().st_size
                if 0 < new_bytes < orig_bytes:
                    tmp.replace(file_path)
                    result["optimized"] = True
                    result["new_bytes"] = new_bytes
        except Exception:
            pass
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except Exception:
                    pass
        return result

    if media_type == "video":
        meta = probe_media_metadata(file_path)
        w = meta.get("width") or 0
        h = meta.get("height") or 0
        dur = meta.get("duration") or 0
        if dur <= 0 or dur > 300:
            return result
        est_bitrate = (orig_bytes * 8.0) / dur
        if max(w, h) <= max_dim and est_bitrate <= 10_000_000:
            return result
        target_path = file_path.with_suffix(".mp4") if ext != ".mp4" else file_path
        tmp = target_path.with_name(f".{target_path.stem}.opt.{uuid.uuid4().hex[:6]}.mp4")
        scale_filter = f"scale='if(gte(iw,ih),min({max_dim},iw),-2)':'if(gte(iw,ih),-2,min({max_dim},ih))'"
        try:
            r = subprocess.run(
                [
                    FFMPEG_BIN, "-y", "-loglevel", "error",
                    "-protocol_whitelist", "file",
                    "-i", str(file_path),
                    "-vf", scale_filter,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k",
                    "-movflags", "+faststart",
                    str(tmp),
                ],
                capture_output=True, text=True, timeout=120,
            )
            if r.returncode == 0 and tmp.is_file():
                new_bytes = tmp.stat().st_size
                if 0 < new_bytes < orig_bytes:
                    tmp.replace(target_path)
                    if target_path != file_path and file_path.exists():
                        try:
                            file_path.unlink()
                        except Exception:
                            pass
                    result["optimized"] = True
                    result["new_bytes"] = new_bytes
                    result["new_path"] = target_path
        except Exception:
            pass
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except Exception:
                    pass
        return result

    return result


def generate_thumbnail(media_id: str, media_type: str, local_path: Optional[str]) -> Optional[Path]:
    """Generate a 320px-wide JPEG thumbnail for a video or image asset (local file protocol only)."""
    if media_type not in ("video", "image") or not local_path:
        return None
    if not Path(FFMPEG_BIN).exists():
        return None

    media_root = config.MEDIA_DIR.resolve()
    src = (media_root / local_path).resolve()
    if media_root not in src.parents or not src.is_file():
        return None

    config.THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        dest = thumb_path_for(media_id)
    except ValueError:
        return None
    tmp = dest.parent / f".{dest.stem}.{uuid.uuid4().hex[:8]}.tmp.jpg"

    attempts = (["-ss", "1"], ["-ss", "0"]) if media_type == "video" else ([],)
    for seek in attempts:
        try:
            cmd = [
                FFMPEG_BIN, "-y", "-loglevel", "error",
                "-protocol_whitelist", "file",
                *seek, "-i", str(src),
                "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4",
                str(tmp),
            ]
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
    try:
        dest = thumb_path_for(mid)
    except ValueError:
        return {"id": mid, "thumb_ok": False, "meta": {}}
    thumb_ok = dest.exists() and dest.stat().st_size > 0
    if not thumb_ok:
        res = generate_thumbnail(mid, mtype, local_path)
        thumb_ok = res is not None and res.exists() and res.stat().st_size > 0

    meta: Dict[str, Any] = {}
    if local_path and (row.get("duration") is None or row.get("width") is None or row.get("height") is None):
        media_root = config.MEDIA_DIR.resolve()
        src = (media_root / local_path).resolve()
        if media_root in src.parents and src.is_file():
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
