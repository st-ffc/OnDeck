"""Active Directory (LDAPS) authentication, session tokens, rate limiting, and RBAC for OnDeck."""

import base64
from collections import defaultdict
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import ssl
import threading
import time
from typing import Optional
from urllib.parse import urlparse

import ldap3
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import parse_dn
from fastapi import Depends, HTTPException, Request, Response, status

from . import config, db

logger = logging.getLogger("ondeck.auth")

# Login rate limiting (sliding window in seconds)
LOGIN_WINDOW_SECONDS = 300
MAX_FAILURES_PER_USER_IP = 8
MAX_FAILURES_PER_IP = 20
_RATE_MAP_MAX = 10000

_rate_lock = threading.Lock()
_failures_by_ip: dict[str, list[float]] = defaultdict(list)
_failures_by_user_ip: dict[tuple[str, str], list[float]] = defaultdict(list)

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def normalize_login_username(username: str) -> str:
    clean = (username or "").strip().lower()
    if "\\" in clean:
        clean = clean.split("\\", 1)[1]
    elif "@" in clean:
        clean = clean.split("@", 1)[0]
    return clean.strip()


def _is_trusted_proxy(host: str) -> bool:
    if not host or not config.TRUSTED_PROXIES:
        return False
    try:
        ip_obj = ipaddress.ip_address(host.strip())
    except ValueError:
        return False
    return any(ip_obj in net for net in config.TRUSTED_PROXIES)


def get_client_ip(request: Request) -> str:
    peer = str(request.client.host).strip() if (request.client and request.client.host) else ""
    if peer and _is_trusted_proxy(peer):
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            # Parse right-to-left: return the first untrusted hop
            hops = [h.strip() for h in xff.split(",") if h.strip()]
            for hop in reversed(hops):
                if not _is_trusted_proxy(hop):
                    return hop
            if hops:
                return hops[0]
    return peer or "unknown"


def _prune(events: list[float], now: float) -> list[float]:
    cutoff = now - LOGIN_WINDOW_SECONDS
    return [ts for ts in events if ts > cutoff]


def _prune_map(d: dict, now: float) -> None:
    stale = []
    for k, evs in d.items():
        kept = _prune(evs, now)
        if kept:
            d[k] = kept
        else:
            stale.append(k)
    for k in stale:
        d.pop(k, None)


def check_login_rate_limit(client_ip: str, username: str) -> None:
    ip = (client_ip or "unknown").strip() or "unknown"
    uname = normalize_login_username(username)
    now = time.monotonic()
    with _rate_lock:
        # Always prune expired entries before enforcing map caps (prevents permanent lockout DoS)
        if ip not in _failures_by_ip and len(_failures_by_ip) >= _RATE_MAP_MAX:
            _prune_map(_failures_by_ip, now)
        if uname and (ip, uname) not in _failures_by_user_ip and len(_failures_by_user_ip) >= _RATE_MAP_MAX:
            _prune_map(_failures_by_user_ip, now)

        ip_events = _prune(_failures_by_ip.get(ip, []), now)
        if ip_events:
            _failures_by_ip[ip] = ip_events
        else:
            _failures_by_ip.pop(ip, None)

        u_key = (ip, uname)
        u_events = _prune(_failures_by_user_ip.get(u_key, []), now) if uname else []
        if uname:
            if u_events:
                _failures_by_user_ip[u_key] = u_events
            else:
                _failures_by_user_ip.pop(u_key, None)

        # If still at hard capacity, evict the oldest entry rather than locking out everyone
        if len(_failures_by_ip) >= _RATE_MAP_MAX and ip not in _failures_by_ip:
            oldest_k = min(_failures_by_ip, key=lambda k: _failures_by_ip[k][-1])
            _failures_by_ip.pop(oldest_k, None)

        if len(u_events) >= MAX_FAILURES_PER_USER_IP or len(ip_events) >= MAX_FAILURES_PER_IP:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait 5 minutes and try again.",
            )


