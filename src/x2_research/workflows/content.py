import json
import re
from datetime import timedelta

from pydantic import BaseModel, Field

from ..core.clean import domain, parse_date, stable_id
from ..core.passages import passages
from ..core.retrieval import discover, rank_distinct
from ..providers.youtube import video_url
from ..schemas import Blueprint, Content, Moment
from ..templates.prompts import VIDEO, VIDEO_RELEVANCE, WEB_CONTENT


class Relevance(BaseModel):
    relevant_ids: list[str]


class WebDescription(BaseModel):
    relevant: bool
    topic_evidence: str | None = Field(default=None, max_length=500)
    content_type: str | None = None
    title: str | None = None
    creator: str | None = None
    published_at: str | None = None
    date_evidence: str | None = None
    summary: str | None = None
    key_points: list[str] = Field(default_factory=list)


class PageReview(WebDescription):
    page: int = Field(ge=1, le=4, strict=True)


class PageReviews(BaseModel):
    pages: list[PageReview] = Field(max_length=4)


TOPIC_PROMPT = WEB_CONTENT + """
Require the full topic as a main subject. A passing mention is insufficient. For event requests
such as product releases, require a specific matching event, not a general overview, tutorial,
proposal or incidental reference to an older event. For every relevant row copy a short continuous
verbatim topic_evidence excerpt from the body establishing the requested topic and event.
Preserve punctuation and markup. An article's publication date does not prove a release occurred."""
RELEASE_QUERY = re.compile(r"\b(?:releases?|launched|launch|changelog)\b|新版发布|版本发布|发布公告|更新日志", re.I)
RELEASE_EVIDENCE = re.compile(
    r"\b(?:releas(?:e[ds]?|ing)|launch(?:ed|es)?|announc(?:e[ds]?|ing|ement)|changelog|"
    r"now available|(?:is|are) (?:now )?out|roll(?:ed|ing) out|ships?|shipped|veröffentlicht|erschienen)\b|"
    r"发布|發佈|正式推出|上线|更新日志|公開|リリース|출시", re.I)


def topical(topic, info, body, title=""):
    quote = " ".join((info.topic_evidence or "").split())
    event = RELEASE_QUERY.search(topic)
    if not quote or quote not in " ".join(body.split()):
        return False
    if not event:
        return True
    # An incidental release in a tutorial, general overview or history is not a release article.
    headline = title or body[:180]
    focused = RELEASE_EVIDENCE.search(headline) or (
        re.search(r"\b[vV]?\d+\.\d+", headline) and RELEASE_EVIDENCE.search(body[:420]))
    return bool(focused and RELEASE_EVIDENCE.search(quote))


def review_documents(ctx, documents):
    """Batch small sets. A missing or ambiguous ID cannot inherit another page's result."""
    for offset in range(0, len(documents), 4):
        group = documents[offset:offset + 4]
        results = {}
        if len(group) >= 3:
            batch = [dict(page=i, **data) for i, (_, _, data) in enumerate(group, 1)]
            prompt = TOPIC_PROMPT + """
Review each document separately. Use its page number unchanged. Return exactly one row per page.
Use only the text belonging to this page, including for dates and quotes. Never transfer facts.
Return relevant=false without a summary when the source cannot establish relevance and date.
For suitable sources give a concise summary and the concrete key points."""
            payload = json.dumps(batch, ensure_ascii=False)
            ctx.stats["page_batches"] = ctx.stats.get("page_batches", 0) + 1
            review = ctx.call(lambda: ctx.structured(payload, prompt, PageReviews))
            if review:
                for row in review.pages:
                    results[row.page] = row if row.page not in results else None
        for num, (page, label, data) in enumerate(group, 1):
            info = results.get(num)
            if info is None and ctx.budget.remaining and ctx.text_provider not in ctx.budget.blocked:
                info = ctx.call(lambda: ctx.structured(json.dumps(data, ensure_ascii=False), TOPIC_PROMPT, WebDescription))
            yield page, label, info


