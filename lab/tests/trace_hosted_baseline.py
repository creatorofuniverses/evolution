"""Print bounded evidence from the synthetic baseline-import fixture after pytest."""
import json
import os
from pathlib import Path
import sys

import pytest

root = Path(os.environ["LAB_DIAGNOSTIC_ROOT"])
status = pytest.main(sys.argv[1:])
if status:
    for path in sorted(root.rglob("summary.json")):
        if not path.is_file():
            continue
        summary = json.loads(path.read_text())
        if summary.get("schema") != "lab-campaign-summary/1":
            continue
        print("Campaign summary:", json.dumps({
            key: summary.get(key) for key in ("exit_code", "reason", "run", "campaign", "blocker_count", "final_target")
        }, ensure_ascii=False)[:10000])
    for filename in ("campaign.log", "stderr.log", "cleanup.receipt"):
        for path in sorted(root.rglob(filename)):
            if path.is_file() and path.stat().st_size:
                print(f"Synthetic fixture {path.relative_to(root)}:")
                print(path.read_text(errors="replace")[-7000:])
    for path in sorted(root.rglob("campaign.jsonl")):
        print(f"Synthetic journal {path.relative_to(root)}:")
        rows = [json.loads(line) for line in path.read_bytes().splitlines()]
        for row in rows[-8:]:
            print(json.dumps(row, ensure_ascii=False)[:1500])
raise SystemExit(status)
