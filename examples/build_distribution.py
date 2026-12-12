"""Package only explicit source, examples, docs and the two release artifacts."""
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parents[1]
dist = root / "dist"
with (root / "pyproject.toml").open("rb") as file:
    version = tomllib.load(file)["project"]["version"]
archives = [dist / f"x2_research_engine-{version}{suffix}" for suffix in ("-py3-none-any.whl", ".tar.gz")]
if not all(path.is_file() for path in archives):
    raise SystemExit(f"Build the wheel and sdist for {version} first.")

paths = [root / name for name in ("app.py", "README.md", "INTERFACE.md", "TUI_GUIDE.md", "DEVELOPMENT_REPORT.md", "AGENTS.md",
                                "pyproject.toml", "requirements-lock.txt", "requirements.txt", ".env.example", ".gitignore", "MANIFEST.in")]
paths.extend(root.glob("*.bat"))
allowed = {
    "src": {".py", ".json"}, "INPUT": {".json"}, "schemas": {".json"},
    "examples": {".py", ".json"}, "tests": {".py", ".json"},
    "integrations": {".md", ".toml", ".json"},
}
for folder, extensions in allowed.items():
    paths.extend(p for p in (root / folder).rglob("*") if p.is_file() and p.suffix in extensions
                 and not any(part.startswith(".") or part == "__pycache__" or part.endswith(".egg-info")
                             for part in p.relative_to(root).parts))
paths.extend([root / "OUTPUT" / ".gitkeep", *archives])
with ZipFile(dist / "X2-Research-Engine.zip", "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
    for path in sorted(paths):
        archive.write(path, Path("X2-Research-Engine") / path.relative_to(root))
