"""Environment-driven configuration for the OnDeck signage server."""

import ipaddress
import logging
import os
import secrets
from pathlib import Path
from typing import Optional

logger = logging.getLogger("ondeck.config")

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(dotenv_path: Path) -> None:
    """Load simple KEY=VALUE entries from .env without overriding real environment variables."""
    if not dotenv_path.is_file():
        return
    try:
        for raw_line in dotenv_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[7:].strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            if key:
                os.environ.setdefault(key, val)
    except Exception as exc:
        logger.warning("Could not parse .env file %s: %s", dotenv_path, exc)


_load_dotenv(BASE_DIR / ".env")

PLAYER_DIR = BASE_DIR / "player"
DATA_DIR = Path(os.environ.get("ONDECK_DATA_DIR") or os.environ.get("SIGNAGE_DATA_DIR") or str(BASE_DIR / "data"))
MEDIA_DIR = Path(os.environ.get("ONDECK_MEDIA_DIR") or os.environ.get("SIGNAGE_MEDIA_DIR") or str(DATA_DIR / "media"))
THUMBS_DIR = Path(os.environ.get("ONDECK_THUMBS_DIR") or os.environ.get("SIGNAGE_THUMBS_DIR") or str(DATA_DIR / "thumbs"))
DB_PATH = Path(os.environ.get("ONDECK_DB_PATH") or os.environ.get("SIGNAGE_DB_PATH") or str(DATA_DIR / "ondeck.db"))
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _parse_port(val: str, default: int = 8080) -> int:
    s = (val or "").strip()
    if s.isdigit():
        return int(s)
    return default


def _parse_int(val: Optional[str], default: int) -> int:
    s = str(val or "").strip()
    try:
        return int(s)
    except ValueError:
        return default


def _parse_csv(val: str, default: str) -> list[str]:
    raw = val if val is not None and val.strip() != "" else default
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parse_networks(entries: list[str]) -> list:
    nets = []
    for entry in entries:
        try:
            nets.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid CIDR in ONDECK_TRUSTED_PROXIES: %r", entry)
    return nets


TIMEZONE = os.environ.get("ONDECK_TIMEZONE") or os.environ.get("SIGNAGE_TIMEZONE") or "America/Los_Angeles"
HOST = os.environ.get("ONDECK_HOST") or os.environ.get("SIGNAGE_HOST") or "0.0.0.0"
PORT = _parse_port(os.environ.get("ONDECK_LISTEN_PORT") or os.environ.get("ONDECK_PORT") or os.environ.get("SIGNAGE_PORT") or "8080")

# Active Directory (LDAPS) authentication & RBAC settings (fail-closed default).
AUTH_ENABLED = (os.environ.get("ONDECK_AUTH_ENABLED") or "true").strip().lower() in ("1", "true", "yes")

# Token for Yodeck v2 compat endpoints (/api/v2/...).
API_TOKEN = (os.environ.get("ONDECK_API_TOKEN") or os.environ.get("SIGNAGE_API_TOKEN") or "").strip()
_req_tok_env = os.environ.get("ONDECK_REQUIRE_API_TOKEN") or os.environ.get("SIGNAGE_REQUIRE_API_TOKEN")
if _req_tok_env is not None and _req_tok_env.strip() != "":
    REQUIRE_API_TOKEN = _req_tok_env.strip().lower() in ("1", "true", "yes")
else:
    # Default fail-closed whenever auth is enabled or a token is configured.
    REQUIRE_API_TOKEN = bool(AUTH_ENABLED or API_TOKEN)

# Optional per-screen device token requirement on /api/player/{id}/* endpoints.
REQUIRE_PLAYER_TOKEN = (os.environ.get("ONDECK_REQUIRE_PLAYER_TOKEN") or "false").strip().lower() in ("1", "true", "yes")

# Maximum media upload size (default 500 MiB).
MAX_UPLOAD_BYTES = max(1024 * 1024, _parse_int(os.environ.get("ONDECK_MAX_UPLOAD_BYTES"), 500 * 1024 * 1024))

