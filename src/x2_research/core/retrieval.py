"""Bounded source selection and rank fusion shared by the three web workflows."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import monotonic

from .clean import domain
from .http import ProviderError


@dataclass(frozen=True)
class Lookup:
    provider: str
    query: str
    excluded: tuple


def _run_wave(ctx, wave, limit, days, allowed):
    # One request per provider in a wave. Only HTTP accounting and trace
    # callbacks are shared between workers. Merge in schedule order.
    def search(task):
        start = monotonic()
        try:
            result = ctx.search_services[task.provider].search_web(
                task.query, limit, days=days, exclude_domains=task.excluded, include_domains=allowed)
        except ProviderError as exc:
            result = exc.detail
        return result, int((monotonic() - start) * 1000)

    for task in wave:
        ctx.progress(f"Calling search service: {task.provider} | {task.query}")
        ctx.searched.add((task.provider, task.query.casefold(), task.excluded, days, tuple(allowed)))
    ctx.stats["max_parallel"] = max(ctx.stats.get("max_parallel", 0), len(wave))
    if len(wave) == 1:
        results = [search(wave[0])]
    else:
        with ThreadPoolExecutor(max_workers=len(wave), thread_name_prefix="x2-source") as pool:
            results = list(pool.map(search, wave))
    for task, (pages, elapsed) in zip(wave, results):
        name = task.provider
        times = ctx.stats.setdefault("source_ms", {})
        times[name] = times.get(name, 0) + elapsed
        if not isinstance(pages, list):
            errors = ctx.stats.setdefault("source_failures", {})
            errors[name] = errors.get(name, 0) + 1
            ctx.problem(pages.code, pages.message, pages.provider)
            if name != "tavily":
                ctx.failed_search_services.add(name)
            ctx.progress(f"Search service unavailable: {name}")
            continue
        if name == "searxng" and ctx.search_services[name].upstream_unavailable:
            ctx.stats.setdefault("source_failures", {})[name] = 1
            ctx.failed_search_services.add(name)
            ctx.stats["searxng_status"] = "upstream_unavailable"
            ctx.progress("SearXNG returned no results and reported upstream errors. Skipping remaining calls.")
        ctx.search_hits[name] += len(pages)
        for page in pages:
            ctx.search_sources[page.url].add(name)
        ctx.progress(f"Search results from {name}: {len(pages)}")
        if pages:
            ctx.progress(f"Returned links from {name}: " + ", ".join(p.url for p in pages))
        yield pages


def discover(ctx, queries, limit, *, need, eligible, focused=False, days=None,
             allowed=(), excluded=(), unfiltered_first=False, reserve=0):
    """Search complementary angles first, then only fill the remaining shortfall.

    eligible returns a diversity key (URL or host), or None for an unusable hit.
    Keep each provider's ranking intact for downstream fusion.
    """
    if not ctx.search_plan_logged:
        ctx.progress("Search plan: " + ", ".join(ctx.search_services))
        ctx.search_plan_logged = True
    mode = ctx.stats.get("search_mode", "balanced")
    one_shot = {"openai", "vane"}
    already = {k[0] for k in ctx.searched} & one_shot
    # Keep a reader and verification budget even when every index is online.
    names = [p for p in ("tavily", "exa", "openai", "brave", "searxng", "vane")
             if p in ctx.search_services and p not in ctx.failed_search_services
             and p not in ctx.budget.blocked and p not in already]
    if mode == "economy":
        focused = True
        names = [p for p in names if p not in one_shot]
    elif mode == "expanded" and "openai" in names:
        focused = False
    queries = [q for q in queries if q.strip()]
    tasks, scheduled = [], set(ctx.searched)
    for index, name in enumerate(names):
        # Rotate query assignment across providers rather than sending
        # the entire Cartesian product. Call the optional synthesizer once.
        for offset in range(min(1, len(queries)) if name in one_shot else len(queries)):
            pos = (index + offset) % len(queries)
            query = queries[pos]
            omit = () if unfiltered_first and pos == 0 else tuple(excluded)
            key = (name, query.casefold(), omit, days, tuple(allowed))
            if key not in scheduled:
                tasks.append(Lookup(name, query, omit))
                scheduled.add(key)
    batches, sent, keys = [], set(), set()
    allowance = max(len(queries), len(names)) + int(len(names) > 1)
    if mode == "economy":
        allowance = min(2, allowance)
    with ctx.budget.reserve(reserve):
        while tasks and allowance and ctx.budget.remaining:
            wave, cost = {}, 0
            width = 1 if focused and not sent else min(6 if mode == "expanded" else 4, allowance)
            for task in tasks:
                name = task.provider
                if name in ctx.failed_search_services or name in ctx.budget.blocked or name in wave:
                    continue
                weight = 2 if name == "vane" and not ctx.search_services[name].models else 1
                if cost + weight > ctx.budget.remaining:
                    continue
                wave[name] = task
                cost += weight
                if len(wave) == width:
                    break
            if not wave:
                break
            chosen = list(wave.values())
            allowance -= len(chosen)
            if sent:
                ctx.progress(f"Expand sources | {len(keys)} | {need}")
            else:
                ctx.progress(f"Retrieval route | {'focused' if focused else 'broad'} | {len(chosen)}")
            tasks = [t for t in tasks if t not in chosen]
            # Prefer a previously unused service on the fallback wave.
            sent.update(t.query.casefold() for t in chosen)
            tasks.sort(key=lambda t: (t.provider in wave, t.query.casefold() in sent))
            for pages in _run_wave(ctx, chosen, limit, days, allowed):
                batches.append(pages)
                keys.update(k for page in pages if (k := eligible(page)))
            if len(keys) >= need:
                break
    hits = sum(map(len, batches))
    distinct = len({page.url for batch in batches for page in batch})
    ctx.stats["search_urls"] = len(ctx.search_sources)
    ctx.stats["duplicate_hits"] = sum(ctx.search_hits.values()) - len(ctx.search_sources)
    ctx.stats["exclusive_urls"] = dict(Counter(next(iter(names)) for names in ctx.search_sources.values()
                                               if len(names) == 1))
    ctx.stats["search_domains"] = len({domain(u) for u in ctx.search_sources})
    ctx.progress(f"Rank fusion | {hits} | {distinct}")
    return batches, sent


def fuse(batches):
    """Reciprocal rank fusion, counting a URL at most once per result list."""
    scores, pages = Counter(), {}
    for batch in batches:
        ranked = set()
        for rank, page in enumerate(batch, 1):
            if page.url in ranked:
                continue
            ranked.add(page.url)
            scores[page.url] += 1 / (60 + rank)
            if page.url not in pages or (not pages[page.url].title and page.title):
                pages[page.url] = page
    return scores, pages


def rank_distinct(batches, *, limit=None, adjust=None):
    """Balance relevance and novelty, penalizing repeated sites and near-identical titles."""
    scores, pages = fuse(batches)
    if not scores:
        return []
    peak = max(scores.values())
    for url in scores:
        scores[url] = scores[url] / peak + (adjust(pages[url]) if adjust else 0)
    hosts = {url: domain(url) for url in pages}
    tokens = {u: set(p.title.casefold().split()) for u, p in pages.items()}
    repeated, similarity, result = Counter(), Counter(), []
    while scores and (limit is None or len(result) < limit):
        best = max(scores, key=lambda u: scores[u] / (1 + .6*repeated[hosts[u]]) - .28*similarity[u])
        del scores[best]
        repeated[hosts[best]] += 1
        result.append(pages[best])
        if len(tokens[best]) >= 2:
            for url in scores:
                common = len(tokens[best] & tokens[url])
                if common:
                    similarity[url] = max(similarity[url], common / len(tokens[best] | tokens[url]))
    return result
