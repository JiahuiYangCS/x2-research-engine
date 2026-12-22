"""Project the job's trace into a bounded graph of observed branches, active calls and timings."""
import json
import re
from collections import deque
from html import escape
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from .web_trace import OPERATIONS, PROVIDER_LABELS, STATUSES

# Node IDs describe observable work, not private model reasoning. The diagram
# includes optional paths. Highlighted transitions come only from this job.
NAMES = {"search": ("Web Q&A", "联网问答"), "business": ("Dealers", "经销商检索"),
         "content": ("Content", "内容检索"), "audit": ("Verification", "联网核验")}
STAGES = {
    "input": ("web_jobs.py", "Start task", "接收任务", "Start a worker for this session.", "接收当前任务并启动后台线程，切换页面也会继续。"),
    "plan": ("general.py", "Plan queries", "规划检索", "Break the question into search queries.", "根据问题、时间和限定范围生成检索词。"),
    "history": ("history.py", "Prior results", "检查历史", "Check earlier runs for duplicates.", "读取同一范围的历史记录，检查重复或可复用的结果。"),
    "focus": ("retrieval.py", "Focused", "定向检索", "Start with a narrow search. Widen it if too few candidates qualify.", "问题明确或限定单一站点时先走一条检索路径，候选不足再扩搜。"),
    "wide": ("retrieval.py", "Multi-source", "多路检索", "Assign complementary queries to available sources within budget.", "在预算内给可用来源分配不同角度的检索词，支持并行。"),
    "search": ("search.py", "Web search", "网页搜索", "Find pages using Tavily, Brave or SearXNG.", "通过 Tavily、Brave 或 SearXNG 检索候选网址。"),
    "semantic": ("search.py", "More sources", "补充来源", "Search concurrently with Exa, GPT or Vane.", "通过 Exa、GPT 或 Vane 补充来源，与左路并行。GPT 返回的链接也需回读原文。"),
    "rank": ("retrieval.py", "Fuse & rank", "融合去重", "Combine ranks, filter URLs and prioritize diverse sources.", "按各来源的名次合并结果，剔除重复网址，优先保留不同来源。"),
    "backup": ("context.py", "Retry unread", "换源补读", "Pass only unread pages to the next reader.", "仅把还没读到正文的网址交给备用服务。"),
    "follow": ("general.py", "Follow links", "站内追读", "Look for a regional directory or local business evidence on the same site.", "追读同站的地区目录或联系、提货和配送页面。"),
    "directory": ("general.py", "List names", "提取名单", "Match businesses with their local directory sections.", "定位地区栏目，按原名提取商家并保留原文附近的证据。"),
    "gap": ("general.py", "Fill gaps", "按缺口补搜", "Search a new angle for missing evidence or coverage.", "根据缺失证据或目录覆盖情况决定下一轮查什么。"),
    "read": ("context.py", "Read pages", "读取原文", "Read selected pages, using a second reader if needed.", "抓取候选网页正文，必要时换用其他可用的读取服务。"),
    "extract": ("general.py", "Find evidence", "提取证据", "Locate relevant passages and candidate answers.", "从可读网页中提取相关段落和候选回答，保留对应引文。"),
    "check": ("general.py", "Check claims", "核对引文", "Compare claims to quotes and identify gaps.", "逐项核对结论和引文，证据有缺口时可继续检索。"),
    "business": ("business.py", "Check dealers", "核验商家", "Verify business identity and local sales evidence.", "依据官网材料核验商家身份、本地经营与销售证据。"),
    "email": ("business.py", "Public email", "核查邮箱", "Look for public business addresses when needed.", "按需从官网或 Hunter 查找并验证公开商务邮箱。"),
    "video": ("content.py", "YouTube", "视频检索", "Search YouTube and read video metadata.", "检索 YouTube 视频，读取标题、日期和播放数据。"),
    "content": ("content.py", "Relevance", "筛选内容", "Check topic, date and relevance.", "按主题相关性和日期筛选视频或网页。"),
    "analyze": ("content.py", "Video review", "视频分析", "Analyze selected videos if requested.", "仅在启用视频分析时读取选定视频的画面和声音。"),
    "gpt": ("web_audit.py", "GPT search", "GPT 同题检索", "Optionally ask GPT to search independently.", "仅在同题对比时请求 GPT 独立搜索，按需比对商家名单。"),
    "fresh": ("general.py", "New search", "独立取证", "Run a new search without either answer.", "仅用原问题发起新的检索，不向检索器展示待核答案。"),
    "citations": ("audit.py", "Read citations", "回查来源", "Reopen cited pages and pool evidence.", "重新读取引用网页，从原文定位支持或反驳结论的证据。"),
    "judge": ("audit.py", "Verify claims", "逐条核验", "Check each answer against the same evidence pool.", "基于同一组证据，分批判断每条说法是否有支持或反证。"),
    "align": ("web_audit.py", "Compare", "比对差异", "Identify shared claims, omissions and disagreements.", "对齐两份答案，查找共同点、分歧和遗漏。"),
    "output": ("web_jobs.py", "Return results", "返回结果", "Collect this job's results and status.", "汇总本轮结果及完成状态，交给当前会话。"),
}
SHARED = (("search", "semantic"), ("rank",), ("read", "backup"))
ROWS = {
    "search": (("input", "plan"), ("focus", "wide"), *SHARED, ("follow", "directory"),
               ("extract", "check"), ("output", "gap")),
    "business": (("input", "history"), ("wide",), *SHARED, ("follow",), ("business", "email"), ("output",)),
    "content": (("input", "history"), ("video", "wide"), *SHARED, ("content",), ("analyze", "output")),
    "audit": (("input", "gpt"), ("fresh",), ("focus", "wide"), *SHARED,
              ("extract", "check"), ("citations", "judge"), ("align", "output")),
}
ROUTES = {k: tuple(n for row in rows for n in row) for k, rows in ROWS.items()}
# Grey routes illustrate choices. Only observed events can turn a route purple.
COMMON_PATHS = ("wide search rank read backup", "wide semantic rank")
PATHS = {
    "search": ("input plan focus search", "plan wide", "read follow extract check output",
               "read extract", "backup directory check gap wide", "read directory", "follow directory"),
    "business": ("input history wide", "read follow business email", "backup follow", "business output"),
    "content": ("input history video content analyze output", "history wide", "read content",
                "backup content", "content output"),
    "audit": ("input gpt fresh focus search", "input fresh wide", "read extract check",
              "backup extract", "check citations judge align output", "judge output"),
}
STOP = {
    "answered": ("Evidence sufficient", "已满足本轮证据要求"),
    "no_new_query": ("No new queries", "没有新的检索词"),
    "no_new_pages": ("No new readable pages", "没有新增可读网页"),
    "round_limit": ("Round limit reached", "已达轮数上限"),
    "call_limit": ("Request budget reached", "剩余请求额度不足以继续"),
    "review_failed": ("Extraction unavailable", "本轮证据提取未完成"),
    "check_failed": ("Verification unavailable", "本轮引文核对未完成"),
}