# Heartbeat threshold (seconds) to consider a screen online.
ONLINE_TIMEOUT_SEC = max(15, _parse_int(os.environ.get("ONDECK_ONLINE_TIMEOUT_SEC") or os.environ.get("SIGNAGE_ONLINE_TIMEOUT_SEC"), 90))

# Trusted reverse proxies (CIDRs/IPs allowed to supply X-Forwarded-For / X-Forwarded-Host).
TRUSTED_PROXIES = _parse_networks(_parse_csv(os.environ.get("ONDECK_TRUSTED_PROXIES", ""), ""))

# Fleet control via optional SSH jump box (admin-only UI actions).
ORG_NAME = (os.environ.get("ONDECK_ORG_NAME") or "Digital Signage").strip()
PUBLIC_URL = (os.environ.get("ONDECK_PUBLIC_URL") or "http://localhost:8080").strip().rstrip("/")
JUMP_HOST = (os.environ.get("ONDECK_JUMP_HOST") or "").strip()
SSH_KEY_PATH = (os.environ.get("ONDECK_SSH_KEY_PATH") or "/etc/ondeck/ssh/id_rsa").strip()
SSH_KNOWN_HOSTS = (os.environ.get("ONDECK_SSH_KNOWN_HOSTS") or "").strip()
ALLOW_PASSWORD_FALLBACK = (os.environ.get("ONDECK_ALLOW_PASSWORD_FALLBACK") or "false").strip().lower() in ("1", "true", "yes")
FLEET_SSH_TIMEOUT_SEC = max(10, _parse_int(os.environ.get("ONDECK_FLEET_SSH_TIMEOUT_SEC"), 90))

# New Raspberry Pi SD card provisioning bundle defaults.
PROVISION_DIR = BASE_DIR / "provisioner"
DEFAULT_WIFI_SSID = (os.environ.get("ONDECK_DEFAULT_WIFI_SSID") or "").strip()
WIFI_PSK = (os.environ.get("ONDECK_WIFI_PSK") or "").strip()
ADMIN_SSH_PUBKEY = (
    os.environ.get("ONDECK_ADMIN_SSH_PUBKEY")
    or os.environ.get("ONDECK_LIBRENMS_SSH_PUBKEY")
    or ""
).strip()
LIBRENMS_SSH_PUBKEY = ADMIN_SSH_PUBKEY  # Backward-compatible alias
SNMP_COMMUNITY = (os.environ.get("ONDECK_SNMP_COMMUNITY") or "").strip()
SNMP_ALLOW_CIDR = (os.environ.get("ONDECK_SNMP_ALLOW_CIDR") or "default").strip()

AD_DOMAIN = (os.environ.get("AD_DOMAIN") or "").strip()
AD_SERVERS = _parse_csv(os.environ.get("AD_SERVERS", ""), "")
AD_BASE_DN = (os.environ.get("AD_BASE_DN") or "").strip()
AD_CA_FILE = (os.environ.get("AD_CA_FILE") or "/etc/ondeck/ad-ca.pem").strip()
AD_MIS_GROUPS = _parse_csv(os.environ.get("AD_MIS_GROUPS", ""), "MIS")
AD_MARKETING_GROUPS = _parse_csv(os.environ.get("AD_MARKETING_GROUPS", ""), "Marketing")

SESSION_COOKIE_NAME = "ondeck_session"
SESSION_TTL_SECONDS = max(60, _parse_int(os.environ.get("ONDECK_SESSION_TTL_SECONDS"), 86400))
_env_session_secret = (os.environ.get("ONDECK_SESSION_SECRET") or "").strip()
if _env_session_secret:
    SESSION_SECRET = _env_session_secret
else:
    SESSION_SECRET = secrets.token_hex(32)
    logger.warning("ONDECK_SESSION_SECRET is not set; using ephemeral random key (sessions reset on restart).")


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    (MEDIA_DIR / "videos").mkdir(parents=True, exist_ok=True)
    (MEDIA_DIR / "images").mkdir(parents=True, exist_ok=True)
