from collections import Counter, defaultdict
from dataclasses import dataclass

from .http import Budget, HTTP, ProviderError
from .llm import DeepSeek, Gemini
from .search import ExternalSearch, Tavily
from .clean import domain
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
        # All logged inputs and candidate labels go through the same credential redaction.
        notify = progress or (lambda message: None)
        self.progress = lambda message: notify(settings.redact(message))
        self.errors = []
        self.stats = {}
        self.budget = Budget(trace=trace)
        self.http = HTTP(self.budget)
        self.tavily = Tavily(self.http, settings.keys["tavily"])
        self.search_services = {"tavily": self.tavily, **{
            name: ExternalSearch(self.http, name, settings.keys[name])
            for name in ("exa", "searxng", "vane", "brave") if settings.keys.get(name)
        }}
        if not settings.keys.get("tavily"):
            self.search_services.pop("tavily", None)
        if settings.search_mode == "expanded" and settings.keys.get("openai"):
            from .openai_search import OpenAIWeb
            self.search_services["openai"] = OpenAIWeb(self.http, settings.keys["openai"])
        self.stats["search_mode"] = settings.search_mode
        self.search_sources = defaultdict(set)
        self.search_hits = Counter()
        self.failed_search_services = set()
        self.search_plan_logged = False
        self.searched = set()
        self.gemini = Gemini(settings, self.budget)
        self.text_provider = settings.text_provider
        self.text_model = DeepSeek(settings, self.http) if self.text_provider == "deepseek" else self.gemini
        self.hunter = Hunter(self.http, settings.keys["hunter"])
        self.youtube = YouTube(self.http, settings.keys["youtube"], self.stats)
        self.items = []
        self.sales_evidence = []
        self.content_queue = []
        self.briefs = []
        self.dealer_activity = []
        self.candidates = candidates
        self.candidate_outcomes = {}
        self.candidate_labels = {}

    def candidate(self, key, label, outcome, reason="", *, rank=None, review_limit=None):
        previous = self.candidate_outcomes.get(key)
        self.candidate_outcomes[key] = (outcome, reason)
        self.candidate_labels[key] = label[:180]
        if self.candidates is not None:
            self.candidates(CandidateUpdate(self.settings.redact(key), self.settings.redact(label[:180]),
                                            outcome, reason, rank, review_limit))
        if previous != (outcome, reason) and outcome not in ("found", "checking"):
            self.progress(f"Candidate decision: {outcome} | {reason} | {' '.join(label.split())[:180]} | {key}")

    def candidate_stats(self):
        if not self.candidate_outcomes:
            return {}
        states = Counter(outcome for outcome, _ in self.candidate_outcomes.values())
        reasons = Counter(reason for outcome, reason in self.candidate_outcomes.values()
                          if outcome in ("excluded", "pending", "unavailable") and reason)
        return {"candidate_states": dict(states), "candidate_reasons": dict(reasons)}

    def available_reader(self):
        return bool({"tavily", "exa"}.intersection(self.search_services)) or self.available("tavily")

    def read_urls(self, urls):
        """Resolve a URL once, retaining the actual reader and only requested pages."""
        pending = dict.fromkeys(urls)
        tried = False
        for name in ("tavily", "exa"):
            if not pending or not self.budget.remaining:
                break
            if name not in self.search_services or name in self.budget.blocked:
                continue
            batch = list(pending)
            if tried:
                self.progress(f"Fallback reader | {len(batch)}")
                self.stats["fallback_urls"] = self.stats.get("fallback_urls", 0) + len(batch)
            tried = True
            if name == "tavily":
                pages = self.extract_pages(batch)
            else:
                self.progress(f"Exa Contents | {len(batch)}")
                pages = self.call(lambda: self.search_services["exa"].contents(batch), [])
            for page in pages:
                if page.url in pending and not page.failed and page.text.strip():
                    del pending[page.url]
                    self.stats["read_urls"] = self.stats.get("read_urls", 0) + 1
                    yield name, page

    def extract_pages(self, urls):
        self.progress(f"Extract webpage text: Tavily | {len(urls)} URLs | " + ", ".join(urls))
        pages = self.call(lambda: self.tavily.extract_page(urls), [])
        self.progress(f"Extracted webpage text: {sum(bool(page.text) and not page.failed for page in pages)}/{len(urls)} readable")
        return pages

    def available_text(self):
        return self.available(self.text_provider)

    def structured(self, text, prompt, model, *, video_url=None, input_limit=48000):
        provider = "gemini" if video_url else self.text_provider
        name = self.settings.video_model if video_url else self.settings.text_model
        client = self.gemini if video_url else self.text_model
        if video_url:
            self.stats["video_model"] = name
        else:
            self.stats.update(text_provider=provider, text_model=name)
        purpose = {"IdentityBatch": "verify company identity and local sales evidence",
                   "SearchPlan": "plan public queries based on remaining gaps",
                   "Review": "compare page evidence and propose follow-up queries",
                   "BusinessReview": "check each business against its own website",
                   "AnswerSelection": "choose distinct supported findings",
                   "WorkedExample": "derive a worked example",
                   "Directory": "extract directory listings",
                   "Check": "check claims against matching quotes",
                     "QuestionCheck": "check claims against matching quotes",
                   "SalesBatch": "verify separate local operation and sales quotes",
                   "PageReviews": "check publication dates and topic match in batches",
                   "Relevance": "classify video title and description relevance",
                   "WebDescription": "verify web relevance, publication date and summarize",
                   "VideoDescription": "analyze video visuals and audio"}.get(model.__name__, model.__name__)
        self.progress(f"Model task: {provider}/{name} | {purpose} | {model.__name__} | input {min(len(text), input_limit)} characters"
                      + (f" | {video_url}" if video_url else ""))
        options = {"video_url": video_url} if video_url else {}
        if input_limit != 48000:
            options["input_limit"] = input_limit
        result = client.structured(text, prompt, model, **options)
        self.progress(f"Model output validated: {provider}/{name} | {model.__name__} | JSON schema passed")
        return result

    def search_stats(self, task_type):
        if not self.search_hits:
            return {}
        candidates = Counter(name for names in self.search_sources.values() for name in names)
        retained = Counter()
        if task_type == "business":
            by_domain = defaultdict(set)
            for url, names in self.search_sources.items():
                by_domain[domain(url)].update(names)
            for item in self.items:
                retained.update(by_domain[domain(item.website)])
        else:
            for item in self.items:
                retained.update(self.search_sources.get(item.url, ()))
        return {"search_hits": dict(self.search_hits), "search_candidates": dict(candidates),
                "search_retained": dict(retained)}

    def close(self):
        if self.budget.usage:
            self.stats["reported_usage"] = dict(self.budget.usage)
        self.stats["http_calls"] = self.budget.attempts.total()
        self.http.close()
        self.gemini.close()

    def problem(self, code, message, provider=None):
        error = JobError(code=code, message=message, provider=provider)
        if error not in self.errors:
            self.errors.append(error)
            self.progress(f"Research issue: {provider or 'Python'} | {code} | {message}")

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
