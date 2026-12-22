"""Per-visitor API credentials. Never change the process environment for a visitor."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import uuid4

from pydantic import SecretStr

PROVIDERS = ("openai", "tavily", "exa", "deepseek", "gemini", "youtube", "hunter", "brave")
_active = ContextVar("x2_visitor_credentials", default=None)


@dataclass(frozen=True, repr=False)
class Credentials:
    _keys: dict[str, SecretStr] = field(default_factory=dict)
    revision: str = field(default_factory=lambda: uuid4().hex)

    def edited(self, name, raw=None):
        if name not in PROVIDERS:
            raise ValueError("Unsupported service")
        keys = dict(self._keys)
        if raw is None:
            keys.pop(name, None)
        else:
            raw = raw.strip()
            if not (8 <= len(raw) <= 512 and raw.isascii() and raw.isprintable() and
                    " " not in raw and "://" not in raw):
                raise ValueError("Unexpected key format")
            keys[name] = SecretStr(raw)
        return Credentials(keys)

    def get(self, name):
        return self._keys[name].get_secret_value() if name in self._keys else ""

    @property
    def names(self):
        return tuple(p for p in PROVIDERS if p in self._keys)


def current():
    return _active.get() or _empty


_empty = Credentials()


@contextmanager
def activate(keys):
    token = _active.set(keys)
    try:
        yield
    finally:
        _active.reset(token)


def bind(action):
    # Snapshot now. An in-flight task keeps its original account after a settings change.
    snapshot = current()

    def run(*args, **kwargs):
        with activate(snapshot):
            return action(*args, **kwargs)
    return run
