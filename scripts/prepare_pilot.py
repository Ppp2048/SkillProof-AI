"""Prepare local human annotation files; never emit candidate text to the console."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.pilot import generate_pilot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/candidates.jsonl"))
    parser.add_argument("--audit", type=Path, default=Path("reports/phase1_audit_statistics.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/annotation"))
    parser.add_argument("--size", type=int, default=400)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date(2026, 11, 30))
    parser.add_argument("--key-path", type=Path)
    args = parser.parse_args()
    result = generate_pilot(args.input, args.audit, args.output_dir, size=args.size, seed=args.seed,
                            as_of=args.as_of, key_path=args.key_path,
                            progress=lambda n: print(f"Screened {n:,} profiles", file=sys.stderr, flush=True))
    print(json.dumps({key: result[key] for key in ("sample_pairs", "sample_candidates", "sample_skills",
                                                  "coverage", "quota_shortfalls", "source_unchanged")}, indent=2))


if __name__ == "__main__":
    main()
