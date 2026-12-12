"""Run with the installed wheel from a directory outside the source checkout."""
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from x2_research.core.search import queries

assert any("卸売" in query for query in queries("JP", "FPV drone", "all"))
with TemporaryDirectory(prefix="x2-wheel-output-") as destination:
    for command, expected in (("business", "dealers.json"), ("content", "briefs.json")):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "x2_research.cli", command, "--mock", "--limit", "2",
             "--json", "--output-dir", destination],
            capture_output=True, encoding="utf-8", check=True, timeout=60,
        )
        data = json.loads(result.stdout)
        assert data["is_mock"] and data["status"] == "success" and len(data["items"]) == 2
        assert (Path(data["output_dir"]) / expected).is_file()
        print(f"{command}: clean wheel CLI mock, 2 valid records")
