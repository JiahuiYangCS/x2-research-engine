from datetime import timedelta

from ..core.clean import domain, stable_id
from ..schemas import Blueprint, Content, Dealer


def run(req, now, progress, history=None):
    progress("Loading offline demonstration data")
    if req.task_type == "business":
        rows = []
        kinds = ("dealer", "distributor", "agent", "wholesaler", "retailer")
        for index, kind in enumerate(kinds * (4 if history else 1)):
            if req.business_type not in ("all", kind):
                continue
            site = f"https://{req.country.lower()}-sample-{index + 1}.example/"
            if history and history.repeated(domain(site), history.domains):
                continue
            name = f"Mock {req.country} FPV {kind.title()}"
            if index >= len(kinds):
                name += f" {index // len(kinds) + 1}"
            rows.append(Dealer(
                company_id=stable_id(site), name=name, country=req.country,
                website=site, business_type=kind, source_urls=[site], contact_url=site + "contact",
                email=f"sales@{req.country.lower()}-sample-{index + 1}.example" if req.find_email else None,
                email_status="unverified" if req.find_email else "not_found",
                email_source_urls=[site + "contact"] if req.find_email else [], collected_at=now,
            ))
        return rows[:req.limit], []

    groups = (("youtube", "long_video"), ("youtube", "short_video_candidate"),
              ("web", "article"), ("web", "discussion"), ("web", "short_video"), ("web", "long_video"))
    if not history:
        groups = tuple(pair for pair in groups if req.platform in ("all", pair[0]))
    rows, briefs = [], []
    for index, (platform, kind) in enumerate(groups * (4 if history else 1)):
        if req.platform not in ("all", platform):
            continue
        if req.content_type != "all" and req.content_type != kind.removesuffix("_candidate"):
            continue
        if len(rows) == req.limit:
            break
        url = f"https://mock-media.example/{platform}/{index + 1}"
        if history and history.repeated(url, history.urls):
            continue
        title = f"Mock {req.topic} {kind.replace('_', ' ')}"
        row = Content(
            content_id=stable_id(url), platform=platform, content_type=kind, url=url, title=title,
            creator="Demo creator", published_at=now - timedelta(days=min(index + 1, req.days - 1)),
            views=(20000 - 1000 * index) if platform == "youtube" else None, topic=req.topic,
            duration_seconds=(360 if kind == "long_video" else 45) if "video" in kind else None,
            source_urls=[url], collected_at=now,
        )
        if "video" in kind and len(briefs) < req.analyze_top:
            row.analysis_status = "metadata_only"
            briefs.append(Blueprint(
                content_id=row.content_id, url=row.url, analysis_status=row.analysis_status, topic=req.topic,
                creative_insights=[f"Mock title: {title}"],
                original_content_ideas=["Demo idea: explain one flight technique using your own footage."],
            ))
        rows.append(row)
    return rows, briefs
