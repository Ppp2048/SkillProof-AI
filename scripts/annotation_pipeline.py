"""Local Phase III-G operations. Preparing packets does not authorize review."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from skillproof.data.annotation_pipeline import load_batch, write_inventory, prepare, new_directory, privacy
from skillproof.data.human_package import read_json
from skillproof.evaluation.annotation_pipeline import validate, finalize, compare_finalized, progress
from skillproof.labeling.dual_review import save_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    inventory = sub.add_parser('inventory', help='Inspect originals and write a new inventory')
    inventory.add_argument('--output', type=Path, required=True)
    prep = sub.add_parser('prepare', help='Create unreleased blank reviewer packets only')
    prep.add_argument('--inventory', type=Path, required=True)
    prep.add_argument('--output', type=Path, required=True)
    prep.add_argument('--batch-size', type=int, default=40, help='Maximum pairs per balanced batch (default 40)')
    check = sub.add_parser('validate', help='Check one reviewer copy; never reads the other submission')
    check.add_argument('--batch', type=Path, required=True)
    check.add_argument('--reviewer', choices=['reviewer_a', 'reviewer_b'], required=True)
    check.add_argument('--submission', type=Path, required=True)
    check.add_argument('--output', type=Path, help='Optional new private directory for validation.json')
    freeze = sub.add_parser('finalize', help='Future authorized operation: archive a complete final submission')
    freeze.add_argument('--batch', type=Path, required=True)
    freeze.add_argument('--reviewer', choices=['reviewer_a', 'reviewer_b'], required=True)
    freeze.add_argument('--submission', type=Path, required=True)
    freeze.add_argument('--confirmed-final', action='store_true')
    freeze.add_argument('--reviews-authorized', action='store_true')
    compare = sub.add_parser('compare', help='Coordinator only; gated on both frozen submissions')
    compare.add_argument('--batch', type=Path, required=True)
    compare.add_argument('--output', type=Path, required=True)
    status = sub.add_parser('status', help='Completion counts only; hides unfinished peer judgments')
    status.add_argument('--plan', type=Path, required=True)
    status.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'inventory':
            result = write_inventory(ROOT, args.output)
            shown = {k: result[k] for k in ('status', 'master_pairs', 'calibration_pairs', 'remaining_pairs', 'findings')}
        elif args.command == 'prepare':
            result = prepare(ROOT, args.inventory, args.output, args.batch_size)
            shown = {'status': 'DRAFT_NOT_RELEASED', 'batches': len(result['batches']),
                     'sizes': [len(b['pair_ids']) for b in result['batches']], 'plan_id': result['plan_id']}
        elif args.command == 'validate':
            _, packets = load_batch(ROOT, args.batch)
            result = validate(args.submission, packets, args.reviewer)
            if args.output:
                path = new_directory(ROOT, args.output)
                privacy(ROOT, [path / 'validation.json']); path.mkdir(parents=True)
                save_json(path / 'validation.json', result)
            shown = result
        elif args.command == 'finalize':
            result = finalize(ROOT, args.batch, args.reviewer, args.submission,
                              confirmed_final=args.confirmed_final, reviews_authorized=args.reviews_authorized)
            shown = {k: result[k] for k in ('status', 'reviewer_id', 'batch_id', 'sha256')}
        elif args.command == 'compare':
            result = compare_finalized(ROOT, args.batch, args.output)
            shown = {k: result[k] for k in ('status', 'comparison_released', 'assigned_pairs',
                'matched_completed_pairs', 'disagreement_pairs', 'adjudication_queue_pairs') if k in result}
        else:
            result = progress(ROOT, args.plan)
            if args.output:
                path = new_directory(ROOT, args.output)
                privacy(ROOT, [path / 'progress.json']); path.mkdir(parents=True)
                save_json(path / 'progress.json', result)
            shown = result
        print(json.dumps(shown, indent=2))
        if args.command == 'validate' and not result['finalizable']:
            return 1
        if args.command == 'inventory' and result['status'] == 'BLOCKED':
            return 1
        return 0
    except (ValueError, FileExistsError, FileNotFoundError, KeyError) as exc:
        print(json.dumps({'status': 'STOP', 'reason': str(exc)}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
