import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import NAMESPACE_URL, uuid5

TRACKERS = {"srsltid", "fbclid", "gclid", "dclid", "msclkid", "igshid", "mc_cid", "mc_eid", "si"}
SENSITIVE_QUERY = {"key", "api_key", "apikey", "access_token", "authorization", "token", "signature", "x-amz-signature"}


def normalize_url(value):
    if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 for c in value):
        return None
    try:
        parts = urlsplit(value.strip())
        host = parts.hostname
        if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
            return None
        if any(c.isspace() for c in host):
            return None
        port = parts.port
        host = host.rstrip(".").lower().encode("idna").decode("ascii")
    except (ValueError, UnicodeError):
        return None
    if ":" in host:
        host = f"[{host}]"
    if port and (parts.scheme, port) not in (("https", 443), ("http", 80)):
        host = f"{host}:{port}"
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
              if not k.lower().startswith("utm_") and k.lower() not in TRACKERS | SENSITIVE_QUERY]
    return urlunsplit((parts.scheme, host, parts.path.rstrip("/") or "/", urlencode(params), ""))


def domain(url):
    return (urlsplit(url).hostname or "").removeprefix("www.") if url else ""


def unique(values):
    return list(dict.fromkeys(v for v in values if v))


def name_key(name):
    key = unicodedata.normalize("NFKC", name).casefold()
    key = re.sub(r"\b(inc|llc|ltd|gmbh|corp|co)\b|株式会社", "", key)
    return re.sub(r"[^\w]|_", "", key)


def stable_id(value):
    return uuid5(NAMESPACE_URL, value)


def parse_date(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
