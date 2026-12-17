"""Phase III-G solo-review status and completion watcher."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from skillproof.evaluation.solo_review import (  # noqa: E402
    SoloReviewError,
    finalize_if_complete,
    inspect_human_submission,
    load_expected_cases,
    read_review_workbook,
    write_solo_review_workbook,
    watch_until_complete,
)


DEFAULT_WORKBOOK = ROOT / "outputs/phase3g_solo_review_20261209/skillproof_phase3g_solo_human_review.xlsx"
DEFAULT_REPORTS = ROOT / "outputs/phase3g_solo_review_20261209/comparisons"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local Phase III-G solo human-review helper")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "status", "finalize", "watch"):
        command = commands.add_parser(name)
        command.add_argument("--workbook", type=Path, default=DEFAULT_WORKBOOK)
        command.add_argument("--output-dir", type=Path, default=DEFAULT_REPORTS)
        if name == "watch":
            command.add_argument("--interval-seconds", type=int, default=15)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "build":
            cases = load_expected_cases(ROOT)
            path = write_solo_review_workbook(args.workbook, cases)
            print(f"Created {path} with {len(cases)} blank human-label rows.")
            return 0
        if args.command == "status":
            expected = load_expected_cases(ROOT)
            records, metadata = read_review_workbook(args.workbook)
            status = inspect_human_submission(records, metadata, expected)
            print(f"Valid labels: {status['valid_labels']}/{status['assigned']} ({status['completion_percent']:.2f}%)")
            print(f"Missing labels: {status['missing_labels']}; invalid labels: {len(status['invalid_labels'])}; duplicate IDs: {len(status['duplicates'])}")
            print(f"Unknown IDs: {len(status['unknown_ids'])}; immutable-field mismatches: {len(status['immutable_mismatches'])}; formula issues: {len(status['formula_issues'])}; completion-status issues: {len(status['completion_status_issues'])}; missing timestamps: {len(status['timestamp_missing_ids'])}")
            return 0 if status["complete"] else 3
        if args.command == "finalize":
            result = finalize_if_complete(ROOT, args.workbook, args.output_dir)
        else:
            result = watch_until_complete(ROOT, args.workbook, args.output_dir, args.interval_seconds)
        if not result["complete"]:
            print("Comparison not created; all labels must be valid first.")
            return 3
        print("All human labels are valid. Comparison reports created:")
        for path in result["reports"]:
            print(path)
        return 0
    except (SoloReviewError, OSError, ValueError) as exc:
        print(f"Blocked: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
