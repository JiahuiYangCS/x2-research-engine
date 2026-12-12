from .http import Budget, HTTP, ProviderError
from .llm import Gemini
from .search import Tavily
from ..providers.hunter import Hunter
from ..providers.youtube import YouTube
from ..schemas import JobError


class ResearchContext:
    def __init__(self, settings, collected_at, progress=None, history=None):
        self.settings = settings
        self.now = collected_at
        self.history = history
        self.progress = progress or (lambda message: None)
        self.errors = []
        self.stats = {}
        self.budget = Budget()
        self.http = HTTP(self.budget)
        self.tavily = Tavily(self.http, settings.keys["tavily"])
        self.gemini = Gemini(settings, self.budget)
        self.hunter = Hunter(self.http, settings.keys["hunter"])
        self.youtube = YouTube(self.http, settings.keys["youtube"], self.stats)
        self.items = []
        self.briefs = []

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
