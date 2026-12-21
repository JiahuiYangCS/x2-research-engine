"""Use saved job bundles as the local record of what has been delivered."""
import json
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from hashlib import sha256

from .core.clean import domain, name_key, normalize_url
from .core.locking import file_lock
from .results import artifact, manifests, read_optional_items
from .schemas import REQUEST, Content, ContentResult, Dealer, DealerActivity, DealerObservation, DealerResult

REJECTION_REASONS = {"business_evidence", "missing_market_evidence", "missing_sales_evidence",
                     "not_a_seller", "unverified_source", "business_type", "directory"}
REUSABLE_REJECTIONS = REJECTION_REASONS - {"unverified_source", "business_type", "directory"}
DEALER_CACHE_AGE = timedelta(days=7)
REJECTION_CACHE_AGE = timedelta(days=1)


def term_key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def collection_scope(request):
    if request.task_type == "business":
        return ("business", request.country, term_key(request.industry))
    return ("content", term_key(request.topic))


@contextmanager
def collection_lock(output_dir, request, mock):
    scope = (collection_scope(request), mock)
    digest = sha256(json.dumps(scope).encode("utf-8")).hexdigest()
    folder = output_dir / ".collections"
    folder.mkdir(parents=True, exist_ok=True)
    with file_lock(folder / f"{digest}.lock", blocking=False):
        yield


@dataclass
class DiscoveryHistory:
    previous_runs: int = 0
    domains: dict[str, None] = field(default_factory=dict)
    companies: set[str] = field(default_factory=set)
    urls: set[str] = field(default_factory=set)
    queued_content: dict[str, Content] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)
    dealers: dict[str, Dealer] = field(default_factory=dict)
    reusable_dealers: dict[str, Dealer] = field(default_factory=dict)
    dealer_activity: dict = field(default_factory=dict)
    observations: dict[str, DealerObservation] = field(default_factory=dict)
    recent_rejections: set[str] = field(default_factory=set)

    def repeated(self, value, known):
        if value and value in known:
            self.skipped.add(value)
            return True
        return False


def load_history(output_dir, request, mock, now, *, before=None, archive_dir=None):
    history = DiscoveryHistory()
    scope = collection_scope(request)
    is_business = request.task_type == "business"
    data_file = "dealers.json" if is_business else "content.json"
    model = DealerResult if is_business else ContentResult
    youtube_cutoff = now - timedelta(days=30)
    bundles = []
    records = manifests(output_dir)
    if archive_dir:
        current_ids = {manifest.job_id for _, manifest in records}
        records.extend(row for row in manifests(archive_dir) if row[1].job_id not in current_ids)
    for directory, manifest in records:
        if manifest.task_type != request.task_type or manifest.is_mock != mock or data_file not in manifest.files:
            continue
        # A cancelled run can still have delivered records. A failed run does not advance discovery.
        if not manifest.result_count and manifest.status != "success" and "dealer_candidates.json" not in manifest.files:
            continue
        try:
            saved = REQUEST.validate_json(artifact(directory, manifest.files["request.json"]).read_bytes())
            if collection_scope(saved) != scope:
                continue
            data = model.model_validate_json(artifact(directory, manifest.files[data_file]).read_bytes())
            if data.job_id != manifest.job_id or data.is_mock != mock or (before is not None and data.collected_at >= before):
                continue
            bundles.append((directory, manifest, saved, data))
        except (KeyError, TypeError, ValueError, OSError):
            continue
    decided_domains = set()
    for directory, manifest, saved, data in sorted(bundles, key=lambda entry: entry[3].collected_at, reverse=True):
        archive_only = is_business and data.stats.get("reused_dealers") and not data.stats.get("provider_attempts")
        if not archive_only and (manifest.result_count or manifest.status == "success"):
            history.previous_runs += 1
        if is_business:
            same_notes = saved.notes == request.notes
            reuse_contacts = (saved.find_email, saved.verify_email) == (request.find_email, request.verify_email)
            for item in data.items:
                host = domain(normalize_url(item.website))
                if not host:
                    continue
                history.domains[host] = None
                if company := name_key(item.name):
                    history.companies.add(company)
                if same_notes and request.business_type in ("all", item.business_type):
                    history.dealers.setdefault(host, item)
                    if reuse_contacts and item.collected_at >= now - DEALER_CACHE_AGE:
                        history.reusable_dealers.setdefault(host, item)
            for activity in read_optional_items(directory, manifest, "dealer_activity.json", DealerActivity):
                history.dealer_activity.setdefault(activity.company_id, activity)
            if same_notes and saved.business_type == request.business_type:
                for entry in read_optional_items(directory, manifest, "dealer_candidates.json", DealerObservation):
                    decided = entry.outcome == "kept" or (
                        entry.outcome == "excluded" and entry.reason in REJECTION_REASONS
                    )
                    if decided:
                        history.observations.setdefault(entry.domain, entry)
                        if (entry.domain not in decided_domains and entry.reason in REUSABLE_REJECTIONS
                                and entry.observed_at >= now - REJECTION_CACHE_AGE):
                            history.recent_rejections.add(entry.domain)
                        decided_domains.add(entry.domain)
        else:
            for item in data.items:
                if mock or item.platform != "youtube" or (
                    item.collected_at.tzinfo is not None and item.collected_at > youtube_cutoff
                ):
                    if url := normalize_url(item.url):
                        history.urls.add(url)
            if saved.notes == request.notes:
                for item in read_optional_items(directory, manifest, "content_queue.json", Content):
                    if (url := normalize_url(item.url)) and (
                        item.platform != "youtube" or
                        (item.collected_at.tzinfo is not None and item.collected_at > youtube_cutoff)
                    ):
                        history.queued_content.setdefault(url, item)
    return history
