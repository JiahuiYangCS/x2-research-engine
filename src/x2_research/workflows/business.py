import json
import re
from collections import Counter, defaultdict
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, Field

from ..core.clean import domain, name_key, normalize_url, stable_id, unique
from ..core.search import queries
from ..providers.hunter import EMAIL, ROLES, business_email
from ..schemas import BusinessType, Dealer, SizeEvidence
from ..templates.prompts import BUSINESS

DIRECTORIES = {"facebook.com", "instagram.com", "reddit.com", "youtube.com", "linkedin.com", "yelp.com",
               "ebay.com", "amazon.com", "wikipedia.org", "aliexpress.com"}
CONTACT = ("contact", "about", "wholesale", "partnership", "support", "お問い合わせ", "kontakt", "contatti")
LINK = re.compile(r"(?:\]\(|href=[\"'])([^\s\"')]+)", re.I)


class Footprint(BaseModel):
    metric: str
    count: int
    quote: str
    source_url: str


class EligibilityEvidence(BaseModel):
    quote: str
    source_url: str


class Identity(BaseModel):
    hostname: str
    eligible: bool
    eligibility_evidence: list[EligibilityEvidence] = Field(default_factory=list)
    name: str | None = None
    business_type: BusinessType | None = None
    contact_url: str | None = None
    phone: str | None = None
    brands: list[str] = Field(default_factory=list)
    size_evidence: list[Footprint] = Field(default_factory=list)


class IdentityBatch(BaseModel):
    candidates: list[Identity]


def identify_candidates(req, ctx, pages_by_host):
    hosts = [host for host, pages in pages_by_host.items() if pages]
    for offset in range(0, len(hosts), 3):
        batch = hosts[offset:offset + 3]
        ctx.progress(f"Checking candidate {offset + 1}-{offset + len(batch)}/{len(hosts)}")
        material = json.dumps({
            "country": req.country, "industry": req.industry, "notes": req.notes,
            "candidates": [{
                "hostname": host,
                "pages": [{"url": url, "text": page.text[:5500]}
                          for url, page in list(pages_by_host[host].items())[:7]],
            } for host in batch],
        }, ensure_ascii=False)
        # The batch has bounded hosts, pages and text per page. Allow the full JSON
        # input so a quoted page cannot truncate the next candidate's evidence.
        response = ctx.call(lambda: ctx.gemini.structured(material, BUSINESS, IdentityBatch,
                                                           input_limit=len(material)))
        if response is None:
            if "gemini" in ctx.budget.blocked:
                return
            continue
        counts = Counter(item.hostname for item in response.candidates)
        by_host = {item.hostname: item for item in response.candidates if counts[item.hostname] == 1}
        if counts != Counter(batch):
            ctx.problem("invalid_model_output",
                        "Gemini did not return one decision per candidate in a batch.", "gemini")
        for host in batch:
            if identity := by_host.get(host):
                yield host, identity


