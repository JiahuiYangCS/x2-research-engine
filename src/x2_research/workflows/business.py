import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Literal
from urllib.parse import unquote, urljoin, urlsplit

from pydantic import BaseModel, Field

from ..core.clean import domain, name_key, normalize_url, stable_id, unique
from ..core.passages import passages
from ..core.search import queries
from ..core.retrieval import discover, fuse
from .sales import research_rounds, permitted
from ..providers.hunter import EMAIL, ROLES, business_email
from ..schemas import BusinessType, Dealer, DealerActivity, SizeEvidence
from ..templates.prompts import BUSINESS

DIRECTORIES = {"facebook.com", "instagram.com", "reddit.com", "youtube.com", "linkedin.com", "yelp.com",
               "ebay.com", "amazon.com", "wikipedia.org", "aliexpress.com"}
CONTACT = ("contacto", "quienes-somos", "aviso-legal", "contact", "about", "wholesale", "partnership", "support", "お問い合わせ", "kontakt", "contatti")
UPDATES = re.compile(r"/(?:news|blog|topics?|press|announcements?|events?)(?:[/._-]|$)|お知らせ|新着情報", re.I)
REJECTION_REASONS = {"missing_market_evidence", "missing_sales_evidence", "not_a_seller"}
LINK = re.compile(r"(?:\]\(|href=[\"'])([^\s\"')]+)", re.I)


class Footprint(BaseModel):
    metric: str
    count: int
    quote: str
    source_url: str


class EligibilityEvidence(BaseModel):
    quote: str
    source_url: str


class PublicUpdate(BaseModel):
    published_on: str
    quote: str
    source_url: str


class Identity(BaseModel):
    hostname: str
    eligible: bool
    rejection_reason: str | None = None
    eligibility_evidence: list[EligibilityEvidence] = Field(default_factory=list)
    name: str | None = None
    business_type: BusinessType | None = None
    contact_url: str | None = None
    phone: str | None = None
    brands: list[str] = Field(default_factory=list)
    size_evidence: list[Footprint] = Field(default_factory=list)
    activity: PublicUpdate | None = None


class IdentityBatch(BaseModel):
    candidates: list[Identity]


class SalesQuote(EligibilityEvidence):
    supports: Literal["market", "sales"]


class SalesIdentity(Identity):
    eligibility_evidence: list[SalesQuote] = Field(default_factory=list)


class SalesBatch(BaseModel):
    candidates: list[SalesIdentity]


def identify_candidates(req, ctx, pages_by_host):
    hosts = [host for host, pages in pages_by_host.items() if pages]
    cues = f"{req.country} {req.industry} {req.notes} address contact store local buy cart stock wholesale"
    for offset in range(0, len(hosts), 3):
        batch = hosts[offset:offset + 3]
        for host in batch:
            ctx.candidate(host, host, "checking", "business_evidence")
        ctx.progress(f"Checking candidate {offset + 1}-{offset + len(batch)}/{len(hosts)} | " + ", ".join(batch))
        material = json.dumps({
            "country": req.country, "industry": req.industry, "notes": req.notes, "sales_goal": req.agent.goal if req.agent else "",
            "candidates": [{
                "hostname": host,
                "pages": [{"url": url, "text": "\n[…]\n".join(passages(page.text, cues, 3))}
                          for url, page in list(pages_by_host[host].items())[:8]],
            } for host in batch],
        }, ensure_ascii=False)
        # The batch has bounded hosts, pages and text per page. Allow the full JSON
        # input so a quoted page cannot truncate the next candidate's evidence.
        prompt = BUSINESS
        if req.agent:
            prompt += (" Enforce explicit sales_goal criteria. For eligible candidates supply at least two "
                       "distinct short verbatim quotes: supports=market for local address or operations "
                       "and supports=sales for actual product sales. Never infer country from shipping alone.")
        response = ctx.call(lambda: ctx.structured(material, prompt, SalesBatch if req.agent else IdentityBatch,
                                                           input_limit=len(material)))
        if response is None:
            for host in batch:
                ctx.candidate(host, host, "unavailable", "verification_unavailable")
            if ctx.text_provider in ctx.budget.blocked:
                return
            continue
        counts = Counter(item.hostname for item in response.candidates)
        by_host = {item.hostname: item for item in response.candidates if counts[item.hostname] == 1}
        if counts != Counter(batch):
            ctx.problem("invalid_model_output",
                        "The model did not return one decision per candidate in a batch.", ctx.text_provider)
        for host in batch:
            if identity := by_host.get(host):
                yield host, identity
            else:
                ctx.candidate(host, host, "unavailable", "verification_unavailable")


