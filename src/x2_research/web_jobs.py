"""Keep research workers independent of Streamlit script lifetimes."""
from collections import deque
from html import escape
from threading import Event, Lock, Thread
from time import monotonic

import streamlit as st
from pydantic import ValidationError

from . import desktop_link, session_keys
from .dealer_archive import ArchiveError
from .schemas import ResearchTraceEntry
from .web_flow import FlowLog, flow_markup, flow_style
from .web_trace import OPERATIONS, PROVIDER_LABELS, STATUSES


class Job:
    def __init__(self, kind, request):
        self.kind = kind
        self.request = request
        self.started = monotonic()
        self.finished = None
        self.done = Event()
        self.lock = Lock()
        self.entries = {}
        self.events = {}
        self.lines = deque(maxlen=120)
        self.flow = FlowLog(kind)
        self.origin = kind
        self.line_id = 0
        self.result = None
        self.error = None
        self.notice = None
        self.collected = False

    def observe(self, entry):
        with self.lock:
            snapshot = entry.model_copy()
            self.entries[entry.sequence] = snapshot
            # Completion of an older request is a new terminal event.
            self.line_id += 1
            now = monotonic()
            self.lines.append((now, self.line_id, snapshot))
            self.flow.observe(now - self.started, snapshot)

    def step(self, message):
        self.observe(ResearchTraceEntry(sequence=0, started_seconds=monotonic()-self.started,
                                        action=message, status="step"))

    def tail(self):
        with self.lock:
            return list(self.lines)

    def candidate(self, event):
        with self.lock:
            self.events[event.key] = event

    def recent(self):
        with self.lock:
            return list(self.entries.values())[-120:]

    def snapshot(self):
        with self.lock:
            return list(self.entries.values()), self.events.copy()

    def run(self, execute, data, options, archive):
        # Worker callbacks must never touch widgets or session_state.
        try:
            self.result = execute(data, trace=self.observe, candidates=self.candidate, **options)
            if archive and self.result._manifest:
                try:
                    if archive.synchronize(options["output_dir"]):
                        self.notice = "saved"
                except (ArchiveError, OSError):
                    self.notice = "failed"
        except ValidationError:
            self.error = "invalid"
        except Exception:
            # Provider exceptions can contain credential-bearing URLs.
            self.error = "failed"
        finally:
            self.finished = monotonic()
            self.done.set()


def jobs():
    return st.session_state.setdefault("research-jobs", {})


def pending(kind):
    job = jobs().get(kind)
    return job is not None and not job.collected


def collect():
    """Deliver completed jobs once on the session's UI thread, even on a different tab."""
    changed = set()
    for kind, job in jobs().items():
        if job.collected or not job.done.is_set():
            continue
        if job.result is not None:
            if kind == "audit":
                for key, value in job.result.items():
                    if value is None:
                        st.session_state.pop(key, None)
                    else:
                        st.session_state[key] = value
            elif kind == "search":
                st.session_state["search-answer"] = job.result
                st.session_state["answered-question"] = job.request["question"]
            else:
                st.session_state[f"last-{kind}"] = job.result
                st.session_state[f"trace-{kind}"] = job.events
                st.session_state[f"request-{kind}"] = job.request
                st.session_state[f"archive-notice-{kind}"] = job.notice
        job.collected = True
        changed.add(kind)
    return changed


def submit(kind, data, settings, execute, *, mock, output_dir, archive=None):
    if pending(kind):
        return
    job = Job(kind, settings.redact(data))
    jobs()[kind] = job
    options = dict(mock=mock, config=settings.path, output_dir=output_dir,
                   archive_dir=archive.output_dir if archive else None)
    args = (execute, data, options, archive)
    if mock:
        job.run(*args)
    else:
        Thread(target=session_keys.bind(desktop_link.scoped(job.run)), args=args, name=f"x2-{kind}", daemon=True).start()
        # Avoid a second render for very short jobs.
        job.done.wait(0.1)
    if not job.done.is_set():
        st.rerun()
    collect()


def submit_audit(work, *, comparing):
    if pending("audit"):
        return
    job = Job("audit", {"comparing": comparing})
    job.origin = st.session_state.get("section", "audit")
    jobs()["audit"] = job

    def worker():
        try:
            job.result = work(job)
            job.step("核验未完成，请查看页面提示" if job.error else "核验完成")
        except Exception:
            job.error = "failed"
            job.step("核验未完成，请重试")
        finally:
            job.finished = monotonic()
            job.done.set()

    Thread(target=session_keys.bind(desktop_link.scoped(worker)), name="x2-audit", daemon=True).start()
    if job.done.wait(0.1):
        collect()
    st.rerun()


def show_error(job, tr):
    if job.error == "invalid":
        st.error(tr("Check the research parameters.", "请检查检索参数。"))
    elif job.error:
        st.error(tr("The background job failed. Check configuration and retry.",
                    "后台检索失败，请检查服务配置后重试。"))


