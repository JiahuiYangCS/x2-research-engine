"""Pass content.json and briefs.json from the same job directory."""
import json
import sys
from pathlib import Path

records, briefs = [json.loads(Path(path).read_text(encoding="utf-8")) for path in sys.argv[1:3]]
if (any(doc["schema_version"] != "1.0" or doc["task_type"] != "content" for doc in (records, briefs))
        or records["job_id"] != briefs["job_id"]):
    raise SystemExit("Incompatible contracts or mismatched job IDs")
notes = {item["content_id"]: item for item in briefs["items"]}
for item in records["items"]:
    brief = notes.get(item["content_id"])
    print(records["job_id"], item["content_id"], item["url"], brief["analysis_status"] if brief else "not_analyzed")
