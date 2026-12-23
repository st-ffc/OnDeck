"""Cached Open-Meteo weather proxy for OnDeck signage widgets."""

import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import config

logger = logging.getLogger("ondeck.weather")

CACHE_TTL_SEC = 900  # 15 minutes
_lock = threading.Lock()
_mem_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}

# WMO weather interpretation codes -> (label, icon_key)
_WMO_MAP: Dict[int, Tuple[str, str]] = {
    0: ("Clear", "sun"),
    1: ("Mainly Clear", "sun"),
    2: ("Partly Cloudy", "partly-cloudy"),
    3: ("Overcast", "cloudy"),
    45: ("Fog", "fog"),
    48: ("Freezing Fog", "fog"),
    51: ("Light Drizzle", "rain"),
    53: ("Drizzle", "rain"),
    55: ("Heavy Drizzle", "rain"),
    56: ("Freezing Drizzle", "rain"),
    57: ("Freezing Drizzle", "rain"),
    61: ("Light Rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy Rain", "rain"),
    66: ("Freezing Rain", "rain"),
    67: ("Freezing Rain", "rain"),
    71: ("Light Snow", "snow"),
    73: ("Snow", "snow"),
    75: ("Heavy Snow", "snow"),
    77: ("Snow Grains", "snow"),
    80: ("Rain Showers", "rain"),
    81: ("Rain Showers", "rain"),
    82: ("Heavy Showers", "rain"),
    85: ("Snow Showers", "snow"),
    86: ("Heavy Snow Showers", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm & Hail", "storm"),
    99: ("Severe Thunderstorm", "storm"),
}


def map_wmo_code(code: Optional[int]) -> Dict[str, str]:
    try:
        c = int(code) if code is not None else 0
    except (TypeError, ValueError):
        c = 0
    label, icon = _WMO_MAP.get(c, ("Cloudy", "cloudy"))
    return {"label": label, "icon": icon}


def _cache_dir() -> Path:
    d = config.DATA_DIR / "weather_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_key(lat: float, lon: float, units: str) -> str:
    return f"{lat:.2f}_{lon:.2f}_{units}"


def get_weather(lat: float, lon: float, units: str = "fahrenheit") -> Dict[str, Any]:
    lat_r = round(max(-90.0, min(90.0, float(lat))), 2)
    lon_r = round(max(-180.0, min(180.0, float(lon))), 2)
    unit_norm = "celsius" if str(units or "").lower() == "celsius" else "fahrenheit"
    key = _cache_key(lat_r, lon_r, unit_norm)
    disk_path = _cache_dir() / f"{key}.json"
    now = time.time()

    stale_data: Optional[Dict[str, Any]] = None
    with _lock:
        cached = _mem_cache.get(key)
        if cached:
            ts, payload = cached
            if (now - ts) < CACHE_TTL_SEC:
                return payload
            stale_data = payload

    if stale_data is None and disk_path.is_file():
        try:
            raw = json.loads(disk_path.read_text(encoding="utf-8"))
            ts = float(raw.get("_cached_at", 0))
            payload = raw.get("data")
            if isinstance(payload, dict):
                with _lock:
                    _mem_cache[key] = (ts, payload)
                if (now - ts) < CACHE_TTL_SEC:
                    return payload
                stale_data = payload
        except Exception:
            pass

    params = urllib.parse.urlencode({
        "latitude": f"{lat_r:.2f}",
        "longitude": f"{lon_r:.2f}",
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "temperature_unit": unit_norm,
        "wind_speed_unit": "mph",
        "timezone": "auto",
        "forecast_days": 4,
    })
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "OnDeck-Signage/2.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            api_data = json.loads(resp.read().decode("utf-8"))
        cur = api_data.get("current") or {}
        daily = api_data.get("daily") or {}
        wmo = map_wmo_code(cur.get("weather_code"))
        days = []
        dates = daily.get("time") or []
        codes = daily.get("weather_code") or []
        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        for i in range(min(len(dates), 4)):
            dc = map_wmo_code(codes[i] if i < len(codes) else None)
            days.append({
                "date": dates[i],
                "code": codes[i] if i < len(codes) else None,
                "label": dc["label"],
                "icon": dc["icon"],
                "high": round(float(highs[i])) if i < len(highs) and highs[i] is not None else None,
                "low": round(float(lows[i])) if i < len(lows) and lows[i] is not None else None,
            })

        payload = {
            "lat": lat_r,
            "lon": lon_r,
            "units": unit_norm,
            "unit_symbol": "°C" if unit_norm == "celsius" else "°F",
            "fetched_at": int(now),
            "current": {
                "temp": round(float(cur.get("temperature_2m"))) if cur.get("temperature_2m") is not None else None,
                "feels_like": round(float(cur.get("apparent_temperature"))) if cur.get("apparent_temperature") is not None else None,
                "humidity": round(float(cur.get("relative_humidity_2m"))) if cur.get("relative_humidity_2m") is not None else None,
                "wind_mph": round(float(cur.get("wind_speed_10m"))) if cur.get("wind_speed_10m") is not None else None,
                "is_day": bool(cur.get("is_day", 1)),
                "code": cur.get("weather_code"),
                "label": wmo["label"],
                "icon": wmo["icon"],
            },
            "daily": days,
            "stale": False,
        }
        with _lock:
            _mem_cache[key] = (now, payload)
        try:
            tmp = disk_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"_cached_at": now, "data": payload}), encoding="utf-8")
            tmp.replace(disk_path)
        except Exception:
            pass
        return payload
    except Exception as exc:
        logger.warning("Weather fetch failed for %s: %s", key, exc)
        if stale_data is not None:
            out = dict(stale_data)
            out["stale"] = True
            return out
        raise
