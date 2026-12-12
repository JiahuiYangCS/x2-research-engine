"""Run with a dealers.json path. The engine package is not required."""
import json
import sys
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if data["schema_version"] != "1.0" or data["task_type"] != "business":
    raise SystemExit("Unsupported contract")
for row in data["items"]:
    print(data["job_id"], row["company_id"], row["name"], row["email_status"], row["website"])
