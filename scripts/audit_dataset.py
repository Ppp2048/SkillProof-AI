"""Run the Phase 1 local audit and write new aggregate JSON only."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.audit import audit_dataset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/candidates.jsonl"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.output.resolve() == args.input.resolve() or args.output.exists():
        parser.error("Output must be a new file distinct from the input")
    result = audit_dataset(args.input, as_of=args.as_of,
                           progress=lambda n: print(f"Audited {n:,} records", file=sys.stderr, flush=True))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False, allow_nan=False)
        handle.write("\n")
    print(f"Aggregate audit saved to {args.output}")


if __name__ == "__main__":
    main()