def retrieval_event(action):
    """Whitelist numeric summaries and known router decisions for both terminal and graph."""
    if action == "Prepare business sources":
        return "wide", ("Find official seller websites", "查找商家官网和销售页面")
    if action == "Prepare content sources":
        return "wide", ("Find recent web content", "查找近期公开网页")
    fields = action.split(" | ")
    op = fields[0]
    if len(fields) == 2:
        arg = fields[1]
        if op == "Retrieval stop" and arg in STOP:
            return "output", STOP[arg]
        if op == "Supplement":
            return {
                "empty": ("gap", ("Try another angle for readable pages", "未读到新正文，换角度补搜")),
                "gaps": ("gap", ("Search for missing evidence", "证据不完整，针对缺口补搜")),
                "breadth": ("gap", ("Expand directory coverage", "扩大目录覆盖，补搜其他来源")),
            }.get(arg)
        if re.fullmatch(r"[0-9]{1,6}", arg):
            return {
                "Selected pages": ("read", (f"Selected {arg} pages", f"已选出 {arg} 个网页")),
                "Target sites": ("focus", (f"Locate addresses on {arg} sites", f"限定 {arg} 个网站查找地址")),
                "Follow links": ("follow", (f"Check {arg} same-site pages", f"站内追读 {arg} 个网页")),
                "Fallback reader": ("backup", (f"Retry {arg} unread pages", f"换源补读 {arg} 个网页")),
                "Reuse candidates": ("rank", (f"Reuse {arg} candidates", f"复用 {arg} 个未读候选")),
            }.get(op)
    if len(fields) == 3 and re.fullmatch(r"[0-9]{1,6}", fields[2]):
        a, b = fields[1:]
        if op == "Retrieval route":
            if a == "focused":
                return "focus", ("Start focused", "先从限定范围查找")
            if a == "broad":
                return "wide", (f"Start with {b} sources", f"首批启用 {b} 路检索")
        if re.fullmatch(r"[0-9]{1,6}", a):
            if op == "Expand sources":
                return "wide", (f"{a}/{b} candidates · widen search", f"候选 {a}/{b}，继续扩搜")
            if op == "Rank fusion":
                return "rank", (f"{a} hits · {b} distinct URLs", f"{a} 条命中，去重后 {b} 个网址")
    return None
