from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Literal, TypeAlias
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints, TypeAdapter, field_validator

BusinessType = Literal["dealer", "distributor", "agent", "wholesaler", "retailer"]
BusinessFilter = Literal["all", "dealer", "distributor", "agent", "wholesaler", "retailer"]
ContentFilter = Literal["all", "long_video", "short_video", "article", "discussion"]
ContentKind = Literal["video", "long_video", "short_video", "short_video_candidate", "article", "discussion"]
Platform = Literal["youtube", "web", "all"]
Task = Literal["business", "content"]
Status = Literal["success", "partial", "failed", "cancelled"]
Analysis = Literal["not_analyzed", "metadata_only", "video_analyzed"]
EmailStatus = Literal["verified", "risky", "catch_all", "invalid", "unknown", "unverified", "not_found"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
URL = Annotated[str, Field(pattern=r"^https?://", max_length=4096)]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequestBase(Model):
    limit: int = Field(default=10, ge=1, le=25)
    notes: str = Field(default="", max_length=1000)
    only_new: bool = Field(default=False, description="Skip results already exported for this collection.")


class SearchLimits(Model):
    rounds: int = Field(default=3, ge=1, le=4)
    max_calls: int = Field(default=45, ge=1, le=150)
    allowed_domains: list[str] = Field(default_factory=list, max_length=40)
    blocked_domains: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("allowed_domains", "blocked_domains")
    @classmethod
    def hosts(cls, values):
        import re
        hosts = [v.strip().lower().removeprefix("www.") for v in values]
        if any(not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z0-9-]+", h) for h in hosts):
            raise ValueError("Expected a domain name")
        return hosts


class SalesAgent(SearchLimits):
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SearchRequest(SearchLimits):
    task_type: Literal["search"] = "search"
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]
    use_vane: bool = False


class BusinessRequest(RequestBase):
    agent: SalesAgent | None = None
    task_type: Literal["business"] = "business"
    country: str = Field(default="JP", pattern=r"^[A-Z]{2}$")
    industry: Label = "FPV drone"
    business_type: BusinessFilter = "all"
    find_email: bool = True
    verify_email: bool = True

    @field_validator("country", mode="before")
    @classmethod
    def normalize_country(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class ContentRequest(RequestBase):
    task_type: Literal["content"] = "content"
    topic: Label = "FPV drone"
    platform: Platform = "youtube"
    days: Literal[7, 30, 90] = 30
    content_type: ContentFilter = "all"
    analyze_top: int = Field(default=3, ge=0, le=25)


ResearchRequest: TypeAlias = Annotated[BusinessRequest | ContentRequest | SearchRequest, Field(discriminator="task_type")]
REQUEST = TypeAdapter(ResearchRequest)


class JobError(Model):
    code: str
    provider: str | None = None
    message: str


class ResearchTraceEntry(Model):
    sequence: int
    started_seconds: float
    finished_seconds: float | None = None
    provider: str | None = None
    action: str
    status: Literal["step", "running", "success", "failed", "retry", "interrupted"]
    http_status: int | None = None


class SizeEvidence(Model):
    metric: Literal["employees", "stores", "brands"]
    count: int = Field(gt=0)
    quote: str
    source_url: URL


class Dealer(Model):
    company_id: UUID
    name: str
    country: str
    website: URL
    business_type: BusinessType
    size_level: Literal["large", "medium", "small", "unknown"] = "unknown"
    size_evidence: list[SizeEvidence] | None = None
    email: str | None = None
    email_status: EmailStatus = "not_found"
    email_source_urls: list[URL] = Field(default_factory=list)
    contact_url: URL | None = None
    phone: str | None = None
    brands: list[str] = Field(default_factory=list)
    source_urls: list[URL]
    collected_at: datetime


class DealerActivity(Model):
    company_id: UUID
    published_on: date
    quote: str = Field(min_length=1, max_length=180)
    source_url: URL


class DealerObservation(Model):
    domain: str
    label: str
    outcome: Literal["found", "checking", "kept", "excluded", "unavailable", "pending"]
    reason: str
    observed_at: datetime


class ContentObservation(Model):
    url: URL
    label: str
    outcome: Literal["found", "checking", "kept", "excluded", "unavailable", "pending"]
    reason: str
    observed_at: datetime


class Content(Model):
    content_id: UUID
    platform: Literal["youtube", "web"]
    content_type: ContentKind
    title: str
    url: URL
    creator: str | None = None
    description: str | None = None
    published_at: datetime | None = None
    views: int | None = Field(default=None, ge=0)
    likes: int | None = Field(default=None, ge=0)
    comments: int | None = Field(default=None, ge=0)
    duration_seconds: int | None = Field(default=None, ge=0)
    channel_id: str | None = None
    thumbnail_url: URL | None = None
    topic: str
    analysis_status: Analysis = "not_analyzed"
    source_urls: list[URL]
    collected_at: datetime


class Moment(Model):
    timestamp: str
    observation: str


class Blueprint(Model):
    content_id: UUID
    url: URL
    analysis_status: Analysis
    topic: str
    hook: str | None = None
    visual_style: str | None = None
    camera_techniques: list[str] = Field(default_factory=list)
    editing_style: str | None = None
    audio_style: str | None = None
    narrative_structure: str | None = None
    key_moments: list[Moment] = Field(default_factory=list)
    creative_insights: list[str] = Field(default_factory=list)
    original_content_ideas: list[str] = Field(default_factory=list)
    product_presentation: str | None = None
    potential_appeal: list[str] = Field(default_factory=list)


class ResearchResult(Model):
    schema_version: Literal["1.0"] = "1.0"
    job_id: UUID
    task_type: Task
    status: Status
    collected_at: datetime
    items: list[Dealer | Content | Blueprint]
    errors: list[JobError] = Field(default_factory=list)
    stats: dict[str, int | str | dict[str, int]] = Field(default_factory=dict)
    is_mock: bool = False
    _output_dir: str | None = PrivateAttr(default=None)
    _manifest: Manifest | None = PrivateAttr(default=None)
    _briefs: list[Blueprint] = PrivateAttr(default_factory=list)
    _dealer_activity: list[DealerActivity] = PrivateAttr(default_factory=list)
    _dealer_observations: list[DealerObservation] = PrivateAttr(default_factory=list)
    _content_observations: list[ContentObservation] = PrivateAttr(default_factory=list)
    _content_queue: list[Content] = PrivateAttr(default_factory=list)
    _sales_evidence: list[dict] = PrivateAttr(default_factory=list)
    _trace: list[ResearchTraceEntry] = PrivateAttr(default_factory=list)

    @property
    def output_dir(self) -> str | None:
        return self._output_dir

    def payload(self, *, local: bool = False) -> dict:
        data = self.model_dump(mode="json")
        if self._manifest is not None:
            data["manifest"] = self._manifest.model_dump(mode="json")
        if self.task_type == "content":
            data["briefs"] = [item.model_dump(mode="json") for item in self._briefs]
        if local:
            data["output_dir"] = self.output_dir
        return data


class DealerResult(ResearchResult):
    task_type: Literal["business"]
    items: list[Dealer]


class ContentResult(ResearchResult):
    task_type: Literal["content"]
    items: list[Content]


class BriefResult(ResearchResult):
    task_type: Literal["content"]
    items: list[Blueprint]


class Manifest(Model):
    schema_version: Literal["1.0"] = "1.0"
    job_id: UUID
    task_type: Task
    status: Status
    result_count: int = Field(ge=0)
    files: dict[str, str]
    is_mock: bool
    errors: list[JobError]