class VideoDescription(BaseModel):
    media_observed: bool
    topic: str | None = None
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


def matches(req, kind):
    if req.content_type == "all":
        return True
    if req.content_type == "short_video":
        return kind in ("short_video", "short_video_candidate")
    return kind == req.content_type


def youtube_items(req, ctx, cutoff, queued_urls):
    has_model = ctx.available_text()
    history = ctx.history
    searches = (("date", 1), ("viewCount", 1)) if history and history.previous_runs else (("viewCount", 2),)
    seen = set()
    items = []
    for order, page_count in searches:
        ctx.progress(f"YouTube search input: {req.topic} | sort={order} | after={cutoff.date()} | pages={page_count}")
        pages = ctx.youtube.search(req.topic, cutoff, max(10, req.limit * 2), order=order, pages=page_count)
        while (ids := ctx.call(lambda: next(pages, None))) is not None:
            new_ids = [code for code in ids if code not in seen]
            seen.update(new_ids)
            requested = []
            for code in new_ids:
                url = video_url(code)
                if url in queued_urls:
                    continue
                if history and history.repeated(url, history.urls):
                    ctx.candidate(url, f"YouTube · {code}", "excluded", "history")
                else:
                    requested.append(code)
                    ctx.candidate(url, f"YouTube · {code}", "found", "video_details")
            ctx.progress(f"YouTube video IDs returned in this batch: {len(ids)}")
            ctx.progress(f"YouTube details input: {len(requested)} video IDs | " + ", ".join(requested))
            videos = ctx.call(lambda: ctx.youtube.videos(requested, req.topic, ctx.now), [])
            returned_urls = {row.url for row in videos}
            for code in requested:
                url = video_url(code)
                if url not in returned_urls:
                    ctx.candidate(url, f"YouTube · {code}", "unavailable", "video_details")
            eligible = []
            for row in videos:
                if row.published_at and cutoff <= row.published_at <= ctx.now and matches(req, row.content_type):
                    eligible.append(row)
                    ctx.candidate(row.url, row.title, "checking", "relevance")
                else:
                    ctx.candidate(row.url, row.title, "excluded", "date_or_type")
            ctx.progress(f"YouTube videos matching date and type in this batch: {len(eligible)}")
            if not eligible:
                continue
            data = {"topic": req.topic, "notes": req.notes, "videos": [
                {"id": str(row.content_id), "title": row.title, "description": (row.description or "")[:500]}
                for row in eligible]}
            relevant = ctx.call(lambda: ctx.structured(
                json.dumps(data, ensure_ascii=False), VIDEO_RELEVANCE, Relevance)) if has_model else None
            if relevant is not None:
                accepted = set(relevant.relevant_ids)
                selected = [row for row in eligible if str(row.content_id) in accepted]
            else:
                # Conservative fallback for a missing or unavailable model.
                ctx.progress("Checking YouTube titles and descriptions with keywords")
                words = [word for word in re.findall(r"\w+", req.topic.casefold()) if len(word) >= 2]
                selected = [row for row in eligible if words and all(
                    word in f"{row.title} {row.description or ''}".casefold() for word in words)]
            selected_urls = {row.url for row in selected}
            for row in eligible:
                if row.url not in selected_urls:
                    ctx.candidate(row.url, row.title, "excluded", "relevance")
            items.extend(selected)
    return sorted(items, key=lambda row: (row.views is not None, row.views or 0, row.published_at), reverse=True)