def record_login_failure(client_ip: str, username: str) -> None:
    ip = (client_ip or "unknown").strip() or "unknown"
    uname = normalize_login_username(username)
    now = time.monotonic()
    with _rate_lock:
        if ip not in _failures_by_ip and len(_failures_by_ip) >= _RATE_MAP_MAX:
            _prune_map(_failures_by_ip, now)
        if ip not in _failures_by_ip and len(_failures_by_ip) >= _RATE_MAP_MAX:
            oldest_k = min(_failures_by_ip, key=lambda k: _failures_by_ip[k][-1])
            _failures_by_ip.pop(oldest_k, None)
        _failures_by_ip[ip] = _prune(_failures_by_ip.get(ip, []), now) + [now]

        if uname:
            u_key = (ip, uname)
            if u_key not in _failures_by_user_ip and len(_failures_by_user_ip) >= _RATE_MAP_MAX:
                _prune_map(_failures_by_user_ip, now)
            if u_key not in _failures_by_user_ip and len(_failures_by_user_ip) >= _RATE_MAP_MAX:
                oldest_k = min(_failures_by_user_ip, key=lambda k: _failures_by_user_ip[k][-1])
                _failures_by_user_ip.pop(oldest_k, None)
            _failures_by_user_ip[u_key] = _prune(_failures_by_user_ip.get(u_key, []), now) + [now]


def clear_login_failures(client_ip: str, username: str) -> None:
    ip = (client_ip or "unknown").strip() or "unknown"
    uname = normalize_login_username(username)
    with _rate_lock:
        if uname:
            _failures_by_user_ip.pop((ip, uname), None)


def clear_rate_limit_state() -> None:
    with _rate_lock:
        _failures_by_ip.clear()
        _failures_by_user_ip.clear()


def permissions_for_role(role: str) -> dict[str, bool]:
    is_mis = role == "mis"
    return {
        "can_manage_content": role in ("mis", "marketing"),
        "can_manage_schedules": role in ("mis", "marketing"),
        "can_assign_screen_content": role in ("mis", "marketing"),
        "can_push": role in ("mis", "marketing"),
        "can_manage_screens": is_mis,
        "can_manage_groups": is_mis,
        "can_manage_alerts": is_mis,
    }


def format_actor(user: dict) -> str:
    uname = (user.get("username") or "").strip()
    dname = (user.get("display_name") or "").strip()
    if dname and uname and dname.lower() != uname.lower():
        return f"{dname} ({uname})"
    return dname or uname or "Unknown User"


