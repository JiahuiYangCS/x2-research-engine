import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from . import session_keys

KEY_NAMES = {
    "tavily": "TAVILY_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "hunter": "HUNTER_API_KEY",
    "youtube": "YOUTUBE_API_KEY",
    "brave": "BRAVE_API_KEY",
    "exa": "EXA_API_KEY",
    "searxng": "SEARXNG_URL",
    "vane": "VANE_URL",
}
MODEL_NAMES = ("GEMINI_MODEL", "GEMINI_VIDEO_MODEL", "DEEPSEEK_MODEL")
DEFAULT_MODEL = "gemini-3.5-flash-lite"


def app_root() -> Path:
    override = os.environ.get("X2_RESEARCH_HOME")
    if override:
        return Path(override).expanduser().resolve()
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "INPUT").is_dir() and (checkout / "pyproject.toml").is_file():
        return checkout
    return Path.home() / ".x2-research"


def config_path(path=None) -> Path:
    return Path(path or os.environ.get("X2_RESEARCH_CONFIG") or Path.home() / ".x2-research" / ".env").expanduser().resolve()


@dataclass(repr=False)
class Settings:
    path: Path
    output_dir: Path
    keys: dict[str, str]
    model: str
    video_model: str
    video_timeout: int
    deepseek_model: str = "deepseek-flash"
    search_mode: str = "balanced"

    @property
    def text_provider(self):
        return "deepseek" if self.keys.get("deepseek") else "gemini"

    @property
    def text_model(self):
        return self.deepseek_model if self.text_provider == "deepseek" else self.model

    @classmethod
    def load(cls, path=None, output_dir=None):
        path = config_path(path)
        local = dotenv_values(path, interpolate=False, encoding="utf-8-sig") if path.is_file() else {}

        def get(name, default=""):
            return (os.environ.get(name, local.get(name)) or "").strip() or default

        if output_dir is not None:
            destination = Path(output_dir).expanduser()
        elif (configured := get("OUTPUT_DIR")):
            destination = Path(configured).expanduser()
            if not destination.is_absolute():
                destination = path.parent / destination
        else:
            destination = app_root() / "OUTPUT"
        try:
            timeout = int(get("X2_VIDEO_TIMEOUT", "180"))
        except ValueError:
            raise ValueError("X2_VIDEO_TIMEOUT must be an integer between 30 and 600.") from None
        if not 30 <= timeout <= 600:
            raise ValueError("X2_VIDEO_TIMEOUT must be between 30 and 600.")
        model = get("GEMINI_MODEL", DEFAULT_MODEL)
        visitor = session_keys.current()
        keys = {p: visitor.get(p) or get(k) for p, k in KEY_NAMES.items()}
        mode, api_key = session_keys.search_options()
        if visitor.get("openai") or api_key:
            keys["openai"] = visitor.get("openai") or api_key
        if os.getenv("X2_PC_SEARCH_PUBLIC"):
            from . import desktop_link
            if desktop_link.configured() and desktop_link.enabled.get():
                for provider in desktop_link.link.online():
                    if not keys.get(provider):
                        keys[provider] = desktop_link.MARKER
        return cls(path, destination.resolve(), keys, model,
                   get("GEMINI_VIDEO_MODEL", model), timeout, get("DEEPSEEK_MODEL", "deepseek-flash"), mode)

    def redact(self, value):
        if isinstance(value, str):
            for key in self.keys.values():
                if key:
                    value = value.replace(key, "[REDACTED]")
            return value
        if isinstance(value, dict):
            return {k: self.redact(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.redact(v) for v in value]
        return value
