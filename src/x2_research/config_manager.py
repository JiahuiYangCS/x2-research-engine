import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from dotenv import dotenv_values

from .config import KEY_NAMES, MODEL_NAMES, Settings, config_path
from .core.http import Budget, HTTP, ProviderError
from .core.llm import DeepSeek, Gemini
from .core.locking import file_lock
from .core.search import ExternalSearch, Tavily
from .providers.hunter import BASE as HUNTER
from .providers.youtube import BASE as YOUTUBE


def restrict_file(path):
    if os.name != "nt":
        path.chmod(0o600)
        return
    user = subprocess.run(["whoami.exe", "/user", "/fo", "csv", "/nh"], capture_output=True,
                          text=True, check=True).stdout.strip()
    sid = next(csv.reader([user]))[1]
    subprocess.run(
        ["icacls.exe", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(F)", "*S-1-5-18:(F)"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )


class ConfigManager:
    def __init__(self, path=None):
        self.path = config_path(path)

    def settings(self):
        return Settings.load(self.path)

    def status(self):
        settings = self.settings()
        return {
            "config_file": str(self.path), "output_dir": str(settings.output_dir),
            "models": {"text": settings.text_model, "text_provider": settings.text_provider,
                       "gemini_text": settings.model, "video": settings.video_model, "deepseek": settings.deepseek_model},
            "services": {
                provider: {"configured": bool(settings.keys[provider]),
                           "source": "environment" if env in os.environ else
                           "local" if settings.keys[provider] else None}
                for provider, env in KEY_NAMES.items()
            },
            "video_timeout_seconds": settings.video_timeout,
            "python": sys.version.split()[0],
        }

    def update(self, changes):
        allowed = set(KEY_NAMES.values()) | set(MODEL_NAMES)
        if any(key not in allowed or (value is not None and any(ord(c) < 32 for c in value))
               for key, value in changes.items()):
            raise ValueError("Unknown configuration entry or invalid characters.")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with file_lock(self.path.with_name(self.path.name + '.lock')):
            current = dict(dotenv_values(self.path, interpolate=False, encoding="utf-8-sig"))
            for key, value in changes.items():
                if value and value.strip():
                    current[key] = value.strip()
                else:
                    current.pop(key, None)
            with tempfile.NamedTemporaryFile(
                prefix=".x2-config-", dir=self.path.parent, delete=False, mode="w", encoding="utf-8",
            ) as file:
                temp = Path(file.name)
            try:
                restrict_file(temp)
                with temp.open("w", encoding="utf-8") as file:
                    for key, value in current.items():
                        if value is not None:
                            file.write(f"{key}={json.dumps(value, ensure_ascii=False)}\n")
                os.replace(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)

    def test(self, provider="all"):
        settings = self.settings()
        providers = [p for p in KEY_NAMES if settings.keys[p]] if provider == "all" else [provider]
        budget = Budget(maximum=20)
        http = HTTP(budget)
        gemini = Gemini(settings, budget)
        result = {}
        try:
            for name in providers:
                key = settings.keys.get(name)
                if not key:
                    result[name] = {"status": "not_configured"}
                    continue
                try:
                    if name == "tavily":
                        Tavily(http, key).search_web("FPV drone", 1)
                    elif name == "gemini":
                        gemini.check()
                    elif name == "deepseek":
                        DeepSeek(settings, http).check()
                    elif name == "hunter":
                        http.json(name, "GET", HUNTER + "/account", params={"api_key": key})
                    elif name == "youtube":
                        http.json(name, "GET", YOUTUBE + "/videos",
                                  params={"part": "id", "id": "9hE5-98ZeCg", "key": key})
                    elif name in ("exa", "searxng", "vane", "brave"):
                        ExternalSearch(http, name, key).search_web("FPV drone", 1)
                    result[name] = {"status": "ok"}
                except ProviderError as exc:
                    result[name] = {"status": "failed", **exc.detail.model_dump()}
        finally:
            http.close()
            gemini.close()
        return result