RESULTS = {"running": ("Running", "运行中"), "idle": ("Ready", "待命"), "success": ("Done", "已完成"),
           "partial": ("Partial", "部分完成"), "failed": ("Failed", "失败"), "cancelled": ("Cancelled", "已取消")}


class Event(NamedTuple):
    at: float
    node: str
    message: tuple[str, str]
    service: str = ""
    status: str = "step"


def _node(kind, entry, current, routed):
    action = entry.action
    if kind == "audit":
        # Legacy nested traces without routing markers stay under "fresh".
        for prefix, node in ((("正在请求 GPT", "GPT ", "已收到联网回答", "正在按商家"), "gpt"),
                             ("正在重新检索", "fresh"), (("正在回查", "引用网页回读", "正在用 Exa"), "citations"),
                             (("共用核验证据", "正在逐项"), "judge"), ("正在查找双方", "align")):
            if action.startswith(prefix):
                return node
        if not routed or current in ("citations", "judge", "align", "gpt"):
            return current
    if action.startswith(("Checking previous", "Loading verified", "Previous completed", "Reusable businesses")):
        return "history"
    if action.startswith(("Searching for official", "Searching recent public")):
        return "wide" if routed else "search"
    if action.startswith("Web search") and not routed:
        return "search"
    if action.startswith(("Extract webpage", "Exa Contents", "Retrieving", "Readable pages", "Web pages selected")):
        if current in ("follow", "backup") and action.startswith(("Extract webpage", "Exa Contents", "Readable pages")):
            return current
        return "read"
    if action.startswith(("Searching recent uploads", "Searching YouTube", "YouTube search", "YouTube details")):
        return "video"
    if action.startswith(("Checking YouTube", "Verifying webpage")):
        return "content"
    if action.startswith("Analyzing video"):
        return "analyze"
    if action.startswith(("Finding public", "Looking up a public", "Verifying a public", "Business email")):
        return "email"
    if action.startswith(("Checking candidate", "Domains with readable")):
        return "business"
    if action.startswith("Evidence check"):
        return "check"
    if action.startswith("Writing validated"):
        return "output"
    if action.startswith("Model task:"):
        fields = action.split(" | ", 3)
        purpose = fields[2] if len(fields) > 2 else ""
        return {"SearchPlan": "plan" if kind == "search" else "wide", "Review": "extract",
                "Directory": "directory" if kind == "search" else "extract", "BusinessReview": "extract",
                "Check": "check", "QuestionCheck": "check",
                "WorkedExample": "extract", "AnswerSelection": "output",
                "Relevance": "content", "WebDescription": "content", "PageReviews": "content", "VideoDescription": "analyze",
                "IdentityBatch": "business", "SalesBatch": "business"}.get(purpose, current)
    if entry.provider:
        if action.startswith("hunter_"):
            return "email"
        if action.startswith("youtube_"):
            return "video"
        if routed and action in ("exa_search", "vane_search", "vane_models", "openai_search"):
            return "semantic"
        if action.endswith("_search"):
            return "search"
        if action in ("tavily_extract", "exa_contents"):
            return current if current in ("backup", "follow") else "read"
        if action == "gemini_video":
            return "analyze"
    return current