def chunks(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def site_links(page):
    return unique(normalize_url(urljoin(page.url, target)) for target in LINK.findall(page.text))


def activity_for(company_id, update, pages, today):
    if update is None:
        return None
    source = normalize_url(update.source_url)
    quote = " ".join(update.quote.split())
    if source not in pages or not 0 < len(quote) <= 180 or quote not in " ".join(pages[source].text.split()):
        return None
    try:
        published = date.fromisoformat(update.published_on)
    except ValueError:
        return None
    if not today - timedelta(days=365) <= published <= today:
        return None
    numeric_date = (rf"(?<!\d){published.year}\s*[-/.年]\s*0?{published.month}"
                    rf"\s*[-/.月]\s*0?{published.day}(?!\d)")
    month_names = f"(?:{published:%B}|{published:%b})"
    written_date = (rf"\b(?:{month_names}\s+0?{published.day},?\s+{published.year}|"
                    rf"0?{published.day}\s+{month_names}\s+{published.year})\b")
    if not re.search(f"{numeric_date}|{written_date}", quote, re.I):
        return None
    return DealerActivity(company_id=company_id, published_on=published, quote=quote, source_url=source)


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
    archive = ctx.history
    names = set()
    reused_domains = set()
    if archive and not req.only_new and not req.agent:
        for host, dealer in archive.reusable_dealers.items():
            company = name_key(dealer.name)
            if company in names:
                continue
            names.add(company)
            reused_domains.add(host)
            ctx.items.append(dealer)
            if activity := archive.dealer_activity.get(dealer.company_id):
                ctx.dealer_activity.append(activity)
            ctx.candidate(host, dealer.name, "kept", "reused_history")
            if len(ctx.items) >= req.limit:
                break
        if reused_domains:
            ctx.stats["reused_dealers"] = len(reused_domains)
            ctx.progress(f"Reusable businesses loaded from history: {len(reused_domains)}")
            if len(ctx.items) >= req.limit:
                return
    if not all([ctx.available_reader(), ctx.available_text()]):
        return
    if req.agent:
        research_rounds(req, ctx, lambda plan: review(req, ctx, names, reused_domains, plan))
    else:
        review(req, ctx, names, reused_domains)


def review(req, ctx, names, reused_domains, plan=None):
    archive = ctx.history
    ctx.progress("Prepare business sources")
    hosts = defaultdict(list)
    history = archive if req.only_new else None
    pass_number = history.previous_runs if history else 0
    excluded = list(history.domains)[:40] if history else []
    if req.agent:
        excluded = unique([*req.agent.blocked_domains, *sorted(reused_domains), *excluded])[:40]
    search_queries = plan or queries(req.country, req.industry, req.business_type, pass_number)
    review_limit = min(6, (req.limit - len(ctx.items)) * 3) if req.agent else req.limit * 3

    def eligible(page):
        host = domain(page.url)
        if not permitted(req.agent, host) or host in reused_domains or (history and host in history.domains):
            return None
        if any(host == d or host.endswith("." + d) for d in DIRECTORIES):
            return None
        if archive and not req.agent and host in archive.recent_rejections:
            return None
        return host

    batches, _ = discover(ctx, search_queries, max(10, req.limit), need=review_limit, eligible=eligible,
                          excluded=excluded, unfiltered_first=not req.agent, reserve=2,
                          allowed=req.agent.allowed_domains if req.agent else ())
    scores, _ = fuse(batches)
    for matches in batches:
        for page in matches:
            host = domain(page.url)
            if not host or not permitted(req.agent, host):
                continue
            if any(host == site or host.endswith("." + site) for site in DIRECTORIES):
                ctx.candidate(host, host, "excluded", "directory")
            elif host in reused_domains:
                continue
            elif history and history.repeated(host, history.domains):
                ctx.candidate(host, host, "excluded", "history")
            elif archive and not req.agent and host in archive.recent_rejections:
                ctx.candidate(host, host, "excluded", "cached_rejection")
            else:
                hosts[host].append(page.url)
                ctx.candidate(host, host, "found", "search_result")
    # Give domains that surfaced across multiple queries priority.
    ranked_hosts = sorted(hosts, key=lambda host: max(scores[url] for url in hosts[host]), reverse=True)
    candidates = ranked_hosts[:review_limit]
    for rank, host in enumerate(ranked_hosts[review_limit:], start=review_limit + 1):
        ctx.candidate(host, host, "pending", "candidate_limit", rank=rank, review_limit=review_limit)
    if req.agent:
        reused_domains.update(candidates)
    ctx.stats["candidate_domains"] = ctx.stats.get("candidate_domains", 0) + len(candidates)
    ctx.progress(f"Candidate domains selected for page retrieval: {len(candidates)}")
    if not candidates:
        return

    roots = {host: f"{urlsplit(hosts[host][0]).scheme}://{urlsplit(hosts[host][0]).netloc}/"
             for host in candidates}
    initial = unique(url for host in candidates for url in [roots[host], *unique(hosts[host])[:2]])
    pages_by_url = {}
    ctx.progress(f"Retrieving official pages for domains: {len(candidates)}")
    with ctx.budget.reserve(1):
        for batch in chunks(initial, 20):
            for _, page in ctx.read_urls(batch):
                if not page.failed and domain(page.url) in roots and page.text:
                    pages_by_url[page.url] = page

    further = []
    for host in candidates:
        official = [page for page in pages_by_url.values() if domain(page.url) == host]
        links = unique(url for page in official for url in site_links(page) if domain(url) == host)
        contacts = [url for url in links if any(word in unquote(url).lower() for word in CONTACT)]
        trial = contacts[:3] or [urljoin(roots[host], path) for path in ("contact", "about")]
        updates = [url for url in links if UPDATES.search(unquote(urlsplit(url).path)) and url not in pages_by_url]
        further.extend(url for url in trial + updates[:1] if url not in pages_by_url)
    with ctx.budget.reserve(1):
        for batch in chunks(unique(further), 20):
            if not ctx.budget.remaining:
                break
            ctx.progress(f"Follow links | {len(batch)}")
            for _, page in ctx.read_urls(batch):
                if not page.failed and domain(page.url) in roots and page.text:
                    pages_by_url[page.url] = page

    pages_by_host = {host: {url: page for url, page in pages_by_url.items() if domain(url) == host}
                     for host in candidates}
    for host, pages in pages_by_host.items():
        if not pages:
            ctx.candidate(host, host, "unavailable", "page_unavailable")
    ctx.progress(f"Readable website pages retrieved: {len(pages_by_url)}")
    ctx.stats["readable_domains"] = ctx.stats.get("readable_domains", 0) + sum(bool(pages) for pages in pages_by_host.values())
    ctx.stats.setdefault("dealer_decisions", 0)
    ctx.progress(f"Domains with readable pages for model review: {ctx.stats['readable_domains']}")
    for host, identity in identify_candidates(req, ctx, pages_by_host):
        ctx.stats["dealer_decisions"] += 1
        pages = pages_by_host[host]
        if not identity.eligible or not identity.name or not identity.business_type:
            reason = identity.rejection_reason
            ctx.candidate(host, host, "excluded", reason if reason in REJECTION_REASONS else "business_evidence")
            continue
        citations = []
        for item in identity.eligibility_evidence:
            page = pages.get(normalize_url(item.source_url))
            quote = " ".join(item.quote.split())
            if page and quote and quote in " ".join(page.text.split()):
                citations.append({"url": page.url, "quote": quote[:350], "supports": getattr(item, "supports", "")})
        if not citations:
            ctx.candidate(host, identity.name, "excluded", "unverified_source")
            continue
        if req.agent:
            support = {c["supports"] for c in citations}
            if "market" not in support or "sales" not in support or len({c["quote"] for c in citations}) < 2:
                reason = "missing_market_evidence" if "market" not in support else "missing_sales_evidence"
                ctx.candidate(host, identity.name, "excluded", reason)
                continue
        if req.business_type != "all" and identity.business_type != req.business_type:
            ctx.candidate(host, identity.name, "excluded", "business_type")
            continue
        name = identity.name.strip()
        normalized_name = name_key(name)
        if not normalized_name or normalized_name in names:
            ctx.candidate(host, identity.name, "excluded", "duplicate")
            continue
        if history and history.repeated(normalized_name, history.companies):
            ctx.candidate(host, identity.name, "excluded", "history")
            continue
        names.add(normalized_name)
        email, email_sources, email_status = None, [], "not_found"
        if req.find_email:
            ctx.progress(f"Finding public business email in official pages: {host}")
            known = defaultdict(list)
            for url, page in pages.items():
                for match in EMAIL.findall(page.text):
                    if email_value := business_email(match, host):
                        known[email_value].append(url)
            if known:
                email = min(known, key=lambda key: ROLES.index(key.split("@")[0]))
                email_sources = unique(known[email])
            elif ctx.available("hunter", optional=True):
                ctx.progress(f"Looking up a public business email with Hunter | {host}")
                match = ctx.call(lambda: ctx.hunter.search(host))
                if match is None:
                    email_status = "unknown"
                else:
                    email, email_sources = match
            if email:
                email_status = "unverified"
                if req.verify_email and ctx.available("hunter", optional=True):
                    ctx.progress(f"Verifying a public business email with Hunter | {host}")
                    email_status = ctx.call(lambda: ctx.hunter.verify(email), "unknown")
            ctx.progress(f"Business email result: {host} | {email_status}")

        contact = normalize_url(identity.contact_url)
        if contact not in pages:
            contact = next((url for url in pages if any(part in urlsplit(url).path.lower() for part in CONTACT)), None)
        phone = identity.phone
        if phone and not any(phone in page.text for page in pages.values()):
            phone = None
        evidence = evidence_for(identity, pages)
        brands = unique(brand for brand in identity.brands if brand and
                        any(brand.casefold() in page.text.casefold() for page in pages.values()))
        company_id = stable_id(host)
        ctx.items.append(Dealer(
            company_id=company_id, name=name, country=req.country, website=roots[host],
            business_type=identity.business_type, size_level=size_level(evidence), size_evidence=evidence or None,
            email=email, email_status=email_status, email_source_urls=email_sources, contact_url=contact,
            phone=phone, brands=brands, source_urls=list(pages), collected_at=ctx.now,
        ))
        if req.agent:
            ctx.sales_evidence.append({"company_id": str(company_id), "round": ctx.stats["agent_rounds"],
                                       "citations": citations, "pages": len({c["url"] for c in citations}),
                                       "discovered_by": sorted({p for u, ps in ctx.search_sources.items()
                                                                if domain(u) == host for p in ps})})
        if activity := activity_for(company_id, identity.activity, pages, ctx.now.date()):
            ctx.dealer_activity.append(activity)
        ctx.candidate(host, name, "kept", "passed_checks")
        if len(ctx.items) >= req.limit:
            break
    if req.agent:
        for host in candidates:
            if ctx.candidate_outcomes[host][0] in ("checking", "found"):
                ctx.candidate(host, host, "pending", "candidate_limit")
    ctx.items[:] = comparable_sort(ctx.items)
    ctx.progress(f"Businesses retained after evidence checks: {len(ctx.items)}")
