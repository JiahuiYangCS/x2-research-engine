"""Bounded, evidence-driven query planning for Sales Agent."""
import json
from collections import Counter

from pydantic import Field

from ..core.search import queries
from ..schemas import Label, Model


class SearchPlan(Model):
    queries: list[Label] = Field(min_length=1, max_length=3)


def permitted(agent, host):
    def matches(entries):
        return any(host == h or host.endswith("." + h) for h in entries)
    return not agent or (not matches(agent.blocked_domains) and
                         (not agent.allowed_domains or matches(agent.allowed_domains)))


def no_permitted_domains(agent):
    return bool(agent.allowed_domains) and not any(permitted(agent, host) for host in agent.allowed_domains)


PLAN = (
    "Plan web searches for local sales partners. Return 1-3 different short public web queries "
    "in the market language and English. Respect country, industry, business type and goal. "
    "Use rejection reasons and already verified brands to change direction. Seek new companies "
    "with stronger local sales evidence. Do not repeat previous queries or include private details. "
    "Only return queries, never claims about a business."
)


def research_rounds(req, ctx, review):
    agent = req.agent
    ctx.budget.maximum = agent.max_calls
    seen = {}
    ctx.stats.update(agent_rounds=0, agent_stop="round_limit")
    if no_permitted_domains(agent):
        ctx.stats["agent_stop"] = "domain_conflict"
        ctx.problem("domain_conflict", "允许的域名已全部被排除，请调整域名条件。")
        return
    for number in range(1, agent.rounds + 1):
        feedback = {
            "country": req.country, "industry": req.industry, "business_type": req.business_type,
            "goal": agent.goal, "domains": agent.allowed_domains, "previous_queries": list(seen.values()),
            "remaining": req.limit - len(ctx.items),
            "verified_domains": [host for host, (state, _) in ctx.candidate_outcomes.items() if state == "kept"],
            "evidence_gaps": [{"domain": host, "reason": reason} for host, (state, reason)
                              in ctx.candidate_outcomes.items() if reason.startswith("missing_")][:12],
            "rejections": Counter(reason for state, reason in ctx.candidate_outcomes.values()
                                  if state in ("excluded", "unavailable")),
            "verified_brands": sorted({b for item in ctx.items for b in item.brands})[:20],
        }
        ctx.progress(f"Sales Agent round {number} | remaining={feedback['remaining']} | gaps={dict(feedback['rejections'])}")
        plan = ctx.call(lambda: ctx.structured(json.dumps(feedback, ensure_ascii=False), PLAN, SearchPlan))
        candidates = plan.queries if plan else []
        batch = []
        for group in (candidates, queries(req.country, req.industry, req.business_type, number - 1)):
            for query in group:
                query = " ".join(query.split())
                if query.casefold() not in seen:
                    seen[query.casefold()] = query
                    batch.append(query)
                if len(batch) == 3:
                    break
            if batch:
                break
        if ctx.budget.attempts.total() >= agent.max_calls:
            ctx.stats["agent_stop"] = "call_limit"
            ctx.problem("request_limit", "Job request limit reached.")
            break
        if not batch:
            ctx.stats["agent_stop"] = "no_new_query"
            break
        ctx.stats["agent_queries"] = len(seen)
        ctx.stats["agent_rounds"] = number
        review(batch)
        if len(ctx.items) >= req.limit:
            ctx.stats["agent_stop"] = "target_reached"
            break
        if ctx.budget.attempts.total() >= agent.max_calls:
            ctx.stats["agent_stop"] = "call_limit"
            ctx.problem("request_limit", "Job request limit reached.")
            break
    ctx.stats["multi_page_dealers"] = sum(row["pages"] > 1 for row in ctx.sales_evidence)
    ctx.progress("Sales Agent stopped | " + ctx.stats["agent_stop"])