def web_items(req, ctx, cutoff, queued_urls):
    if not all([ctx.available_reader(), ctx.available_text()]):
        return []
    sources = {}
    suffixes = {
        "article": ("blog article guide", "review article"),
        "discussion": ("forum discussion", "community thread"),
        "long_video": ("video full tutorial", "video guide"),
        "short_video": ("short vertical video", "short clip"),
        "all": ("article blog guide", "forum discussion"),
    }
    terms = suffixes[req.content_type]
    if ctx.history and ctx.history.previous_runs:
        alternatives = {
            "article": ("field report", "blog case study", "written tutorial"),
            "discussion": ("community Q&A", "user discussion board", "pilot experiences forum"),
            "long_video": ("video walkthrough", "flight footage breakdown", "full video review"),
            "short_video": ("vertical reel", "short-form clip", "60 second footage"),
            "all": ("field report", "community Q&A", "blog case study"),
        }
        variants = alternatives[req.content_type]
        terms = (terms[0], variants[(ctx.history.previous_runs - 1) % len(variants)])
    def eligible(page):
        if page.url in queued_urls or domain(page.url) in ("youtube.com", "youtu.be", "m.youtube.com"):
            return None
        return None if ctx.history and page.url in ctx.history.urls else page.url

    queries = [f"{req.topic} {suffix}" for suffix in terms]
    if RELEASE_QUERY.search(req.topic):
        queries = [req.topic, f"{req.topic} release announcement changelog {ctx.now.year}"]
    batches, _ = discover(ctx, queries,
                          min(20, max(6, req.limit * 2)), days=req.days, need=req.limit * 3, eligible=eligible)
    for batch in batches:
        for page in batch:
            if page.url in queued_urls:
                continue
            if domain(page.url) not in ("youtube.com", "youtu.be", "m.youtube.com"):
                if not ctx.history or not ctx.history.repeated(page.url, ctx.history.urls):
                    sources.setdefault(page.url, page)
                    ctx.candidate(page.url, page.title or domain(page.url), "found", "search_result")
                else:
                    ctx.candidate(page.url, page.title or domain(page.url), "excluded", "history")
    results = []
    mode = ctx.stats.get("search_mode", "balanced")
    review_limit = req.limit * (2 if mode == "economy" else 3)
    eligible_batches = [[page for page in batch if page.url in sources] for batch in batches]
    ranked_urls = [page.url for page in rank_distinct(eligible_batches)]
    # One bounded backfill for a poor first pass, staying inside the original list.
    extra = min(4, req.limit * 2) if mode != "economy" else 0
    candidates = ranked_urls[:review_limit]
    for rank, url in enumerate(ranked_urls[review_limit:], start=review_limit + 1):
        ctx.candidate(url, sources[url].title or domain(url), "pending", "candidate_limit",
                      rank=rank, review_limit=review_limit)
    ctx.progress(f"Web pages selected for retrieval: {len(candidates)}")
    checked, seen_bodies = 0, set()
    chunks = [candidates[i:i + 15] for i in range(0, len(candidates), 15)]
    if extra and len(ranked_urls) > review_limit:
        chunks.append(ranked_urls[review_limit:review_limit + extra])
    start = 0
    for batch in chunks:
        if start >= len(candidates):
            if len(results) >= req.limit or ctx.budget.remaining < 2:
                break
            candidates.extend(batch)
            ctx.stats["web_backfill"] = len(batch)
        ctx.progress(f"Retrieving web pages: {start + 1}-{start + len(batch)}/{len(candidates)}")
        start += len(batch)
        extracted = [page for _, page in ctx.read_urls(batch)]
        available = {page.url for page in extracted if not page.failed and page.text}
        for url in set(batch) - available:
            ctx.candidate(url, sources[url].title or domain(url), "unavailable", "page_unavailable")
        documents = []
        for page in extracted:
            if page.failed or page.url not in sources or not page.text:
                continue
            signature = (sources[page.url].title.casefold(), " ".join(page.text.split()))
            if signature in seen_bodies:
                ctx.candidate(page.url, sources[page.url].title or domain(page.url), "excluded", "duplicate_content")
                ctx.stats["duplicate_bodies"] = ctx.stats.get("duplicate_bodies", 0) + 1
                continue
            seen_bodies.add(signature)
            checked += 1
            label = sources[page.url].title or page.title or domain(page.url)
            ctx.candidate(page.url, label, "checking", "relevance")
            ctx.progress(f"Verifying webpage relevance and date: {checked} | {page.url}")
            cues = f"{req.topic} {req.notes} published posted {cutoff.year} {ctx.now.year} 发布 日期"
            spans = passages(page.text, cues, 3 if mode != "expanded" else 4)
            # A late date line can be the only usable timestamp on an article.
            if not any(str(y) in span for y in (cutoff.year, ctx.now.year) for span in spans):
                match = re.search(f"{cutoff.year}|{ctx.now.year}", page.text)
                if match:
                    spans.append(page.text[max(0, match.start()-200):match.end()+200])
            data = {"topic": req.topic, "notes": req.notes, "title": sources[page.url].title,
                    "body": "\n[…]\n".join(spans), "url": page.url}
            documents.append((page, label, data))
        for page, label, info in review_documents(ctx, documents):
            if not info:
                ctx.candidate(page.url, label, "unavailable", "verification_unavailable")
                continue
            if (not info.relevant or info.content_type not in ("article", "discussion", "long_video", "short_video")
                    or not topical(req.topic, info, page.text, label)):
                ctx.candidate(page.url, label, "excluded", "relevance")
                continue
            when = parse_date(info.published_at)
            quote = " ".join((info.date_evidence or "").split())
            if (not matches(req, info.content_type) or not when or not cutoff <= when <= ctx.now or
                    not quote or quote not in " ".join(page.text.split()) or str(when.year) not in quote):
                ctx.candidate(page.url, label, "excluded", "date_or_type")
                continue
            title = sources[page.url].title or page.title
            if not title and info.title and info.title in page.text:
                title = info.title
            if not title:
                ctx.candidate(page.url, label, "unavailable", "page_unavailable")
                continue
            creator = info.creator if info.creator and info.creator in page.text else None
            description = "\n\n".join(part for part in (
                (info.summary or "").strip(),
                "\n".join(f"• {point.strip()}" for point in info.key_points if point.strip()),
            ) if part)
            results.append(Content(content_id=stable_id(page.url), platform="web", content_type=info.content_type,
                                   title=title, url=page.url, creator=creator, published_at=when,
                                   description=description or None, topic=req.topic, source_urls=[page.url],
                                   collected_at=ctx.now))
    return sorted({row.url: row for row in results}.values(), key=lambda row: row.published_at, reverse=True)


