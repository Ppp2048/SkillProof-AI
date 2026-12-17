"""Validate local reviewer CSV against the frozen template without printing text."""

import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.schemas.annotation import validate_review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("--template", type=Path, default=Path("data/annotation/phase2_pilot_template.jsonl"))
    parser.add_argument("--allow-blank", action="store_true", help="Allow wholly unstarted rows, not partially completed rows")
    args = parser.parse_args()
    with args.template.open(encoding="utf-8") as handle:
        templates = {record["pair_id"]: record for line in handle if (record := json.loads(line))}
    seen, failures = set(), []
    csv.field_size_limit(10_000_000)
    with args.annotations.open(encoding="utf-8-sig", newline="") as handle:
        for number, review in enumerate(csv.DictReader(handle), 2):
            pair_id = review.get("pair_id")
            if pair_id not in templates or pair_id in seen:
                failures.append({"csv_row": number, "errors": ["Unknown or duplicate pair ID"]})
                continue
            seen.add(pair_id)
            errors = validate_review(review, templates[pair_id], complete=not args.allow_blank)
            if errors:
                failures.append({"csv_row": number, "errors": errors})
    missing = len(templates.keys() - seen)
    print(json.dumps({"rows_seen": len(seen), "missing_pairs": missing, "invalid_rows": len(failures),
                      "errors": failures[:20]}, indent=2))
    return 1 if failures or missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
