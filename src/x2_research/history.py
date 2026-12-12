"""Use saved job bundles as the local record of what has been delivered."""
import json
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from hashlib import sha256

from .core.clean import domain, name_key, normalize_url
from .core.locking import file_lock
from .results import artifact, manifests
from .schemas import REQUEST, ContentResult, DealerResult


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
    skipped: set[str] = field(default_factory=set)

    def repeated(self, value, known):
        if value and value in known:
            self.skipped.add(value)
            return True
        return False


def load_history(output_dir, request, mock, now):
    history = DiscoveryHistory()
    scope = collection_scope(request)
    is_business = request.task_type == "business"
    data_file = "dealers.json" if is_business else "content.json"
    model = DealerResult if is_business else ContentResult
    youtube_cutoff = now - timedelta(days=30)
    for directory, manifest in manifests(output_dir):
        if manifest.task_type != request.task_type or manifest.is_mock != mock or data_file not in manifest.files:
            continue
        # A cancelled run can still have delivered records. A failed run does not advance discovery.
        if not manifest.result_count and manifest.status != "success":
            continue
        try:
            saved = REQUEST.validate_json(artifact(directory, manifest.files["request.json"]).read_bytes())
            if collection_scope(saved) != scope:
                continue
            data = model.model_validate_json(artifact(directory, manifest.files[data_file]).read_bytes())
            if data.job_id != manifest.job_id or data.is_mock != mock:
                continue
            history.previous_runs += 1
            for item in data.items:
                if is_business:
                    if host := domain(normalize_url(item.website)):
                        history.domains[host] = None
                    if company := name_key(item.name):
                        history.companies.add(company)
                elif mock or item.platform != "youtube" or (
                    item.collected_at.tzinfo is not None and item.collected_at > youtube_cutoff
                ):
                    if url := normalize_url(item.url):
                        history.urls.add(url)
        except (KeyError, ValueError, OSError):
            continue
    return history
