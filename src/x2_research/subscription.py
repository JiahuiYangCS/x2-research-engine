"""Local-only ChatGPT subscription transport via the official Codex CLI."""
import json
import os
import shutil
import subprocess
import tempfile
from threading import Timer

from .audit import ASTRA, split_text


def _options():
    # Do not pass provider keys or an API billing override into the login/exec process.
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME",
               "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "PROGRAMFILES",
               "PROGRAMFILES(X86)", "COMSPEC", "CODEX_HOME", "LANG", "USERNAME", "USER",
               "HOMEDRIVE", "HOMEPATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY"}
    return dict(env={k: v for k, v in os.environ.items() if k.upper() in allowed},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def executable():
    return shutil.which("codex.exe" if os.name == "nt" else "codex")


def login_status():
    cli = executable()
    if not cli:
        return "missing"
    try:
        result = subprocess.run([cli, "login", "status"], capture_output=True, timeout=8,
                                stdin=subprocess.DEVNULL, **_options())
    except (OSError, subprocess.TimeoutExpired):
        return "error"
    if result.returncode:
        return "signed_out"
    lines = (result.stdout + b"\n" + result.stderr).lower().splitlines()
    return "chatgpt" if b"logged in using chatgpt" in lines else "other"


def login():
    # Codex opens the system browser and handles the callback itself.
    return subprocess.run([executable(), "login"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=180, **_options()).returncode == 0


def parse_events(raw, progress=None):
    searched = completed = False
    answer = ""
    for line in raw.splitlines() if isinstance(raw, (str, bytes)) else raw:
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event["type"]
        if kind in ("turn.failed", "error"):
            raise ValueError("failed")
        if event.get("model") and event["model"] != ASTRA:
            raise ValueError("model")
        if progress and kind == "turn.started":
            progress("GPT 已开始处理问题")
        if progress and kind == "item.started" and event["item"]["type"] == "web_search":
            progress("GPT 正在联网搜索")
        if kind == "turn.completed":
            completed = True
        if kind != "item.completed":
            continue
        item = event["item"]
        if item["type"] == "web_search" and item.get("status", "completed") == "completed":
            searched = True
            if progress:
                progress("GPT 已完成一次联网搜索")
        if item["type"] == "agent_message":
            answer = item["text"]
    units = split_text(answer)
    if not completed or not searched or not units or not any(u.urls for u in units):
        raise ValueError("evidence")
    return units, answer


def subscription_answer(question, *, progress=None):
    if login_status() != "chatgpt":
        raise ValueError("login")
    cmd = [executable(), "--search", "exec", "--ignore-user-config", "--ephemeral",
           "--skip-git-repo-check", "--sandbox", "read-only", "--json", "--model", ASTRA,
           "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"']
    for feature in ("shell_tool", "unified_exec", "apps", "plugins", "hooks", "multi_agent"):
        cmd.extend(["--disable", feature])
    prompt = ("Use live web search to answer the following research question in its language. "
              "Use only web search. Do not use local files or commands. Return concise factual statements, "
              "one per line, each followed by its plain source URL on the same line. No headings.\n"
              + json.dumps({"question": question}, ensure_ascii=False))
    with tempfile.TemporaryDirectory() as folder:
        if progress:
            with subprocess.Popen(cmd + ["-"], cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, **_options()) as process:
                timeout = Timer(210, process.kill)
                timeout.start()
                try:
                    process.stdin.write(prompt.encode())
                    process.stdin.close()
                    answer = parse_events(process.stdout, progress)
                    if process.wait():
                        raise ValueError("request")
                    return answer
                finally:
                    if process.poll() is None:
                        process.kill()
                    timeout.cancel()
        result = subprocess.run(cmd + ["-"], input=prompt.encode(), cwd=folder, capture_output=True,
                                timeout=210, **_options())
    if result.returncode:
        raise ValueError("request")
    return parse_events(result.stdout)
