from time import monotonic
from threading import RLock

from ..schemas import ResearchTraceEntry


class ResearchTrace:
    def __init__(self, observer=None):
        self.started = monotonic()
        self.entries: list[ResearchTraceEntry] = []
        self.observer = observer
        self._lock = RLock()

    def add(self, action, *, provider=None, status="step"):
        with self._lock:
            entry = ResearchTraceEntry(
                sequence=len(self.entries) + 1, started_seconds=monotonic() - self.started,
                provider=provider, action=action, status=status,
            )
            self.entries.append(entry)
            if self.observer is not None:
                self.observer(entry)
            return entry

    def finish(self, entry, status, http_status=None):
        with self._lock:
            entry.status = status
            entry.http_status = http_status
            entry.finished_seconds = monotonic() - self.started
            if self.observer is not None:
                self.observer(entry)
