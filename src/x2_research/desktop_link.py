"""Short-lived, opt-in search requests to a paired desktop. No inbound PC listener."""
import os
import secrets
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic
from typing import Literal

from pydantic import Field, field_validator

from .schemas import Model

Service = Literal["searxng", "vane"]
MARKER = "paired-desktop"
enabled = ContextVar("x2_desktop_opt_in", default=False)


@contextmanager
def access(allowed):
    token = enabled.set(allowed)
    try:
        yield
    finally:
        enabled.reset(token)


def scoped(action):
    """Capture only the visitor's opt-in, never the Streamlit session or credentials."""
    allowed = enabled.get()

    def run(*args):
        with access(allowed):
            return action(*args)
    return run


def configured():
    return os.getenv("X2_STREAMLIT_LIVE_ONLY") == "1" and len(os.getenv("X2_PC_SEARCH_PUBLIC", "")) == 64


def verify_device(public_hex, challenge, signature):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex))
        public.verify(bytes.fromhex(signature), ("engine-c-desktop-v1:" + challenge).encode("ascii"))
    except (InvalidSignature, ValueError, TypeError):
        return False
    return True


class Query(Model):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    service: Service
    query: str = Field(min_length=1, max_length=400)
    limit: int = Field(ge=1, le=20)
    days: Literal[7, 30, 90] | None = None

    @field_validator("query")
    @classmethod
    def plain_search(cls, q):
        import re
        # Only public keyword search. No direct URL reading, commands or file references.
        if not q.strip() or re.search(r"[\x00-\x1f\\/@]|(?:localhost|\.local\b|\.internal\b|\b\d{1,3}(?:\.\d{1,3}){3}\b)", q, re.I):
            raise ValueError("Not a plain search query")
        return q


class Hit(Model):
    url: str = Field(max_length=2048, pattern="^https?://")
    title: str = Field(max_length=250)
    content: str = Field(max_length=550)


class Reply(Model):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    hits: list[Hit] = Field(max_length=20)
    ok: bool


class Packet(Model):
    services: list[Service] = Field(max_length=2)
    replies: list[Reply] = Field(default_factory=list, max_length=4)


@dataclass
class Pending:
    item: Query
    ready: Event = field(default_factory=Event)
    result: Reply | None = None


class Link:
    def __init__(self):
        self.lock = Lock()
        self.pending = {}
        self.seen = 0
        self.services = set()
        self.recent = {"searxng": deque(), "vane": deque()}

    def online(self):
        with self.lock:
            return self.services.copy() if monotonic() - self.seen < 34 else set()

    def receive(self, packet):
        with self.lock:
            self.seen = monotonic()
            self.services = set(packet.services)
            for reply in packet.replies:
                work = self.pending.get(reply.id)
                if work and not work.ready.is_set():
                    work.result = reply
                    work.ready.set()

    def tasks(self):
        with self.lock:
            return [work.item.model_dump() for work in self.pending.values() if not work.ready.is_set()]

    def request(self, service, text, limit, days, *, timeout=None):
        from .core.http import ProviderError
        failure = ProviderError(service, "network_error", "Desktop search unavailable.")
        try:
            item = Query(id=secrets.token_hex(16), service=service, query=text, limit=limit, days=days)
        except ValueError:
            raise failure from None
        work = Pending(item)
        now = monotonic()
        with self.lock:
            recent = self.recent[service]
            while recent and now - recent[0] > 60:
                recent.popleft()
            if (now-self.seen >= 34 or service not in self.services or len(self.pending) >= 6
                    or len(recent) >= (4 if service == "vane" else 24)):
                raise failure
            recent.append(now)
            self.pending[item.id] = work
        try:
            work.ready.wait(timeout if timeout is not None else (65 if service == "vane" else 14))
            if not work.result or not work.result.ok:
                raise failure
            return [h.model_dump() for h in work.result.hits[:limit]]
        finally:
            with self.lock:
                self.pending.pop(item.id, None)


# Shared by Streamlit's UI sessions and the backend's thread pool in this process.
link = Link()