def _sign_payload(payload_b64: str) -> str:
    sig = hmac.new(
        f"ondeck-session-hmac:{config.SESSION_SECRET}".encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")


def create_session_token(user_dict: dict, ttl_seconds: Optional[int] = None) -> str:
    ttl = int(ttl_seconds if ttl_seconds is not None else config.SESSION_TTL_SECONDS)
    role = str(user_dict.get("role") or "")
    payload = {
        "jti": secrets.token_hex(12),
        "u": str(user_dict.get("username") or "").strip().lower(),
        "n": str(user_dict.get("display_name") or user_dict.get("username") or "").strip(),
        "e": str(user_dict.get("email") or "").strip().lower(),
        "r": role,
        "g": list(user_dict.get("groups") or []),
        "exp": int(time.time()) + max(1, ttl),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"{b64}.{_sign_payload(b64)}"


def _is_jti_revoked(jti: str) -> bool:
    if not jti:
        return False
    try:
        conn = db.get_conn()
        try:
            row = conn.execute("SELECT 1 FROM revoked_sessions WHERE jti = ?", (jti,)).fetchone()
            return row is not None
        finally:
            conn.close()
    except Exception:
        return False


def revoke_session_token(token: Optional[str]) -> None:
    if not token or "." not in token:
        return
    try:
        b64, sig = token.split(".", 1)
        if not hmac.compare_digest(sig, _sign_payload(b64)):
            return
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        jti = str(data.get("jti") or "").strip()
        exp = int(data.get("exp") or 0)
        if not jti or exp <= 0:
            return
        now_ts = int(time.time())
        conn = db.get_conn()
        try:
            conn.execute("DELETE FROM revoked_sessions WHERE exp < ?", (now_ts,))
            conn.execute(
                "INSERT OR REPLACE INTO revoked_sessions (jti, exp) VALUES (?, ?)",
                (jti, exp),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("Failed to revoke session token: %s", exc)


def verify_session_token(token: str) -> Optional[dict]:
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected = _sign_payload(b64)
        if not hmac.compare_digest(sig, expected):
            return None
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(data.get("exp") or 0) < int(time.time()):
            return None
        role = str(data.get("r") or "")
        if role not in ("mis", "marketing"):
            return None
        jti = str(data.get("jti") or "").strip()
        if jti and _is_jti_revoked(jti):
            return None
        return {
            "username": str(data.get("u") or ""),
            "display_name": str(data.get("n") or data.get("u") or ""),
            "email": str(data.get("e") or ""),
            "role": role,
            "groups": list(data.get("g") or []),
            "permissions": permissions_for_role(role),
        }
    except Exception:
        return None


def _dn_matches_group(dn_str: str, expected_group: str) -> bool:
    """Match either a full group DN (when '=' present) or leaf CN RDN."""
    exp = (expected_group or "").strip().lower()
    if not exp:
        return False
    if "=" in exp:
        return (dn_str or "").strip().lower() == exp
    try:
        rdns = parse_dn(dn_str)
        if not rdns:
            return False
        attr_type, attr_val, _sep = rdns[0]
        return attr_type.strip().lower() == "cn" and attr_val.strip().lower() == exp
    except Exception:
        first_rdn = (dn_str or "").split(",", 1)[0].strip().lower()
        return first_rdn == f"cn={exp}"


def _entry_attr(entry, name: str) -> str:
    val = getattr(entry, name, None)
    return str(val.value).strip() if val and val.value else ""


def _user_in_nested_group(conn: ldap3.Connection, user_dn: str, group_name: str) -> bool:
    if not user_dn or not group_name:
        return False
    try:
        safe_dn = escape_filter_chars(user_dn)
        safe_group = escape_filter_chars(group_name)
        if "=" in group_name:
            filt = f"(&(objectClass=group)(distinguishedName={safe_group})(member:1.2.840.113556.1.4.1941:={safe_dn}))"
        else:
            filt = f"(&(objectClass=group)(cn={safe_group})(member:1.2.840.113556.1.4.1941:={safe_dn}))"
        conn.search(
            search_base=config.AD_BASE_DN,
            search_filter=filt,
            search_scope=ldap3.SUBTREE,
            attributes=["cn"],
        )
        return bool(conn.entries)
    except Exception as e:
        logger.warning(f"Nested AD group check failed for group '{group_name}': {e}")
        return False


def authenticate_ad(username: str, password: str) -> dict:
    clean = (username or "").strip()
    if not clean or not password:
        raise HTTPException(status_code=400, detail="Username and password are required")

    if not config.AD_DOMAIN or not config.AD_SERVERS or not config.AD_BASE_DN:
        raise HTTPException(
            status_code=503,
            detail="Active Directory is not configured. Set AD_DOMAIN, AD_SERVERS, and AD_BASE_DN (or set ONDECK_AUTH_ENABLED=false).",
        )

    is_upn_input = "@" in clean
    if is_upn_input:
        local_part, domain_part = clean.rsplit("@", 1)
        sam = local_part.strip().lower()
        if not sam or domain_part.strip().lower() != config.AD_DOMAIN.strip().lower():
            raise HTTPException(status_code=401, detail="Invalid Active Directory username or password")
        bind_principal = f"{sam}@{config.AD_DOMAIN}"
    else:
        sam = normalize_login_username(clean)
        if not sam:
            raise HTTPException(status_code=400, detail="Username and password are required")
        bind_principal = f"{sam}@{config.AD_DOMAIN}"

    tls_kwargs: dict = {"validate": ssl.CERT_REQUIRED, "version": ssl.PROTOCOL_TLS_CLIENT}
    if config.AD_CA_FILE:
        if os.path.exists(config.AD_CA_FILE):
            tls_kwargs["ca_certs_file"] = config.AD_CA_FILE
        else:
            logger.warning("AD_CA_FILE '%s' does not exist; falling back to system CA bundle", config.AD_CA_FILE)
    tls_cfg = ldap3.Tls(**tls_kwargs)

    active_conn: Optional[ldap3.Connection] = None
    for dc_host in config.AD_SERVERS:
        conn: Optional[ldap3.Connection] = None
        try:
            server = ldap3.Server(
                dc_host,
                port=636,
                use_ssl=True,
                tls=tls_cfg,
                get_info=ldap3.NONE,
                connect_timeout=4,
            )
            conn = ldap3.Connection(
                server,
                user=bind_principal,
                password=password,
                authentication=ldap3.SIMPLE,
                auto_bind=False,
                receive_timeout=5,
            )
            if conn.bind():
                active_conn = conn
                logger.info(f"AD LDAPS bind succeeded for '{sam}' via {dc_host}")
                break
            res_code = conn.result.get("result")
            res_msg = str(conn.result.get("message") or "")
            res_desc = str(conn.result.get("description") or "")
            if res_code == 49 or "52e" in res_msg.lower() or "invalidcredentials" in res_desc.lower():
                logger.warning(f"AD rejected credentials for '{sam}' via {dc_host}")
                raise HTTPException(status_code=401, detail="Invalid Active Directory username or password")
            logger.warning(f"AD bind failed on {dc_host}: {res_desc} {res_msg}")
        except ldap3.core.exceptions.LDAPInvalidCredentialsResult:
            logger.warning(f"AD rejected credentials for '{sam}' via {dc_host}")
            raise HTTPException(status_code=401, detail="Invalid Active Directory username or password")
        except HTTPException:
            raise
        except Exception as e:
            logger.warning(f"LDAPS connection to {dc_host} failed: {e}")
        finally:
            if conn is not None and conn is not active_conn:
                try:
                    conn.unbind()
                except Exception:
                    pass

    if active_conn is None:
        raise HTTPException(
            status_code=503,
            detail="Unable to reach Active Directory servers. Please try again shortly.",
        )

    try:
        search_attrs = [
            "sAMAccountName",
            "displayName",
            "givenName",
            "sn",
            "mail",
            "memberOf",
            "distinguishedName",
        ]
        safe_sam = escape_filter_chars(sam)
        safe_upn = escape_filter_chars(bind_principal)
        sam_filter = f"(&(objectClass=user)(sAMAccountName={safe_sam}))"
        upn_filter = f"(&(objectClass=user)(userPrincipalName={safe_upn}))"
        # Do NOT cross-attribute fallback from a UPN lookup miss to sAMAccountName (prevents account confusion)
        primary_filter = upn_filter if is_upn_input else sam_filter

        active_conn.search(
            search_base=config.AD_BASE_DN,
            search_filter=primary_filter,
            search_scope=ldap3.SUBTREE,
            attributes=search_attrs,
        )
        if not active_conn.entries and not is_upn_input:
            active_conn.search(
                search_base=config.AD_BASE_DN,
                search_filter=upn_filter,
                search_scope=ldap3.SUBTREE,
                attributes=search_attrs,
            )

        if not active_conn.entries:
            raise HTTPException(status_code=401, detail="User authenticated but directory record was not found")

        entry = active_conn.entries[0]
        actual_sam = (_entry_attr(entry, "sAMAccountName") or sam).lower()
        display_name = _entry_attr(entry, "displayName")
        if not display_name:
            given = _entry_attr(entry, "givenName")
            sn = _entry_attr(entry, "sn")
            display_name = f"{given} {sn}".strip() or actual_sam
        email = _entry_attr(entry, "mail").lower()
        user_dn = _entry_attr(entry, "distinguishedName") or str(getattr(entry, "entry_dn", "") or "")

        member_of_attr = getattr(entry, "memberOf", None)
        member_of = [str(dn) for dn in member_of_attr.values] if member_of_attr and member_of_attr.values else []

        matched_mis: list[str] = []
        matched_marketing: list[str] = []

        for g in config.AD_MIS_GROUPS:
            if any(_dn_matches_group(dn, g) for dn in member_of):
                matched_mis.append(g)
        for g in config.AD_MARKETING_GROUPS:
            if any(_dn_matches_group(dn, g) for dn in member_of):
                matched_marketing.append(g)

        if not matched_mis and user_dn:
            for g in config.AD_MIS_GROUPS:
                if _user_in_nested_group(active_conn, user_dn, g):
                    matched_mis.append(g)
                    break

        if not matched_mis and not matched_marketing and user_dn:
            for g in config.AD_MARKETING_GROUPS:
                if _user_in_nested_group(active_conn, user_dn, g):
                    matched_marketing.append(g)
                    break

        if matched_mis:
            role = "mis"
            matched_groups = matched_mis + [g for g in matched_marketing if g not in matched_mis]
        elif matched_marketing:
            role = "marketing"
            matched_groups = matched_marketing
        else:
            logger.warning(f"AD access denied for '{actual_sam}': not in authorized groups")
            raise HTTPException(
                status_code=403,
                detail="Access denied: Account is not a member of an authorized Active Directory group.",
            )

        logger.info(f"AD login authorized for '{actual_sam}' role={role} groups={matched_groups}")
        return {
            "username": actual_sam,
            "display_name": display_name,
            "email": email,
            "role": role,
            "groups": matched_groups,
            "permissions": permissions_for_role(role),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error reading AD attributes for '{sam}': {e}")
        raise HTTPException(status_code=500, detail="Failed to read Active Directory profile")
    finally:
        try:
            active_conn.unbind()
        except Exception:
            pass


def _extract_token(request: Request) -> tuple[Optional[str], bool]:
    """Return (token, used_cookie)."""
    cookie_tok = request.cookies.get(config.SESSION_COOKIE_NAME)
    if cookie_tok:
        return cookie_tok, True
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip(), False
    return None, False


def _effective_port(scheme: str, port: Optional[int]) -> int:
    if port is not None:
        return int(port)
    return 443 if scheme == "https" else 80


def _check_same_origin_csrf(request: Request, used_cookie: bool = True) -> None:
    if not used_cookie or request.method.upper() not in _MUTATING_METHODS:
        return

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
        logger.warning("CSRF blocked %s %s sec-fetch-site=%s", request.method, request.url.path, sec_fetch_site)
        raise HTTPException(status_code=403, detail="Cross-origin request blocked")

    origin = (request.headers.get("origin") or "").strip()
    referer = (request.headers.get("referer") or "").strip()
    source = origin or referer
    if not source:
        return

    peer = str(request.client.host).strip() if (request.client and request.client.host) else ""
    trust_fwd = _is_trusted_proxy(peer)

    expected_host = (request.headers.get("host") or "").strip().lower()
    if trust_fwd:
        xfh = (request.headers.get("x-forwarded-host") or "").strip().lower()
        if xfh:
            expected_host = xfh.split(",", 1)[0].strip()
    if not expected_host:
        return

    expected_scheme = (request.url.scheme or "http").lower()
    if trust_fwd:
        xfp = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
        if xfp in ("http", "https"):
            expected_scheme = xfp

    parsed_exp = urlparse(f"{expected_scheme}://{expected_host}")
    parsed_src = urlparse(source)

    src_scheme = (parsed_src.scheme or "").lower()
    src_host = (parsed_src.hostname or "").lower()
    exp_host = (parsed_exp.hostname or "").lower()
    src_port = _effective_port(src_scheme, parsed_src.port)
    exp_port = _effective_port(expected_scheme, parsed_exp.port)

    exact_match = bool(src_host and src_scheme == expected_scheme and src_host == exp_host and src_port == exp_port)
    public_url_match = False
    if not exact_match and not trust_fwd and config.PUBLIC_URL and src_host and src_host == exp_host:
        parsed_pub = urlparse(config.PUBLIC_URL)
        pub_scheme = (parsed_pub.scheme or "").lower()
        pub_host = (parsed_pub.hostname or "").lower()
        pub_port = _effective_port(pub_scheme, parsed_pub.port)
        public_url_match = (
            pub_scheme in ("http", "https")
            and src_scheme == pub_scheme
            and src_host == pub_host
            and src_port == pub_port
        )

    if not exact_match and not public_url_match:
        logger.warning(f"CSRF blocked cross-origin {request.method} {request.url.path} origin={source} expected={expected_scheme}://{expected_host}")
        raise HTTPException(status_code=403, detail="Cross-origin request blocked")


def get_optional_user(request: Request) -> Optional[dict]:
    token, _ = _extract_token(request)
    if not token:
        return None
    return verify_session_token(token)


def require_auth(request: Request) -> dict:
    if not config.AUTH_ENABLED:
        return {
            "username": "local-admin",
            "display_name": "Admin",
            "email": "",
            "role": "mis",
            "groups": ["Admins"],
            "permissions": permissions_for_role("mis"),
        }
    token, used_cookie = _extract_token(request)
    user = verify_session_token(token) if token else None
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    _check_same_origin_csrf(request, used_cookie=used_cookie)
    return user


def require_content_editor(user: dict = Depends(require_auth)) -> dict:
    if user.get("role") not in ("mis", "marketing"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Content editor access required")
    return user


def require_mis(user: dict = Depends(require_auth)) -> dict:
    if user.get("role") != "mis":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required")
    return user


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
    is_https = request.url.scheme == "https" or fwd_proto == "https"
    response.set_cookie(
        key=config.SESSION_COOKIE_NAME,
        value=token,
        max_age=config.SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=config.SESSION_COOKIE_NAME, path="/")