def _message(entry, node):
    action = entry.action
    if entry.provider:
        status = STATUSES[entry.status]
        # Nested research includes several different operations on the same node.
        if node == "fresh" and action in OPERATIONS:
            status = tuple(f"{op.split(' · ')[0]} · {s}" for op, s in zip(OPERATIONS[action], status))
        return tuple(f"{s} · HTTP {entry.http_status}" for s in status) if entry.http_status else status
    if action.startswith(("GPT ", "正在请求 GPT")):
        if action.startswith("GPT 已完成"):
            return ("GPT finished a search", "GPT 已完成一次联网搜索")
        if action.startswith("GPT 正在"):
            return ("GPT is searching", "GPT 正在联网搜索")
        return ("Waiting for GPT", "等待 GPT 联网回答")
    if action.startswith("Model output validated"):
        return ("Model response validated", "模型返回格式校验通过")
    if action.startswith("Writing validated"):
        return ("Writing results", "正在写入结果文件")
    if action.startswith("Research issue"):
        return ("An issue was reported", "本阶段遇到问题，请查看终端")
    if action.startswith("正在按商家"):
        return ("Comparing dealer lists", "正在对照商家名单")
    if match := re.fullmatch(r"Evidence check \| (\d+)", action):
        return (f"Checking {match[1]} claims", f"核对 {match[1]} 条说法")
    if match := re.fullmatch(r"Readable pages \| (\d+)", action):
        return (f"Read {match[1]} pages", f"已读取 {match[1]} 个网页")
    if match := re.fullmatch(r"引用网页回读 · (\d+/\d+) 个网址取得正文", action):
        return (f"Read {match[1]} citations", f"已回读 {match[1]} 个引用网页")
    if match := re.fullmatch(r"已收到联网回答 · (\d+) 条", action):
        return (f"Received {match[1]} claims", f"已收到 {match[1]} 条对照说法")
    if action.startswith("正在逐项"):
        batch = re.search(r"\d+/\d+", action)
        if batch:
            return (f"Batch {batch[0]}", f"核验第 {batch[0]} 批")
    return STAGES[node][1:3]


class FlowLog:
    """Called under Job.lock. Retain nodes even after the terminal rolls over."""

    def __init__(self, kind):
        self.kind = kind
        first = Event(0, "input", ("Task submitted", "任务已提交"))
        self.events = deque([first], maxlen=180)
        self.latest = {"input": first}
        self.edges = set()
        self.round = 0
        self.batch = None
        self.providers = {}
        self.summaries = {}
        self.pending = {}
        self.calls = 0
        self.fork = None
        self.lanes = set()
        self.routed = False

    def observe(self, elapsed, entry):
        previous = self.events[-1].node
        decision = retrieval_event(entry.action)
        node = decision[0] if decision else _node(self.kind, entry, previous, self.routed)
        if self.kind == "audit" and node == "output":
            node = previous
        if self.kind == "audit" and node == "follow":
            node = "read"
        if self.kind == "audit" and node == "gap":
            node = "fresh"
        if node not in ROUTES[self.kind]:
            return
        message = decision[1] if decision else _message(entry, node)
        if (decision and decision[0] == node) or entry.action.startswith("Evidence check | "):
            self.summaries[node] = message
        if match := re.match(r"(?:Search|Sales Agent) round (\d+)", entry.action):
            self.round = int(match[1])
            message = (f"Search round {self.round}", f"第 {self.round} 轮检索")
        elif node == previous and not entry.provider and message == STAGES[node][1:3]:
            return
        if node in ("focus", "wide") and decision:
            self.fork = node
            self.routed = True
        if node in ("search", "semantic") and self.fork and entry.provider:
            self.edges.add((self.fork, node))
            self.lanes.add(node)
        elif node == "rank" and self.lanes:
            self.edges.update((lane, node) for lane in self.lanes)
            self.lanes.clear()
            self.fork = None
        elif previous != node:
            self.edges.add((previous, node))
        if previous != node:
            self.batch = None
        if node == "judge" and entry.action.startswith("正在逐项"):
            self.batch = message
        if self.batch and entry.provider:
            message = tuple(f"{batch} · {s}" for batch, s in zip(self.batch, message))
        service = PROVIDER_LABELS.get(entry.provider, "")
        if service:
            self.providers[node] = service
        event = Event(round(elapsed, 2), node, message, service, entry.status)
        if entry.provider:
            key = (entry.provider, entry.sequence)
            if entry.status == "running":
                self.pending[key] = event
                self.calls += 1
            else:
                self.pending.pop(key, None)
        self.latest[node] = event
        self.events.append(event)


