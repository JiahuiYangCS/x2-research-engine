from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import zip_longest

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
        self.search_sources = defaultdict(set)
        self.search_hits = Counter()
        self.failed_search_services = set()
        self.search_plan_logged = False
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

    def search_web(self, query, limit, *, include_vane=True, **options):
        batches = []
        if not self.search_plan_logged:
            self.progress("Search plan: " + ", ".join(self.search_services))
            for provider in ("exa", "searxng", "vane", "brave"):
                if provider not in self.search_services:
                    self.progress(f"Search service skipped: {provider} | connection not configured")
            self.search_plan_logged = True
        self.progress(f"Web search input: {query} | limit/service={limit} | days={options.get('days') or 'all'} "
                      f"| excluded domains={len(options.get('exclude_domains', ()))}")
        for name, service in self.search_services.items():
            if name in self.failed_search_services or (name == "vane" and not include_vane):
                continue
            self.progress(f"Calling search service: {name} | {query}")
            pages = self.call(lambda: service.search_web(query, limit, **options))
            if pages is None:
                if name != "tavily":
                    self.failed_search_services.add(name)
                self.progress(f"Search service unavailable: {name}")
                continue
            if name == "searxng" and getattr(service, "upstream_unavailable", False):
                self.failed_search_services.add(name)
                self.stats["searxng_status"] = "upstream_unavailable"
                self.progress("SearXNG returned no results and reported upstream errors. Skipping remaining calls.")
            self.search_hits[name] += len(pages)
            for page in pages:
                self.search_sources[page.url].add(name)
            self.progress(f"Search results from {name}: {len(pages)}")
            if pages:
                self.progress(f"Returned links from {name}: " + ", ".join(page.url for page in pages))
            batches.append(pages)
        # Interleave provider rankings so every service can contribute to the bounded review queue.
        pages = {}
        for group in zip_longest(*batches):
            for page in group:
                if page is not None:
                    pages.setdefault(page.url, page)
        self.progress(f"Merged search results: {sum(map(len, batches))} hits -> {len(pages)} unique URLs")
        return list(pages.values())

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
                   "Synthesis": "combine verified evidence into an answer",
                   "Check": "check claims against matching quotes",
                   "SalesBatch": "verify separate local operation and sales quotes",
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
