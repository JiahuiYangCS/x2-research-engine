"""Start the native Windows services installed under the user's profile."""
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from x2_research.config import Settings
from x2_research.config_manager import restrict_file

BASE = Path.home() / ".x2-research/services"
DATA = BASE / "runtime"
NODE = BASE / "node-v22.22.0-win-x64/node.exe"
PY = BASE / "searenv/Scripts/python.exe"


def configure():
    settings = Settings.load()
    target = DATA / "data/config.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not settings.keys["deepseek"]:
        raise SystemExit("Configure DEEPSEEK_API_KEY first.")
    if target.exists():
        cfg = json.loads(target.read_text(encoding="utf8"))
        if not any(p["id"] == "x2-chat" for p in cfg["modelProviders"]):
            raise SystemExit("Custom Vane config preserved. Configure it manually.")
    else:
        cfg = dict(version=1, setupComplete=True, preferences={}, personalization={},
                   search={"searxngURL": "http://127.0.0.1:8888"}, modelProviders=[
                       dict(id="x2-chat", name="DeepSeek", type="openai", hash="x2-chat", embeddingModels=[])
                   ])
        target.touch(exist_ok=False)
    restrict_file(target)
    for provider in cfg["modelProviders"]:
        if provider["id"] == "x2-chat":
            provider.update(config={"baseURL": "https://api.deepseek.com", "apiKey": settings.keys["deepseek"]},
                            chatModels=[{"key": settings.deepseek_model, "name": settings.deepseek_model}])
    target.write_text(json.dumps(cfg), encoding="utf8")


def start(folder, port, args, **env):
    with socket.socket() as connection:
        if connection.connect_ex(("127.0.0.1", port)) == 0:
            return
    with (BASE / (folder + ".log.runtime")).open("wb") as log:
        subprocess.Popen(args, cwd=BASE / folder, env={**os.environ, **env},
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         creationflags=subprocess.CREATE_NO_WINDOW)


if __name__ == "__main__":
    if "--configure" in sys.argv:
        configure()
    start("searxng", 8888, [PY, "-X", "utf8", "-m", "waitress", "--listen=127.0.0.1:8888", "searx.webapp:app"],
          SEARXNG_SETTINGS_PATH=str(Path(__file__).resolve().parent / "searxng/settings.yml"),
          SEARXNG_SECRET=secrets.token_hex(32))
    start("Vane", 3000, [NODE, ".next/standalone/server.js"],
          DATA_DIR=str(DATA), HOSTNAME="127.0.0.1", PORT="3000", NEXT_TELEMETRY_DISABLED="1")
    for url in ("http://127.0.0.1:8888/healthz", "http://127.0.0.1:3000/api/providers"):
        for _ in range(25):
            try:
                response = httpx.get(url, timeout=4, trust_env=False).raise_for_status()
                if url.endswith("providers"):
                    providers = response.json()["providers"]
                    if not all(any(p.get(k) for p in providers) for k in ("chatModels", "embeddingModels")):
                        raise SystemExit("Configure Vane chat and embedding models.")
                print("Ready", url)
                break
            except httpx.HTTPError:
                time.sleep(1)
        else:
            raise SystemExit("Service unavailable at " + url)
