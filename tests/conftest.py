import pytest

from x2_research.config import KEY_NAMES


@pytest.fixture(autouse=True)
def isolate_config(monkeypatch, tmp_path):
    for name in (*KEY_NAMES.values(), "GEMINI_MODEL", "GEMINI_VIDEO_MODEL", "OUTPUT_DIR", "X2_VIDEO_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("X2_RESEARCH_CONFIG", str(tmp_path / ".env"))
    monkeypatch.setenv("X2_RESEARCH_HOME", str(tmp_path))