def watchable(item):
    return item.platform == "youtube" and 0 < (item.duration_seconds or 0) <= 1200


def analyze(item, ctx):
    metadata = {"title": item.title, "description": item.description, "topic": item.topic,
                "duration_seconds": item.duration_seconds}
    # Limit media length independently of the number of analysis calls.
    can_watch = watchable(item)
    observed = None
    if can_watch and ctx.available("gemini"):
        observed = ctx.call(lambda: ctx.structured(
            json.dumps(metadata, ensure_ascii=False), VIDEO, VideoDescription, video_url=item.url))
    if observed and observed.media_observed:
        details = observed.model_dump(exclude={"media_observed"})
        details["topic"] = details["topic"] or item.topic
        moments = {}
        for moment in observed.key_moments:
            seconds = timestamp_seconds(moment.timestamp)
            if seconds is not None and seconds <= item.duration_seconds and moment.observation.strip():
                moments.setdefault(seconds, moment)
        details["key_moments"] = [moments[seconds] for seconds in sorted(moments)]
        item.analysis_status = "video_analyzed"
        return Blueprint(content_id=item.content_id, url=item.url, analysis_status=item.analysis_status, **details)
    ctx.problem("metadata_only", "Some requested videos could not be analyzed as media; metadata-only briefs were returned.",
                "gemini" if can_watch else None)
    item.analysis_status = "metadata_only"
    return Blueprint(
        content_id=item.content_id, url=item.url, analysis_status=item.analysis_status, topic=item.topic,
        creative_insights=[f"Title only: {item.title}"] +
        ([f"Description excerpt: {item.description[:400]}"] if item.description else []),
    )


