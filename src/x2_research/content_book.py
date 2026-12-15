from dataclasses import dataclass, field
from uuid import UUID

from .core.clean import domain, normalize_url, stable_id
from .results import live_research_bundles, read_optional_items
from .schemas import Content, ContentObservation


def content_platform(url):
    host = domain(url)
    return "youtube" if host in {"youtube.com", "youtu.be", "youtube-nocookie.com"} or host.endswith(
        (".youtube.com", ".youtube-nocookie.com")
    ) else "web"


@dataclass
class ContentBookEntry:
    url: str
    label: str
    first_job_id: UUID
    content: Content | None = None
    candidate: ContentObservation | None = None
    topics: set[str] = field(default_factory=set)

    @property
    def record_id(self):
        return stable_id(f"content:{self.url}")


def content_book(roots):
    indexed = {}
    latest_job_id = None
    for directory, manifest, request, result in live_research_bundles(roots, "content"):
        if result.status in {"success", "partial"}:
            latest_job_id = result.job_id
        for item in result.items:
            if not (url := normalize_url(item.url)):
                continue
            prior = indexed.get(url)
            topics = (prior.topics if prior else set()) | {request.topic}
            first_job = prior.first_job_id if prior and prior.content else result.job_id
            indexed[url] = ContentBookEntry(url, item.title, first_job, content=item, topics=topics)
        for item in read_optional_items(directory, manifest, "content_candidates.json", ContentObservation):
            if not (url := normalize_url(item.url)):
                continue
            prior = indexed.get(url)
            if prior and prior.content:
                prior.topics.add(request.topic)
            elif item.outcome != "kept" and item.reason != "history":
                topics = (prior.topics if prior else set()) | {request.topic}
                indexed[url] = ContentBookEntry(url, item.label, result.job_id, candidate=item, topics=topics)
    return list(indexed.values()), latest_job_id
