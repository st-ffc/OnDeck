"""Strict allowlist HTML, inline CSS, and URL sanitizers for OnDeck (stdlib only)."""

from html import escape as html_escape
from html.parser import HTMLParser
import re
from typing import Dict, List, Optional, Set
from urllib.parse import urlparse

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

_DANGEROUS_DROP_TAGS: Set[str] = {
    "script", "style", "iframe", "svg", "math", "object", "embed",
    "template", "form", "input", "button", "textarea", "select", "option",
    "meta", "link", "base", "noscript", "title", "head", "applet", "frame",
    "frameset", "audio", "video", "source", "track", "canvas", "portal",
}

_ALLOWED_TAGS: Set[str] = {
    "b", "strong", "i", "em", "u", "s", "strike", "del", "br", "p", "div",
    "span", "font", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "table", "thead", "tbody", "tfoot", "tr", "td", "th", "sub", "sup",
    "hr", "a",
}

_VOID_TAGS: Set[str] = {"br", "hr"}

_ALLOWED_GLOBAL_ATTRS: Set[str] = {"style", "dir", "lang", "title"}
_ALLOWED_TAG_ATTRS: Dict[str, Set[str]] = {
    "a": {"href", "target", "rel"},
    "font": {"color", "face", "size"},
    "td": {"colspan", "rowspan", "align", "valign"},
    "th": {"colspan", "rowspan", "align", "valign"},
    "table": {"border", "cellpadding", "cellspacing", "align"},
}

_ALLOWED_CSS_PROPS: Set[str] = {
    "font-family", "font-size", "font-weight", "font-style", "text-decoration",
    "color", "background-color", "line-height", "letter-spacing", "text-align",
    "direction", "text-shadow", "border", "border-top", "border-right",
    "border-bottom", "border-left", "border-color", "border-style", "border-width",
    "border-radius", "padding", "padding-top", "padding-right", "padding-bottom",
    "padding-left", "margin", "margin-top", "margin-right", "margin-bottom",
    "margin-left", "opacity", "pointer-events", "height", "width", "min-height",
    "max-width", "vertical-align", "white-space", "word-break", "overflow-wrap",
}

_UNSAFE_CSS_VALUE_RE = re.compile(
    r"(url\s*\(|expression\s*\(|@import|javascript:|vbscript:|data:|behavior\s*:|-moz-binding|[{}\\])",
    re.IGNORECASE,
)


def validate_http_url(url: Optional[str], allow_empty: bool = False) -> str:
    """Validate that url is strictly http:// or https:// with a netloc and no control chars."""
    raw = str(url if url is not None else "").strip()
    if not raw:
        if allow_empty:
            return ""
        raise ValueError("URL is required")
    if _CONTROL_CHAR_RE.search(raw):
        raise ValueError("URL contains invalid control characters")
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://")
    return raw


def sanitize_inline_css(raw: Optional[str]) -> str:
    """Sanitize inline CSS declarations against an explicit property allowlist."""
    if not raw or not isinstance(raw, str):
        return ""
    if "{" in raw or "}" in raw:
        # Never permit selector/rule blocks (prevents unscoped <style> takeover)
        return ""
    out: List[str] = []
    for pair in raw.split(";"):
        if ":" not in pair:
            continue
        key, val = pair.split(":", 1)
        k = key.strip().lower()
        v = _CONTROL_CHAR_RE.sub("", val).strip()
        if not k or not v:
            continue
        if k not in _ALLOWED_CSS_PROPS:
            continue
        if _UNSAFE_CSS_VALUE_RE.search(v):
            continue
        if '"' in v and k != "font-family":
            continue
        out.append(f"{k}: {v}")
    return ("; ".join(out) + ";") if out else ""


