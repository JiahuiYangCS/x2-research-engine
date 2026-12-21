// The Streamlit fragment replaces the snapshot every second. Keep controls
// outside that fragment so focus, scrolling and inspection survive refreshes.
(() => {
    const root = document.querySelector(".x2-flow-root");
    const source = document.querySelector(".x2-flow-data");
    const dock = document.querySelector(".x2-dock");
    const main = root?.closest('[data-testid="stMain"]');
    if (!main || !source || !dock) return;
    const data = JSON.parse(source.dataset.value);
    const tr = (en, zh) => data.zh ? zh : en;
    const ui = window.x2Flow ??= {};
    ui.resize?.disconnect();
    if (ui.section !== data.section || ui.newest !== data.views[0].id) {
        ui.section = data.section;
        ui.newest = data.views[0].id;
        ui.kind = null;
    }
    const el = selector => root.querySelector(selector);
    const panel = el(".xf-panel"), board = el(".xf-board"), records = el(".xf-records");
    const chooser = el("select"), stage = el(".xf-stage"), info = el(".xf-info");
    const historyButton = el(".xf-history");
    const title = tr("Execution flow", "执行流程图");
    panel.lang = data.zh ? "zh-CN" : "en";
    panel.setAttribute("aria-label", title);
    el(".xf-header strong").textContent = title;
    chooser.setAttribute("aria-label", tr("Select task", "切换流程任务"));
    const options = data.views.map(v => [v.name + (v.state === "running" ? " •" : ""), v.kind]);
    if (chooser.dataset.signature !== JSON.stringify(options)) {
        chooser.dataset.signature = JSON.stringify(options);
        chooser.replaceChildren(...options.map(([name, id]) => new Option(name, id)));
    }
    chooser.hidden = data.views.length < 2;
    el(".xf-meta span").hidden = !chooser.hidden;
    const bad = e => e && ["failed", "interrupted"].includes(e[4]);
    const desc = e => [e[3], e[2]].filter(Boolean).join(" · ");
    // On a phone each branch may be only 44 px wide. Retain the full names
    // in accessible labels, tooltips and the selected step's detail panel.
    const shortNames = {
        input:"Start", plan:"Plan", focus:"Focus", wide:"Widen", search:"Search", semantic:"Exa / Vane",
        rank:"Rank", read:"Read", backup:"Retry", follow:"Links", directory:"List", extract:"Extract",
        check:"Check", gap:"Fill gaps", output:"Results", history:"History", business:"Dealers",
        email:"Email", video:"Video", content:"Match", analyze:"Review", gpt:"GPT", fresh:"New search",
        citations:"Cites", judge:"Verify", align:"Diff"
    };
    let view;

    // Draw arrows behind native, keyboard-accessible buttons. The pale routes
    // show possible calls. Only observed transitions take the accent color.
    function diagram() {
        const {kind, nodes, rows, paths, edges, latest, events, running} = view;
        const current = events.at(-1)?.[1];
        const active = new Map(running.map(e => [e[1], e]));
        if (board.dataset.kind !== kind) {
            board.dataset.kind = kind;
            const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            svg.setAttribute("class", "xf-wires");
            svg.setAttribute("aria-hidden", "true");
            board.replaceChildren(svg);
            rows.forEach((row, i) => row.forEach((key, j) => {
                const b = document.createElement("button");
                b.dataset.node = key;
                b.dataset.row = i;
                b.type = "button";
                b.style.left = (row.length === 1 ? 50 : j ? 73 : 27) + "%";
                b.style.top = 100 * (i + .5) / rows.length + "%";
                b.append(document.createElement("span"), document.createElement("small"));
                board.append(b);
            }));
        }
        const buttons = {};
        const useShortNames = !data.zh && board.clientWidth < 170;
        const hints = {
            focus: tr("Narrow scope","范围明确"), wide: tr("Broader scope","多角度 / 扩搜"),
            search: "Tavily · Brave", semantic: "Exa · Vane", rank: tr("Rank + diversity","排名与多样性"),
            read: tr("Batch read","批量取正文"), backup: tr("Unread only","仅读取失败页"),
            gap: tr("Next round","下一轮"), follow: tr("Same site","补查本站证据"),
            extract: tr("Passages","提取相关段落"), directory: tr("By region","按地区分段"),
            check: tr("Source quotes","核对原文"), plan: tr("Scope & intent","范围与意图"),
            history: tr("Check duplicates","去重与复用"), business: tr("Local sales","本地销售证据"),
            email: tr("If requested","按需核实"), video: tr("Search & filter","检索与筛选"),
            content: tr("Date & topic","日期与主题"), analyze: tr("If requested","按需分析"),
            gpt: tr("Optional","按需对照"), fresh: tr("Question only","仅使用原题"),
            citations: tr("Reopen URLs","重读原文"), judge: tr("Shared evidence","共用证据池"),
            align: tr("If comparing","对照时启用")
        };
        for (const b of board.querySelectorAll("button")) {
            const key = b.dataset.node, node = nodes[key], log = active.get(key) || latest[key];
            buttons[key] = b;
            const hot = active.size ? active.has(key) : key === current;
            const live = hot && view.state === "running";
            const gate = ["focus","wide","gap"].includes(key);
            b.className = ["xf-node",gate && "gate",log && "seen",hot && "hot",live && "live",bad(log) && "bad"].filter(Boolean).join(" ");
            b.setAttribute("aria-pressed", String(ui.inspect === key));
            b.setAttribute("aria-label", node[0]);
            b.firstChild.textContent = useShortNames ? shortNames[key] || node[0] : node[0];
            const small = b.lastChild;
            small.hidden = ["input","output"].includes(key);
            small.textContent = log?.[3] || view.providers[key] || hints[key] || node[1];
            b.title = node[0] + " · " + (log ? desc(log) : node[2]);
        }
        if (!board.offsetWidth) return;
        // On short screens, reveal a newly active step inside the rail only.
        // Leave manual scrolling alone between steps and across log refreshes.
        const key = ui.inspect || running.at(0)?.[1] || current;
        const focus = buttons[key];
        const marker = [view.id, key, stage.clientHeight].join("/");
        if (focus && stage.dataset.follow !== marker) {
            stage.dataset.follow = marker;
            const rect = focus.getBoundingClientRect(), box = stage.getBoundingClientRect();
            if (rect.top < box.top || rect.bottom > box.bottom) {
                stage.scrollTop += rect.top + rect.height / 2 - box.top - box.height / 2;
            }
        }
        const width = board.clientWidth, height = board.clientHeight;
        const svg = el(".xf-wires");
        const signature = JSON.stringify([edges, width, height, buttons.read.offsetHeight, data.zh]);
        if (svg.dataset.signature === signature) return;
        svg.dataset.signature = signature;
        svg.replaceChildren();
        function draw(tag, attrs) {
            const part = document.createElementNS(svg.namespaceURI, tag);
            for (const [key, value] of Object.entries(attrs)) part.setAttribute(key, value);
            svg.append(part);
        }
        const box = key => {
            const b = buttons[key];
            return {x:b.offsetLeft, y:b.offsetTop, w:b.offsetWidth/2, h:b.offsetHeight/2, row:+b.dataset.row};
        };
        // Orthogonal connectors use the gap between rows, or an outside
        // rail for feedback loops. Draw actual routes last at shared joins.
        const routes = new Map();
        for (const path of paths) {
            path.slice(1).forEach((k,i) => routes.set(path[i]+"/"+k, [path[i],k,false]));
        }
        for (const [a,b] of edges) routes.set(a+"/"+b, [a,b,true]);
        for (const [from,to,passed] of [...routes.values()].sort((a,b) => a[2]-b[2])) {
            const a = box(from), b = box(to);
            const color = passed ? "#7161e1" : "#b7bfd4";
            const direction = Math.sign(b.x-a.x);
            let d, x, y, angle;
            const jump = b.row < a.row || b.row-a.row > 1;
            if (a.row === b.row) {
                x = b.x - direction*(b.w+1);
                y = b.y;
                angle = -direction*90;
                d = "M"+(a.x+direction*a.w)+" "+a.y+"H"+x;
            } else if (!jump) {
                x = b.x;
                y = b.y-b.h-1;
                angle = 0;
                const mid = (a.y+a.h+y)/2;
                d = "M"+a.x+" "+(a.y+a.h)+"V"+mid+"H"+x+"V"+y;
            } else {
                const side = b.x < width*.45 ? -1 : b.x > width*.55 ? 1 : a.x < width*.5 ? -1 : 1;
                const inset = Math.min(9, width*.035);
                const rail = side < 0 ? inset : width-inset;
                const start = a.x+side*a.w;
                x = b.x+side*(b.w+1);
                y = b.y;
                angle = side*90;
                if (side*(a.x-width/2) < -5) {
                    const edge = a.y + Math.sign(b.row-a.row)*height/(2*rows.length);
                    d = "M"+a.x+" "+a.y+"V"+edge+"H"+rail;
                } else {
                    d = "M"+start+" "+a.y+"H"+rail;
                }
                d += "V"+y+"H"+x;
            }
            draw("path",{d, fill:"none",stroke:color,"stroke-width":passed?2:1.35,
                "stroke-dasharray":jump && !passed ? "4 3":"none","stroke-linejoin":"round",
                "data-route":from+"/"+to, "data-used":String(passed)});
            draw("path",{d:"M-3.2 -4.6 L0 0 L3.2 -4.6 Z",fill:color,
                transform:"translate("+x+" "+y+") rotate("+angle+")"});
        }
    }

    function showInfo() {
        const {state, events, latest, nodes, elapsed} = view;
        const focus = ui.inspect || view.running.at(0)?.[1] || events.at(-1)?.[1];
        const e = ui.event || view.running.find(item => item[1] === focus) || latest[focus];
        const running = state === "running";
        const follow = el(".xf-latest");
        follow.hidden = !ui.inspect;
        follow.textContent = tr("Follow live", "返回最新");
        const [name, file, explanation] = nodes[focus] || [];
        el(".xf-info strong").textContent = name || tr("Explore this workflow", "查看执行步骤");
        let detail = tr("Select a step for details. Purple paths show actual work.", "点击节点查看详情。浅紫为已执行，深紫为当前步骤。");
        let by = tr("Waiting for a task", "等待提交任务");
        if (focus) {
            detail = e ? desc(e) : state === "idle" ? by : running ? tr("Pending", "尚未执行") : tr("Skipped", "本轮未执行");
            if (ui.inspect) detail += " · " + explanation;
            else if (view.running.length > 1) {
                const sources = view.running.map(call => call[3]).filter(Boolean).join(" + ");
                el(".xf-info strong").textContent = tr("Parallel requests","多路并行中");
                detail = sources + tr(" · waiting for results"," · 等待各路返回");
            } else if (running && !e[3]) detail = detail === name ? explanation : detail;
            by = file;
            if (e) {
                const summary = view.summaries[focus];
                if (!ui.event && summary && !detail.includes(summary)) detail += " · " + summary;
                const seconds = Math.max(0,Math.floor(elapsed-e[0]));
                const waiting = running && !ui.event && (e[4] === "running" || focus === events.at(-1)?.[1]);
                const caption = e[4] === "running" ? tr("Waiting ", "已等待 ") : tr("Since last event ", "距上次进展 ");
                by += " · " + (waiting ? caption + seconds+"s" : "+" + e[0].toFixed(1)+"s");
            }
        }
        el(".xf-detail").textContent = detail;
        el(".xf-by").textContent = by;
    }
    function history() {
        if (!ui.history) return;
        const signature = JSON.stringify([view.id, view.events.length, view.events.at(-1), data.zh]);
        if (records.dataset.signature === signature) return;
        const sameTask = records.dataset.job === view.id;
        records.dataset.job = view.id;
        records.dataset.signature = signature;
        const pos = sameTask ? records.scrollTop : 0;
        const anchor = pos > 0 && Array.from(records.children).find(b => b.offsetTop >= pos);
        const before = anchor && anchor.offsetTop;
        const rows = view.events.slice().reverse().map(e => {
            const b = document.createElement("button");
            b.dataset.event = JSON.stringify(e);
            const stamp = document.createElement("small");
            stamp.textContent = "+" + e[0].toFixed(1) + "s";
            const label = view.nodes[e[1]][0];
            b.append(stamp, document.createTextNode(label === desc(e) ? label : label+" · "+desc(e)));
            if (bad(e)) b.className = "bad";
            b.onclick = () => inspect(e[1], e);
            return b;
        });
        records.replaceChildren(...rows);
        if (!rows.length) records.textContent = tr("No events yet", "暂无执行记录");
        const next = anchor && rows.find(b => b.dataset.event === anchor.dataset.event);
        records.scrollTop = next ? pos + next.offsetTop - before : pos;
    }
    function paint() {
        view = data.views.find(v => v.kind === (ui.kind || data.focus)) || data.views[0];
        if (ui.id !== view.id) Object.assign(ui, {id:view.id, inspect:null, event:null, history:false});
        chooser.value = view.kind;
        el(".xf-meta span").textContent = view.name;
        const status = el(".xf-state");
        status.dataset.state = view.state;
        status.textContent = view.label;
        el("time").textContent = [view.round && tr("Round "+view.round,"第 "+view.round+" 轮"),
            view.calls && tr(view.calls+" calls", view.calls+" 次请求"),Math.floor(view.elapsed)+"s"].filter(Boolean).join(" · ");
        historyButton.textContent = ui.history ? tr("Details","查看详情") : tr("Events","查看记录");
        historyButton.setAttribute("aria-expanded", String(!!ui.history));
        info.hidden = !!ui.history;
        records.hidden = !ui.history;
        diagram();
        history();
        showInfo();
    }
    function inspect(node, event=null) {
        Object.assign(ui, {kind:view.kind, history:false, inspect:node, event});
        paint();
        info.scrollTop = 0;
    }
    function size() {
        // Reserve the same space in every section, including when the sidebar is resized.
        const width = main.clientWidth;
        const rail = Math.min(390, Math.max(width * .30, Math.min(324, width * .345)));
        main.style.setProperty("--x2-rail", Math.round(rail)+"px");
        main.style.setProperty("--x2-floor",dock.offsetHeight+"px");
        if (view) diagram();
    }
    chooser.onchange = () => {ui.kind = chooser.value; paint();};
    board.onclick = event => {
        const b = event.target.closest("button");
        if (b) inspect(b.dataset.node);
    };
    historyButton.onclick = () => {ui.history = !ui.history; paint();};
    el(".xf-latest").onclick = () => {
        Object.assign(ui,{inspect:null,event:null,kind:null,history:false});
        info.scrollTop = 0;
        delete stage.dataset.follow;
        paint();
    };
    size();
    paint();
    ui.resize = new ResizeObserver(size);
    for (const target of [main, dock, stage, board]) ui.resize.observe(target);
})();