def chunks(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def relevant_links(page):
    return unique(normalize_url(urljoin(page.url, target)) for target in LINK.findall(page.text)
                  if any(word in target.lower() for word in CONTACT))


def evidence_for(identity, pages):
    evidence = []
    for datum in identity.size_evidence:
        source = normalize_url(datum.source_url)
        if datum.metric not in ("employees", "stores", "brands") or not (0 < datum.count <= 10000000):
            continue
        quote = " ".join(datum.quote.split())
        numbers = re.findall(r"\d[\d,.]*", quote)
        if (quote and source in pages and quote in " ".join(pages[source].text.split()) and
                any(n.replace(",", "").rstrip(".") == str(datum.count) for n in numbers)):
            evidence.append(SizeEvidence(metric=datum.metric, count=datum.count, quote=quote, source_url=source))
    return evidence


def size_level(evidence):
    for metric, large, medium in (("employees", 250, 50), ("stores", 10, 3)):
        values = {item.count for item in evidence if item.metric == metric}
        if len(values) == 1:
            value = values.pop()
            return "large" if value >= large else "medium" if value >= medium else "small"
    return "unknown"


def comparable_sort(dealers):
    for metric in ("employees", "stores"):
        counts = [{item.count for item in row.size_evidence or [] if item.metric == metric} for row in dealers]
        if counts and all(len(values) == 1 for values in counts):
            return [row for _, row in sorted(zip(counts, dealers), key=lambda pair: next(iter(pair[0])), reverse=True)]
    return dealers


def workflow(req, ctx):
    if not all([ctx.available("tavily"), ctx.available("gemini")]):
        return
    ctx.progress("Searching for official business websites")
    hosts = defaultdict(list)
    history = ctx.history
    pass_number = history.previous_runs if history else 0
    excluded = list(history.domains)[:40] if history else []
    search_queries = queries(req.country, req.industry, req.business_type, pass_number)
    for index, query in enumerate(search_queries):
        ctx.progress(f"Tavily search query: {index + 1}/{len(search_queries)}")
        # Keep one unfiltered query so that directory pages on shared hosts can still surface.
        matches = ctx.call(lambda: ctx.tavily.search_web(
            query, max(8, req.limit), exclude_domains=excluded if index else ()), [])
        for page in matches:
            host = domain(page.url)
            if host and not any(host == site or host.endswith("." + site) for site in DIRECTORIES):
                if not history or not history.repeated(host, history.domains):
                    hosts[host].append(page.url)
    # Give domains that surfaced across multiple queries priority.
    candidates = sorted(hosts, key=lambda host: len(hosts[host]), reverse=True)[:req.limit * 3]
    ctx.stats["candidate_domains"] = len(candidates)
    ctx.progress(f"Candidate domains selected for page retrieval: {len(candidates)}")
    if not candidates:
        return

    roots = {host: f"{urlsplit(hosts[host][0]).scheme}://{urlsplit(hosts[host][0]).netloc}/"
             for host in candidates}
    initial = unique(url for host in candidates for url in [roots[host], *unique(hosts[host])[:2]])
    pages_by_url = {}
    ctx.progress(f"Tavily retrieving official pages for domains: {len(candidates)}")
    for batch in chunks(initial, 20):
        for page in ctx.call(lambda: ctx.tavily.extract_page(batch), []):
            if not page.failed and domain(page.url) in roots and page.text:
                pages_by_url[page.url] = page

    further = []
    for host in candidates:
        official = [page for page in pages_by_url.values() if domain(page.url) == host]
        links = unique(url for page in official for url in relevant_links(page) if domain(url) == host)
        trial = links[:4] or [urljoin(roots[host], path) for path in ("contact", "about", "wholesale", "partnership")]
        further.extend(url for url in trial if url not in pages_by_url)
    for batch in chunks(unique(further), 20):
        for page in ctx.call(lambda: ctx.tavily.extract_page(batch), []):
            if not page.failed and domain(page.url) in roots and page.text:
                pages_by_url[page.url] = page

    pages_by_host = {host: {url: page for url, page in pages_by_url.items() if domain(url) == host}
                     for host in candidates}
    ctx.progress(f"Readable website pages retrieved: {len(pages_by_url)}")
    ctx.progress(f"Domains with readable pages for Gemini: {sum(bool(pages) for pages in pages_by_host.values())}")
    names = set()
    for host, identity in identify_candidates(req, ctx, pages_by_host):
        pages = pages_by_host[host]
        if not identity.eligible or not identity.name or not identity.business_type:
            continue
        grounded = False
        for item in identity.eligibility_evidence:
            page = pages.get(normalize_url(item.source_url))
            quote = " ".join(item.quote.split())
            if page and quote and quote in " ".join(page.text.split()):
                grounded = True
                break
        if not grounded:
            continue
        if req.business_type != "all" and identity.business_type != req.business_type:
            continue
        name = identity.name.strip()
        normalized_name = name_key(name)
        if not normalized_name or normalized_name in names:
            continue
        if history and history.repeated(normalized_name, history.companies):
            continue
        names.add(normalized_name)
        email, email_sources, email_status = None, [], "not_found"
        if req.find_email:
            known = defaultdict(list)
            for url, page in pages.items():
                for match in EMAIL.findall(page.text):
                    if email_value := business_email(match, host):
                        known[email_value].append(url)
            if known:
                email = min(known, key=lambda key: ROLES.index(key.split("@")[0]))
                email_sources = unique(known[email])
            elif ctx.available("hunter", optional=True):
                ctx.progress("Looking up a public business email with Hunter")
                email, email_sources = ctx.call(lambda: ctx.hunter.search(host), (None, []))
            if email:
                email_status = "unverified"
                if req.verify_email and ctx.available("hunter", optional=True):
                    ctx.progress("Verifying a public business email with Hunter")
                    email_status = ctx.call(lambda: ctx.hunter.verify(email), "unknown")

        contact = normalize_url(identity.contact_url)
        if contact not in pages:
            contact = next((url for url in pages if any(part in urlsplit(url).path.lower() for part in CONTACT)), None)
        phone = identity.phone
        if phone and not any(phone in page.text for page in pages.values()):
            phone = None
        evidence = evidence_for(identity, pages)
        brands = unique(brand for brand in identity.brands if brand and
                        any(brand.casefold() in page.text.casefold() for page in pages.values()))
        ctx.items.append(Dealer(
            company_id=stable_id(host), name=name, country=req.country, website=roots[host],
            business_type=identity.business_type, size_level=size_level(evidence), size_evidence=evidence or None,
            email=email, email_status=email_status, email_source_urls=email_sources, contact_url=contact,
            phone=phone, brands=brands, source_urls=list(pages), collected_at=ctx.now,
        ))
        if len(ctx.items) >= req.limit:
            break
    ctx.items[:] = comparable_sort(ctx.items)
    ctx.progress(f"Businesses retained after evidence checks: {len(ctx.items)}")