def timestamp_seconds(value):
    if not re.fullmatch(r"(?:\d+:)?\d{1,2}:[0-5]\d", value):
        return None
    total = 0
    for component in value.split(":"):
        total = total * 60 + int(component)
    return total


def workflow(req, ctx):
    if req.platform == "youtube" and req.content_type in ("article", "discussion"):
        ctx.problem("incompatible_filter", "Choose web or all to search for articles or discussions.")
        return
    cutoff = ctx.now - timedelta(days=req.days)
    queued = {}
    if ctx.history:
        queued = {
            url: row for url, row in ctx.history.queued_content.items()
            if url not in ctx.history.urls and req.platform in ("all", row.platform)
            and matches(req, row.content_type) and row.published_at and row.published_at.tzinfo is not None
            and cutoff <= row.published_at <= ctx.now
        }
    carried = sorted(queued.values(), key=lambda row: row.collected_at)[:req.limit]
    ctx.items.extend(carried)
    if carried:
        ctx.progress(f"Loading verified content from the previous queue: {len(carried)}")
        for row in carried:
            ctx.candidate(row.url, row.title, "kept", "reused_content_queue")
    remaining = req.limit - len(carried)
    youtube, web = [], []
    if remaining and req.platform in ("youtube", "all") and req.content_type not in ("article", "discussion"):
        if ctx.available("youtube"):
            if ctx.history and ctx.history.previous_runs:
                ctx.progress("Searching recent uploads and popular YouTube videos")
            else:
                ctx.progress("Searching YouTube by view count")
            youtube = youtube_items(req, ctx, cutoff, queued)
    if remaining and req.platform in ("web", "all"):
        ctx.progress("Prepare content sources")
        web = web_items(req, ctx, cutoff, queued)
    ctx.stats.update(youtube_candidates=len(youtube), web_candidates=len(web))
    if youtube:
        ctx.progress(f"YouTube videos retained before the result limit: {len(youtube)}")
    if web:
        ctx.progress(f"Web results retained before the result limit: {len(web)}")
    ctx.stats["ordering"] = "YouTube by API viewCount; web by verified date; separate platform groups"
    if req.platform == "all" and youtube and web and remaining >= 2:
        youtube_slots = min(len(youtube), max((remaining + 1) // 2, remaining - len(web)))
        ctx.items.extend(youtube[:youtube_slots] + web[:remaining - youtube_slots])
    else:
        ctx.items.extend((youtube + web)[:remaining])
    kept_urls = {row.url for row in ctx.items}
    for row in youtube + web:
        if row.url in kept_urls:
            ctx.candidate(row.url, row.title, "kept", "passed_checks")
        else:
            ctx.content_queue.append(row)
            ctx.candidate(row.url, row.title, "pending", "queued_for_next_run")
    ctx.stats["reused_queued_content"] = len(carried)
    ctx.stats["queued_content"] = len(queued) - len(carried) + len(ctx.content_queue)
    candidates = [row for row in ctx.items if row.content_type not in ("article", "discussion")]
    # Prioritize usable media for the limited analysis slots without changing results order.
    candidates.sort(key=lambda row: not watchable(row))
    ctx.stats["media_eligible"] = sum(watchable(row) for row in candidates)
    for index, row in enumerate(candidates[:req.analyze_top], 1):
        ctx.progress(f"Analyzing video {index}/{min(req.analyze_top, len(candidates))}")
        ctx.briefs.append(analyze(row, ctx))
    ctx.stats["video_analyzed"] = sum(row.analysis_status == "video_analyzed" for row in ctx.briefs)
    ctx.stats["metadata_only"] = sum(row.analysis_status == "metadata_only" for row in ctx.briefs)