class _AllowlistHTMLSanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: List[str] = []
        self._drop_stack: List[str] = []
        self._open_tags: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = (tag or "").lower()
        if self._drop_stack:
            if t in _DANGEROUS_DROP_TAGS:
                self._drop_stack.append(t)
            return
        if t in _DANGEROUS_DROP_TAGS:
            self._drop_stack.append(t)
            return
        if t not in _ALLOWED_TAGS:
            return

        allowed_attrs = _ALLOWED_GLOBAL_ATTRS | _ALLOWED_TAG_ATTRS.get(t, set())
        clean_attrs: List[str] = []
        seen_rel = False
        has_blank = False
        for k_raw, v_raw in attrs or []:
            k = (k_raw or "").lower()
            if k not in allowed_attrs or k.startswith("on"):
                continue
            v = "" if v_raw is None else str(v_raw)
            if k == "style":
                sc = sanitize_inline_css(v)
                if not sc:
                    continue
                v = sc
            elif k == "href":
                try:
                    v = validate_http_url(v, allow_empty=False)
                except ValueError:
                    continue
            elif k == "target":
                if v not in ("_blank", "_self"):
                    continue
                if v == "_blank":
                    has_blank = True
            elif k == "rel":
                v = "noopener noreferrer"
                seen_rel = True
            elif k in ("colspan", "rowspan"):
                if not v.isdigit():
                    continue
            elif k == "color":
                if _UNSAFE_CSS_VALUE_RE.search(v) or _CONTROL_CHAR_RE.search(v):
                    continue
            elif k in ("face", "size", "align", "valign", "dir", "lang", "title", "border", "cellpadding", "cellspacing"):
                if _CONTROL_CHAR_RE.search(v):
                    continue
            clean_attrs.append(f' {k}="{html_escape(v, quote=True)}"')

        if t == "a" and has_blank and not seen_rel:
            clean_attrs.append(' rel="noopener noreferrer"')

        self._parts.append(f"<{t}{''.join(clean_attrs)}>")
        if t not in _VOID_TAGS:
            self._open_tags.append(t)

    def handle_startendtag(self, tag: str, attrs) -> None:
        t = (tag or "").lower()
        if t in _DANGEROUS_DROP_TAGS:
            return
        self.handle_starttag(t, attrs)
        if t not in _VOID_TAGS and self._open_tags and self._open_tags[-1] == t:
            self._open_tags.pop()
            self._parts.append(f"</{t}>")

    def handle_endtag(self, tag: str) -> None:
        t = (tag or "").lower()
        if self._drop_stack:
            if t in self._drop_stack:
                while self._drop_stack:
                    popped = self._drop_stack.pop()
                    if popped == t:
                        break
            return
        if t not in _ALLOWED_TAGS or t in _VOID_TAGS:
            return
        if t in self._open_tags:
            while self._open_tags:
                popped = self._open_tags.pop()
                self._parts.append(f"</{popped}>")
                if popped == t:
                    break

    def handle_data(self, data: str) -> None:
        if self._drop_stack:
            return
        self._parts.append(html_escape(data, quote=False))

    def get_html(self) -> str:
        while self._open_tags:
            self._parts.append(f"</{self._open_tags.pop()}>")
        return "".join(self._parts)


def sanitize_html(raw: Optional[str]) -> str:
    """Return strictly allowlisted safe HTML."""
    if not raw or not isinstance(raw, str):
        return ""
    parser = _AllowlistHTMLSanitizer()
    parser.feed(raw)
    parser.close()
    return parser.get_html()


def sanitize_region(reg: dict) -> dict:
    """Sanitize html, css, and url fields on a layout region dict."""
    if not isinstance(reg, dict):
        raise ValueError("Region must be an object")
    out = dict(reg)
    kind = str(out.get("kind") or "").strip().lower()
    if kind == "url":
        out["url"] = validate_http_url(out.get("url"), allow_empty=False)
    elif "url" in out and out["url"]:
        out["url"] = validate_http_url(out["url"], allow_empty=True)
    if "html" in out and out["html"] is not None:
        out["html"] = sanitize_html(str(out["html"]))
    if "css" in out and out["css"] is not None:
        out["css"] = sanitize_inline_css(str(out["css"]))
    return out