# The fragment replaces its HTML every second. Keep the reading position in
# the browser, anchored to a trace entry as the 120-line window advances.
_DOCK_SCRIPT = """
<script>
(() => {
    const dock = document.querySelector(".x2-dock");
    if (!dock) return;
    const log = dock.querySelector("pre");
    const jump = dock.querySelector("button");
    const main = dock.closest('[data-testid="stMain"]');
    if (main) {
        window.x2DockResize?.disconnect();
        const size = () => { dock.style.width = main.offsetWidth + "px"; };
        window.x2DockResize = new ResizeObserver(size);
        window.x2DockResize.observe(main);
        size();
    }
    const pos = window.x2DockPosition ??= {};
    if (pos.run !== dock.dataset.run) {
        Object.assign(pos, {run: dock.dataset.run, follow: true, left: 0});
    }
    function restore() {
        if (pos.follow) {
            log.scrollTop = log.scrollHeight;
        } else {
            const anchor = Array.from(log.children).find(el => el.dataset.row === pos.row);
            log.scrollTop = anchor ? anchor.offsetTop + pos.delta : 0;
        }
        log.scrollLeft = pos.left;
        jump.hidden = pos.follow;
    }
    log.onscroll = () => {
        if (!log.isConnected) return;
        pos.left = log.scrollLeft;
        pos.follow = log.scrollHeight - log.clientHeight - log.scrollTop <= 2;
        jump.hidden = pos.follow;
        if (!pos.follow) {
            const row = Array.from(log.children).find(el => el.offsetTop + el.offsetHeight > log.scrollTop);
            if (row) {
                pos.row = row.dataset.row;
                pos.delta = log.scrollTop - row.offsetTop;
            }
        }
    };
    jump.onclick = () => {
        pos.follow = true;
        restore();
        log.focus({preventScroll: true});
    };
    restore();
    requestAnimationFrame(() => { if (log.isConnected) restore(); });
})();
</script>
"""


def terminal(tr, sections, statuses, translate, *, default_section="business"):
    """Refresh the dock in isolation so forms on other tabs retain their input."""
    tracking = any(not j.collected for j in jobs().values())

    @st.fragment(run_every=1 if tracking else None)
    def render():
        changed = collect()
        if changed and ("audit" in changed or st.session_state.get("section") in changed or not any(pending(k) for k in jobs())):
            st.rerun()
        ordered = sorted(jobs().values(), key=lambda j: j.started, reverse=True)
        active = [j for j in ordered if not j.collected]
        visible = active or sorted(ordered, key=lambda j: j.finished or j.started, reverse=True)[:1]
        lines, labels = [], []
        for job in visible:
            name = tr(*sections[job.kind])
            if job.kind == "audit":
                name = tr("Comparison", "同题对比") if job.request.get("comparing") else tr("X2 audit", "X2 核验")
            elapsed = int((job.finished or monotonic()) - job.started)
            state = tr("Running", "运行中")
            if job.collected:
                status = "failed" if job.error else "success"
                if job.kind != "audit" and job.result is not None:
                    status = job.result.status
                state = tr(*statuses[status])
            labels.append(f"{name} · {state} · {elapsed}s")
            for timestamp, line_id, entry in job.tail():
                if entry.provider:
                    tool = PROVIDER_LABELS.get(entry.provider, entry.provider)
                    action = tr(*OPERATIONS.get(entry.action, OPERATIONS["request"]))
                    action += " · " + tr(*STATUSES[entry.status])
                    if entry.http_status:
                        action += f" HTTP {entry.http_status}"
                else:
                    tool, action = "Python", translate(entry.action)
                line = f"+{timestamp-job.started:5.1f}s  {name}  [{tool}]  {action[:400]}"
                lines.append((timestamp, job.started, line_id, line))
        title = tr("Live terminal · newest at bottom", "实时终端 · 最新在下") + "　" + "　|　".join(labels)
        log = "".join(f'<span data-row="{start}-{seq}">{escape(line)}</span>'
                      for _, start, seq, line in sorted(lines)[-120:])
        if not log:
            log = escape(tr("Starting…", "正在启动…") if active else tr("Waiting for a search", "等待检索任务"))
        run = ordered[0].started if ordered else 0
        jump = escape(tr("↓ Follow latest", "↓ 回到最新"))
        section = st.session_state.get("section") or st.query_params.get("mode", default_section)
        flow = flow_markup(ordered, section, tr)
        st.html(f"""<div class="x2-dock" data-run="{run}">
        <button type="button" hidden>{jump}</button>
        <div>{escape(title)}</div><pre tabindex="0">{log}</pre></div>""" + _DOCK_SCRIPT + flow,
                unsafe_allow_javascript=True)

    st.html("""<style>
    [data-testid="stMainBlockContainer"] {padding-bottom: max(12rem, 25vh);}
    [data-testid="stMain"] {scroll-padding-bottom: max(12rem, 25vh);}
    .x2-dock {position:fixed;bottom:0;right:0;width:100%;z-index:90;background:#142033;
        color:#f5f9ff;border-top:1px solid #435669;padding:7px 18px;font-size:13px}
    .x2-dock div {font-weight:600;color:#9cddd3;white-space:nowrap;overflow:auto}
    .x2-dock button {float:right;border:0;border-radius:4px;color:#142033;background:#9cddd3;
        padding:0 8px;cursor:pointer;font:inherit}
    .x2-dock button[hidden] {display:none!important}
    .x2-dock pre span {display:block}
    .x2-dock pre {position:relative;overflow-anchor:none;overscroll-behavior:contain;
        margin:3px 0 0;padding:0;background:transparent;color:inherit;
        white-space:pre;overflow:auto;max-height:min(110px,15vh);font:12px/1.6 Consolas,monospace}
    @media print {.x2-dock {display:none}}
    </style>""" + flow_style())
    render()
