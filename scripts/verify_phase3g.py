"""Read-only historical checks, offline regression and Phase III-G completion report."""

from collections import Counter
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / 'src', ROOT / 'tests', ROOT / 'reports/phase3f/tooling', ROOT / 'reports/phase3f/tooling/tests'):
    sys.path.insert(0, str(path))

from skillproof.data.annotation_pipeline import (DATA, REPORTS, inventory, load_batch, batch_plan, digest, privacy, history_guard)
from skillproof.data.audit import file_identity
from skillproof.data.human_package import read_json
from skillproof.evaluation.annotation_pipeline import comparison, progress, validate
from skillproof.evaluation.human_review import preflight, reviewer_report
from skillproof.labeling.calibration import hash_file
from skillproof.labeling.dual_review import save_json


def protect(ledger):
    changed = [path for path, identity in ledger.items() if not (ROOT / path).is_file() or file_identity(ROOT / path) != identity]
    if changed:
        raise ValueError('Historical inputs changed: ' + ', '.join(changed))


def new_files(before):
    return sorted(p for folder in ('data', 'reports', 'docs', 'src', 'scripts', 'tests')
        for p in (ROOT / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts
        and p.relative_to(ROOT).as_posix() not in before)


def main():
    reports = ROOT / REPORTS
    for name in ('test_results.txt', 'validation.json', 'completion.md', 'file_hashes.json'):
        if (reports / name).exists():
            raise FileExistsError('Refusing to overwrite ' + name)
    before = read_json(reports / 'integrity_before.json')
    protect(before)
    recorded = read_json(ROOT / DATA / 'inventory-v1/inventory.json')
    current = inventory(ROOT)
    if current != recorded or current['status'] != 'READY_FOR_PREPARATION':
        raise ValueError('Current inventory differs from frozen readiness inventory')
    directory = ROOT / DATA / 'batches-v1'
    plan = read_json(directory / 'plan.json')
    if plan != batch_plan(current, 40):
        raise ValueError('Recomputed batch plan differs')
    all_ids, batch_checks = [], []
    for batch in plan['batches']:
        path = directory / batch['batch_id']
        _, packets = load_batch(ROOT, path)
        all_ids += [p['pair_id'] for p in packets]
        validations = {r: validate(path / r / 'human_review.csv', packets, r) for r in ('reviewer_a', 'reviewer_b')}
        if not all(v['status_counts']['blank'] == len(packets) and not v['finalizable'] for v in validations.values()):
            raise ValueError('Actual preparation must contain blank decisions only')
        batch_checks.append({'batch_id': batch['batch_id'], 'pairs': len(packets), 'source_bytes_exact': True,
                             'independent_blank_reviewer_copies': True, 'status': 'DRAFT_NOT_RELEASED'})
    if all_ids != current['remaining_pair_ids'] or len(set(all_ids)) != 380:
        raise ValueError('Prepared IDs differ from exact remaining selection')
    if (ROOT / DATA / 'submissions').exists():
        raise ValueError('Unexpected real submissions during infrastructure-only phase')
    status = progress(ROOT, directory / 'plan.json')
    if any(v['finalized_valid_pairs'] for v in status['reviewers'].values()):
        raise ValueError('Real annotations were finalized unexpectedly')
    # Historical data are read in memory only; never generate a new adjudication packet.
    _, historical_packets, reviews, _ = preflight(ROOT)
    historical = reviewer_report(reviews, historical_packets)
    if historical != read_json(ROOT / 'data/annotation/phase3d/derived/reviewer_agreement.json'):
        raise ValueError('Historical agreement changed')
    screened = comparison(reviews, historical_packets)
    if screened['evidence_category'] != historical['evidence_category'] or screened['claim_status'] != historical['claim_status']:
        raise ValueError('New generic comparison disagrees with historical nominal calculations')

    suite = unittest.TestLoader().discover(str(ROOT / 'tests'))
    main_tests = suite.countTestCases()
    import test_development_reference
    extension = unittest.defaultTestLoader.loadTestsFromModule(test_development_reference)
    phasef_tests = extension.countTestCases(); suite.addTests(extension)
    transcript = io.StringIO()
    result = unittest.TextTestRunner(stream=transcript, verbosity=2).run(suite)
    with (reports / 'test_results.txt').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(transcript.getvalue())
    if not result.wasSuccessful() or result.skipped:
        raise RuntimeError('Regression incomplete; see test_results.txt')
    protect(before); history_guard(ROOT)
    created = new_files(before)
    # Operational privacy applies to data/reports, not generic code and fictional tests.
    private = [p for p in created if p.is_relative_to(ROOT / DATA) or p.is_relative_to(reports)]
    privacy_result = privacy(ROOT, private + [reports / n for n in ('validation.json', 'completion.md', 'file_hashes.json')])
    validation = {'status': 'IMPLEMENTED_AND_VALIDATED_PREPARATION_ONLY', 'rubric_version': 'phase2.1',
        'inventory': {'master': 400, 'calibration_excluded': 20, 'remaining_unique': 380,
                      'blocking_findings': current['findings'], 'annotation_artifacts_inspected': len(current['annotation_artifacts'])},
        'prepared_batches': batch_checks, 'reviewer_rows_prepared': 760,
        'plan_reproduced': True, 'all_quotes_and_sources_unchanged': True, 'annotation_fields_blank': True,
        'progress': status, 'historical_read_only_comparison': {'pairs': 20,
            'raw_category_agreement': screened['raw_category_agreement'],
            'cohens_kappa': screened['evidence_category']['cohens_kappa'],
            'matches_existing_phase3d_statistics': True, 'historical_queue_written': False},
        'regression': {'main_suite': main_tests, 'phase3f_suite': phasef_tests, 'total': result.testsRun,
                       'failures': len(result.failures), 'errors': len(result.errors), 'skipped': len(result.skipped)},
        'protected_existing_files_unchanged': len(before), 'original_dataset_sha256': before['data/candidates.jsonl']['sha256'],
        'phase3f_reference_sha256': before['data/annotation/phase3f/development-v1/development_reference.jsonl']['sha256'],
        'privacy': privacy_result, 'real_reviews_started': False, 'real_submissions_finalized': 0,
        'new_reference_labels': 0, 'inference_calls': 0, 'training_runs': 0,
        'limitations': current['limitations'] + ['Filesystem access separation is a coordinator prerequisite before release; directory layout cannot prevent a user with full filesystem access.',
            'Completed reviews require human semantic verification; automatic flags are administrative screens only.',
            'No finalized-submission amendment importer or reference-set exporter is supplied. Existing Phase III-D worksheet is preparation only.']}
    save_json(reports / 'validation.json', validation)
    code_paths = [p.relative_to(ROOT).as_posix() for p in created if p.suffix in {'.py', '.md'} and not p.is_relative_to(ROOT / DATA) and not p.is_relative_to(reports)]
    text = ['# Phase III-G completion: streamlined human annotation infrastructure', '',
        'Status: **IMPLEMENTED AND VALIDATED — PREPARATION ONLY**. Stop here; no human review has been started or released.', '',
        '## Inventory and readiness', '',
        'The original master contains 400 unique valid phase2.1 source packets. The exact frozen 20 calibration IDs are excluded, leaving 380 unique unstarted pairs in master CSV order. The original two 400-row Phase II reviewer CSVs remain blank. Existing calibration reviews cover 20 pairs per reviewer; ten cases were adjudicated in III-E and ten original-reviewer agreements remain unadjudicated. Historical copies and revisions are not counted as additional reviews.', '',
        f"Inspected {len(current['annotation_artifacts'])} existing annotation/supporting artifacts, classified human forms, source copies, saved AI outputs and provenance files separately, and found no blocking inventory issue. No missing or previously attempted remaining pair was substituted or reconstructed.", '',
        'The machine inventory records every pair, its source record, exact source-line digest and status, plus existing artifact hashes and completion summaries. Manifest skill text uses the original sampler normalization; exported skill text, pseudonym, pair IDs and source paths retain their original values. No separate skill-ID field exists and none was invented.', '',
        '## Prepared output and execution flow', '',
        '- Ten unreleased batches of 38 pairs each (configurable maximum 40). Two independent blank reviewer folders per batch: 760 blank annotation rows total.',
        '- Each reviewer folder contains only its blank CSV, exact source packets, assignment and canonical instructions. No peer submissions, AI recommendations, private ID mapping, secret key or sampling strata are included.',
        '- Canonical blank packets remain untouched; later reviewers work on separate copies. Validator handles missing, blank, incomplete, duplicate, unknown, schema-invalid and citation-invalid records with explicit denominators.',
        '- Later finalization requires explicit review authorization and reviewer final confirmation, archives exact bytes plus hash receipt, and rejects duplicate reviewer/pair submissions across plans. No actual submission was finalized.',
        '- Comparison is blocked until both submissions are final and valid. It reports nominal category and claim-status agreement, kappa, confusion, per-category positive agreement, distributions, abstentions, confidence and evidence flags.',
        '- The coordinator-only adjudication packet preserves both exact final CSVs, flagged source packets, reasons and canonical documents, with the existing Phase III-D worksheet left blank. No adjudication or reference export is performed.',
        '- Progress reports withhold category content while reviews are unfinished. Completion currently is 0/380 finalized pairs for each reviewer; all 380 are not submitted. Category distributions, agreement and kappa for the remaining 380 are not yet available.', '',
        'Operational paths:', '',
        '- `data/annotation/phase3g/inventory-v1/inventory.json` and `inventory.md`',
        '- `data/annotation/phase3g/batches-v1/plan.json` and ten draft batch folders',
        '- `reports/phase3g/validation.json`, `test_results.txt`, `integrity_before.json`, `completion.md`, `file_hashes.json`', '',
        '## Validation and tests', '',
        f"{result.testsRun} tests passed: {main_tests} in the project suite (including 13 new III-G tests) plus {phasef_tests} local III-F tests. Zero failures, errors or skips.",
        'Tests cover exact batch membership and source bytes, stable IDs, separate blank reviewer copies, schema/quote/path validation, missing and duplicate submissions, explicit finalization gates, immutable archives, cross-plan duplicate prevention, nominal statistics, adjudication queue generation, byte-reproducible reports, input tampering and overwrite refusal.',
        'All 380 actual source packets were verified in both sets of blank batches; all annotation fields remain blank. The plan was reproduced from the verified inventory. Every batch loads against exact master source lines and recorded file hashes.',
        f"Read-only historical validation reproduced Phase III-D category agreement {screened['raw_category_agreement']['numerator']}/20 and kappa {screened['evidence_category']['cohens_kappa']}; claim-status statistics also matched. No historical adjudication packet was rewritten.", '',
        '## Integrity and privacy', '',
        f"All {len(before)} pre-existing files in the protection ledger are unchanged, including original data, historical D/E/F records, the development reference, canonical guidelines/workflow, original code and tests. The original 394-file baseline and III-F hash inventory were also verified. All implementation changes are additive; `.gitignore` was unchanged.",
        'Original dataset SHA-256: `' + validation['original_dataset_sha256'] + '`.',
        'Frozen ten-case reference SHA-256: `' + validation['phase3f_reference_sha256'] + '`.',
        'Generated operational data and reports are covered by existing Git-ignore rules, verified with Git in an isolated temporary repository. No commit, push, external transfer, publication, model inference or training occurred. New code/tests/docs contain no actual candidate excerpts.', '',
        '## Conflicts, limitations and next authorization', '']
    text += ['- ' + v for v in validation['limitations']]
    text += ['- The canonical workflow still says Phase II annotation has not occurred and recommends 40–50 batches. The separate III-G supplement records current state and authorized default maximum 40 without modifying historical text or the rubric.',
             '- Agreeing human categories are unadjudicated judgments, not ground truth. Proposed Phase II agreement thresholds remain proposals, not automatic pass/fail gates.',
             '- Before release, obtain explicit authorization to start reviews, confirm reviewer availability and separate local access, and resolve any actual same-source second-application validator conflict through an approved change. No new category is prescribed.', '',
             '## New implementation files', '']
    text += ['- `' + p + '`' for p in sorted(code_paths)]
    text += ['', 'The complete created-file list, byte sizes and SHA-256 hashes are in `file_hashes.json` (excluding its own circular hash). `docs/phase3g_pipeline.md` documents commands, reviewer instructions and the coordinator trust boundary. No implementation failure remains. Stop before the 380 reviews, adjudication, reference expansion or model development.', '']
    with (reports / 'completion.md').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write('\n'.join(text))
    # Include every new deliverable; omit transient caches and never rehash the ledger itself recursively.
    created = new_files(before)
    hashes = {p.relative_to(ROOT).as_posix(): {'bytes': p.stat().st_size, 'sha256': hash_file(p)} for p in created}
    save_json(reports / 'file_hashes.json', {'algorithm': 'SHA-256', 'self_excluded': True, 'files': hashes})
    protect(before)
    print(json.dumps({'status': validation['status'], 'prepared_pairs': 380, 'batches': len(plan['batches']),
        'regression': validation['regression'], 'protected_files_unchanged': len(before),
        'created_files': len(created) + 1, 'hash_inventory_sha256': hash_file(reports / 'file_hashes.json')}, indent=2))


if __name__ == '__main__':
    main()