def _view(kind, job, tr):
    nodes = {key: [tr(*STAGES[key][1:3]), STAGES[key][0], tr(*STAGES[key][3:])] for key in ROUTES[kind]}
    name = tr(*NAMES[kind])
    paths = [path.split() for path in COMMON_PATHS + PATHS[kind]]
    if kind == "business":
        nodes["follow"][1] = "business.py"
    view = dict(kind=kind, name=name, nodes=nodes, rows=ROWS[kind], paths=paths, state="idle", id=kind,
                events=[], latest={}, edges=[], providers={}, summaries={}, elapsed=0, running=[], calls=0)
    if job:
        def row(event):
            return [event.at, event.node, tr(*event.message), event.service, event.status]

        with job.lock:
            flow = job.flow
            events = [row(e) for e in flow.events]
            latest = {node: row(e) for node, e in flow.latest.items()}
            edges = sorted(flow.edges)
            view["providers"] = flow.providers.copy()
            view["summaries"] = {node: tr(*summary) for node, summary in flow.summaries.items()}
            number = flow.round
            done = job.done.is_set()
            view["calls"] = flow.calls
            if not done:
                view["running"] = [row(event) for event in flow.pending.values()]
            elapsed = round((job.finished if done else monotonic()) - job.started, 2)
        state = "running"
        if done:
            state = "failed" if job.error else getattr(job.result, "status", "success")
            final = events[-1][1] if job.error else "output"
            if events[-1][1] != final:
                edges.append((events[-1][1], final))
            message = tr(*RESULTS[state])
            if kind != "audit" and job.result is not None:
                count = len(job.result.items)
                if job.result.stats.get("intent") == "directory":
                    message += tr(f" · {count} directory leads", f" · {count} 个目录候选")
                elif target := job.result.stats.get("requested_businesses"):
                    message += tr(f" · {count}/{target} businesses", f" · 去重后 {count}/{target} 家")
                else:
                    message += tr(f" · {count} results", f" · {count} 条结果")
            latest[final] = [elapsed, final, message, "", state]
            events.append(latest[final])
        view.update(state=state, id=str(job.started), events=events, latest=latest,
                    edges=edges, elapsed=elapsed, round=number)
    view["label"] = tr(*RESULTS[view["state"]])
    return view


def flow_data(ordered, section, tr):
    """Auto-follow a running task, including an audit launched inside Q&A."""
    active = [j for j in ordered if not j.done.is_set()]
    relevant = [j for j in ordered if section in (j.kind, j.origin)]
    focus = next((j for j in active if j in relevant), None)
    if focus is None:
        focus = next(iter(active or relevant), None)
    kind = section if section in ROUTES else "business"
    if focus:
        kind = focus.kind
    elif section not in ROUTES and ordered:
        kind = ordered[0].kind
    views = [_view(j.kind, j, tr) for j in ordered]
    if not any(v["kind"] == kind for v in views):
        views.append(_view(kind, None, tr))
    return dict(views=views, focus=kind, section=section if section in ROUTES else "", zh=tr(False, True))


def flow_style():
    style = Path(__file__).with_suffix(".css").read_text(encoding="utf-8-sig")
    return f"""<style>{style}</style><div class="x2-flow-root">
<aside class="xf-panel"><div class="xf-header"><div class="xf-line">
<strong></strong><span class="xf-state"></span><button type="button" class="xf-history" aria-controls="xf-events"></button>
</div><div class="xf-line xf-meta">
<span></span><select></select><time></time></div></div>
<div class="xf-stage"><div class="xf-board"></div></div><div class="xf-records" id="xf-events" hidden></div>
<div class="xf-info"><div class="xf-line"><strong></strong><button class="xf-latest"></button></div>
<div class="xf-detail"></div><div class="xf-by"></div></div></aside>
</div>"""


def flow_markup(ordered, section, tr):
    # Untrusted prompts, URLs and provider payloads never enter this projection.
    data = json.dumps(flow_data(ordered, section, tr), ensure_ascii=False, separators=(",", ":"))
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8-sig")
    return f'<span hidden class="x2-flow-data" data-value="{escape(data)}"></span><script>{script}</script>'
