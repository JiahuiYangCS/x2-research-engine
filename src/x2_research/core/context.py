from collections import Counter
from dataclasses import dataclass

from .http import Budget, HTTP, ProviderError
from .llm import Gemini
from .search import Tavily
from ..providers.hunter import Hunter
from ..providers.youtube import YouTube
from ..schemas import JobError


@dataclass(frozen=True)
class CandidateUpdate:
    key: str
    label: str
    outcome: str
    reason: str
    rank: int | None = None
    review_limit: int | None = None


class ResearchContext:
    def __init__(self, settings, collected_at, progress=None, history=None, candidates=None, trace=None):
        self.settings = settings
        self.now = collected_at
        self.history = history
        self.progress = progress or (lambda message: None)
        self.errors = []
        self.stats = {}
        self.budget = Budget(trace=trace)
        self.http = HTTP(self.budget)
        self.tavily = Tavily(self.http, settings.keys["tavily"])
        self.gemini = Gemini(settings, self.budget)
        self.hunter = Hunter(self.http, settings.keys["hunter"])
        self.youtube = YouTube(self.http, settings.keys["youtube"], self.stats)
        self.items = []
        self.content_queue = []
        self.briefs = []
        self.dealer_activity = []
        self.candidates = candidates
        self.candidate_outcomes = {}
        self.candidate_labels = {}

    def candidate(self, key, label, outcome, reason="", *, rank=None, review_limit=None):
        self.candidate_outcomes[key] = (outcome, reason)
        self.candidate_labels[key] = label[:180]
        if self.candidates is not None:
            self.candidates(CandidateUpdate(self.settings.redact(key), self.settings.redact(label[:180]),
                                            outcome, reason, rank, review_limit))

    def candidate_stats(self):
        if not self.candidate_outcomes:
            return {}
        states = Counter(outcome for outcome, _ in self.candidate_outcomes.values())
        reasons = Counter(reason for outcome, reason in self.candidate_outcomes.values()
                          if outcome in ("excluded", "pending", "unavailable") and reason)
        return {"candidate_states": dict(states), "candidate_reasons": dict(reasons)}

    def close(self):
        self.http.close()
        self.gemini.close()

    def problem(self, code, message, provider=None):
        error = JobError(code=code, message=message, provider=provider)
        if error not in self.errors:
            self.errors.append(error)

    def call(self, action, fallback=None):
        try:
            return action()
        except ProviderError as exc:
            detail = exc.detail
            self.problem(detail.code, detail.message, detail.provider)
            return fallback

    def available(self, provider, *, optional=False):
        if self.settings.keys.get(provider):
            return True
        if not optional:
            self.problem("missing_api_key", f"Configure the {provider} API key or explicitly enable Mock Mode.", provider)
        return False
