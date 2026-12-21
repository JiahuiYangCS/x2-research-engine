import re

from ..core.clean import normalize_url, unique

BASE = "https://api.hunter.io/v2"
ROLES = ("sales", "business", "wholesale", "partnerships", "info", "contact", "support", "office", "export")
EMAIL = re.compile(r"(?<![\w.+-])([a-z0-9_.+-]+@[a-z0-9.-]+\.[a-z]{2,})(?![\w.+-])", re.I)


def business_email(value, host):
    if not isinstance(value, str) or not EMAIL.fullmatch(value):
        return None
    email = value.lower()
    local, suffix = email.rsplit("@", 1)
    if local in ROLES and (suffix == host or suffix.endswith("." + host)):
        return email
    return None


def verifier_status(data):
    status = str(data.get("status") or data.get("result") or "").lower().replace("-", "_")
    if data.get("accept_all") is True or status in ("accept_all", "catch_all"):
        return "catch_all"
    return {
        "valid": "verified", "deliverable": "verified", "risky": "risky", "webmail": "risky",
        "invalid": "invalid", "undeliverable": "invalid", "disposable": "invalid",
        "blocked": "unknown",
    }.get(status, "unknown")


class Hunter:
    def __init__(self, http, key):
        self.http = http
        self.headers = {"X-API-KEY": key}

    def search(self, host):
        data = self.http.json("hunter", "GET", f"{BASE}/domain-search", headers=self.headers,
                              params={"domain": host, "type": "generic", "limit": 10}).get("data") or {}
        addresses = []
        for record in data.get("emails") or []:
            if not isinstance(record, dict):
                continue
            email = business_email(record.get("value"), host)
            if email:
                sources = unique(normalize_url(row.get("uri")) for row in record.get("sources", []) or []
                                 if isinstance(row, dict))
                if sources:
                    addresses.append((email, sources))
        return min(addresses, key=lambda item: ROLES.index(item[0].split("@")[0]), default=(None, []))

    def verify(self, email):
        data = self.http.json("hunter", "GET", f"{BASE}/email-verifier", headers=self.headers,
                              params={"email": email})
        return verifier_status(data.get("data") or {})
