"""Validate individual reviews; compare only two explicitly finalized submissions."""

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import csv

from skillproof.data.annotation_pipeline import (DATA, DOCS, REVIEWERS, VERSION, csv_rows,
    jsonl, load_batch, new_directory, privacy, verify_hashes)
from skillproof.data.human_package import read_json
from skillproof.evaluation.human_review import human_agreement, citations, write_adjudication
from skillproof.labeling.calibration import hash_file
from skillproof.labeling.dual_review import save_json
from skillproof.schemas.annotation import CATEGORIES, CLAIM_STATUSES, CSV_FIELDS, REVIEW_FIELDS, validate_review


def validate(path, packets, reviewer):
    """No writes and no other reviewer's input; report incomplete and invalid rows."""
    if reviewer not in REVIEWERS:
        raise ValueError('Unknown reviewer assignment')
    expected = {p['pair_id']: p for p in packets}
    if len(expected) != len(packets) or not expected:
        raise ValueError('Assigned source IDs must be nonempty and unique')
    path = Path(path); records = []; file_errors = []
    if path.is_file():
        try:
            header, records = csv_rows(path)
            if header != list(CSV_FIELDS):
                file_errors.append('Columns/order differ from phase2.1')
        except (OSError, UnicodeError, csv.Error, ValueError):
            file_errors.append('Unreadable or malformed CSV structure')
    counts = Counter(r.get('pair_id') for r in records)
    by_id = {r.get('pair_id'): r for r in records}
    unknown = sorted(str(pid) for pid in set(counts) - set(expected))
    cases = []; valid_rows = []; citation_checks = []
    required = ('reviewer_id', 'claim_status', 'evidence_category', 'reviewer_confidence', 'reviewer_rationale')
    for pid, packet in expected.items():
        row = by_id.get(pid); errors = []
        if row is None:
            status = 'missing'
        elif counts[pid] != 1:
            status = 'duplicate'; errors = ['Duplicate pair ID; no occurrence accepted']
        elif set(row) != set(CSV_FIELDS) or any(not isinstance(v, str) for v in row.values()):
            status = 'invalid'; errors = ['Malformed record schema']
        else:
            attempted = any(row[f] != '' for f in REVIEW_FIELDS)
            errors = validate_review(row, packet, complete=False)
            if attempted and row['reviewer_id'] != reviewer:
                errors.append('Reviewer ID differs from assignment')
            if file_errors:
                errors += file_errors
            status = 'invalid' if errors else 'completed' if attempted else 'blank'
            if attempted and any(not row[f].strip() for f in required):
                status = 'incomplete'
            citation_checks.extend({'pair_id': pid, **c} for c in citations(row, packet))
            if status == 'completed':
                valid_rows.append(row)
        cases.append({'pair_id': pid, 'status': status, 'errors': errors})
    statuses = Counter(c['status'] for c in cases)
    n = len(expected); completed = len(valid_rows)
    return {'version': VERSION, 'rubric_version': 'phase2.1', 'reviewer_id': reviewer,
        'file_present': path.is_file(), 'sha256': hash_file(path) if path.is_file() else None,
        'assigned_pairs': n, 'submitted_rows': len(records), 'unique_submitted_ids': len(counts),
        'file_errors': file_errors, 'unknown_pair_ids': unknown,
        'status_counts': {s: statuses[s] for s in ('completed', 'blank', 'incomplete', 'invalid', 'missing', 'duplicate')},
        'completion': {'numerator': completed, 'denominator': n, 'fraction': completed / n},
        'category_counts_completed': {c: sum(r['evidence_category'] == c for r in valid_rows) for c in sorted(CATEGORIES)},
        'abstentions': {'numerator': sum(r['evidence_category'] == 'abstain_insufficient_evidence' for r in valid_rows), 'denominator': completed},
        'cases': cases, 'citations': citation_checks,
        'finalizable': completed == n and not unknown and not file_errors and len(records) == n,
        'semantic_correctness': 'Not established by schema or exact-quotation validation'}


def finalized_location(root, manifest, reviewer):
    return Path(root) / DATA / 'submissions' / manifest['plan_id'] / manifest['batch_id'] / reviewer


def progress(root, plan_path):
    """Coordinator completion accounting only, never expose pending judgments."""
    root, plan_path = Path(root).resolve(), Path(plan_path).resolve()
    plan = read_json(plan_path)
    totals = {r: Counter() for r in REVIEWERS}; batches = []
    for batch in plan['batches']:
        manifest, packets = load_batch(root, plan_path.parent / batch['batch_id'])
        status = {}
        for reviewer in REVIEWERS:
            folder = finalized_location(root, manifest, reviewer)
            receipt_path, submission = folder / 'receipt.json', folder / 'human_review.csv'
            valid_final = False
            if receipt_path.is_file():
                receipt = read_json(receipt_path)
                valid_final = (receipt.get('status') == 'FINALIZED' and receipt.get('reviewer_id') == reviewer
                    and receipt.get('plan_id') == manifest['plan_id'] and receipt.get('pair_ids') == manifest['pair_ids']
                    and receipt.get('batch_id') == manifest['batch_id'] and receipt.get('rubric_version') == 'phase2.1'
                    and receipt.get('confirmed_final') is True and receipt.get('later_review_authorization_attested_by_coordinator') is True
                    and submission.is_file() and receipt.get('sha256') == hash_file(submission)
                    and validate(submission, packets, reviewer)['finalizable'])
            key = 'finalized_valid_pairs' if valid_final else 'invalid_or_incomplete_archive_pairs' if folder.exists() else 'not_submitted_pairs'
            totals[reviewer][key] += len(packets)
            status[reviewer] = key
        batches.append({'batch_id': batch['batch_id'], 'pairs': len(packets), 'reviewers': status})
    return {'version': VERSION, 'plan_id': plan['plan_id'], 'prepared_pairs': 380,
        'reviewers': {r: {'assigned_pairs': 380, **{k: totals[r][k] for k in ('finalized_valid_pairs', 'invalid_or_incomplete_archive_pairs', 'not_submitted_pairs')},
            'completion_fraction': totals[r]['finalized_valid_pairs'] / 380} for r in REVIEWERS},
        'batches': batches, 'category_distributions': 'Withheld until both batch submissions are finalized; use gated compare.',
        'draft_completion_not_observed': 'Validate a reviewer-owned copy separately; absence of a final submission does not prove no work occurred.'}


def finalize(root, batch, reviewer, source, *, confirmed_final=False, reviews_authorized=False):
    """Future coordinator operation: freeze exact bytes, never replace a submission."""
    root = Path(root).resolve()
    if not confirmed_final or not reviews_authorized:
        raise ValueError('Explicit later review authorization and reviewer final-submission confirmation are required')
    manifest, packets = load_batch(root, batch)
    result = validate(source, packets, reviewer)
    if not result['finalizable']:
        raise ValueError('Submission is incomplete/invalid; validate the reviewer copy before finalization')
    target = new_directory(root, finalized_location(root, manifest, reviewer))
    original = Path(source).read_bytes()
    privacy(root, [target / 'human_review.csv', target / 'receipt.json'])
    base = root / DATA / 'submissions'; base.mkdir(parents=True, exist_ok=True)
    lock = base / '.finalization_lock'
    lock.mkdir()  # Exclusive across plans/reviewers; a stale lock needs coordinator investigation.
    try:
        ids = set(manifest['pair_ids'])
        for existing in base.rglob('receipt.json'):
            prior = read_json(existing)
            if prior['reviewer_id'] == reviewer and ids.intersection(prior['pair_ids']):
                raise ValueError('Duplicate finalized reviewer/pair assignment, including across plans')
        target.mkdir(parents=True)
        with (target / 'human_review.csv').open('xb') as stream:
            stream.write(original)
        if hash_file(target / 'human_review.csv') != result['sha256'] or hash_file(source) != result['sha256']:
            raise ValueError('Submission changed during finalization; archive incomplete, investigate')
        receipt = {'version': VERSION, 'rubric_version': 'phase2.1', 'status': 'FINALIZED',
            'plan_id': manifest['plan_id'], 'batch_id': manifest['batch_id'], 'reviewer_id': reviewer,
            'pair_ids': manifest['pair_ids'], 'sha256': result['sha256'],
            'source_path': str(Path(source).resolve()), 'finalized_utc': datetime.now(timezone.utc).isoformat(),
            'confirmed_final': True, 'later_review_authorization_attested_by_coordinator': True,
            'validation': result}
        save_json(target / 'receipt.json', receipt)
        return receipt
    finally:
        lock.rmdir()


def evidence_flags(a, b, packet):
    """Conservative administrative flags, not semantic judgments or label changes."""
    flags = []
    for field in ('claim_status', 'evidence_category'):
        if a[field] != b[field]:
            flags.append(field + '_disagreement')
    for reviewer, row in (('reviewer_a', a), ('reviewer_b', b)):
        if row['evidence_category'] == 'strongly_demonstrated':
            flags.append(reviewer + ':strong_category_review')
        if row['evidence_category'] == 'abstain_insufficient_evidence':
            flags.append(reviewer + ':abstention_review')
        if row['reviewer_confidence'] == 'low':
            flags.append(reviewer + ':low_confidence')
        if row['counterevidence_or_caveats'] or row['counterevidence_quotation']:
            flags.append(reviewer + ':recorded_caveat_or_counterevidence')
    for fields, name in ((('evidence_quotation', 'source_path', 'evidence_quotation_2', 'source_path_2'), 'different_evidence'),
                         (('task_or_contribution', 'outcome'), 'different_task_or_outcome'),
                         (('reviewer_confidence',), 'different_confidence')):
        if any(a[f] != b[f] for f in fields):
            flags.append(name)
    narratives = [' '.join(s['text'].casefold().split()) for s in packet['sources'] if s['role'] == 'narrative']
    if len(narratives) != len(set(narratives)):
        flags.append('repeated_narrative_within_packet')
    return sorted(flags)


def comparison(reviews, packets):
    """Pure reporting after finalization; stable pair IDs, independent of CSV order."""
    ids = [p['pair_id'] for p in packets]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate assigned IDs')
    ordered = {}
    for reviewer in REVIEWERS:
        rows = reviews[reviewer]; indexed = {r['pair_id']: r for r in rows}
        if len(indexed) != len(rows) or set(indexed) != set(ids):
            raise ValueError('Finalized review coverage must match assigned IDs exactly')
        ordered[reviewer] = [indexed[pid] for pid in ids]
        if any(validate_review(row, packet) or row['reviewer_id'] != reviewer for row, packet in zip(ordered[reviewer], packets)):
            raise ValueError('Only valid finalized annotations can enter comparison')
    a, b = (ordered[r] for r in REVIEWERS)
    queue = []; cases = []
    for left, right, packet in zip(a, b, packets):
        flags = evidence_flags(left, right, packet)
        differs = any(left[f] != right[f] for f in ('claim_status', 'evidence_category'))
        case = {'pair_id': packet['pair_id'], 'category_agreement': left['evidence_category'] == right['evidence_category'],
                'claim_status_agreement': left['claim_status'] == right['claim_status'], 'flags': flags,
                'status': 'awaiting_human_adjudication' if flags else 'reviewer_agreement_unadjudicated'}
        cases.append(case)
        if flags:
            queue.append({'pair_id': packet['pair_id'], 'reason': 'disagreement' if differs else 'evidence_quality_review',
                          'flags': flags, 'adjudication_status': 'NOT_ADJUDICATED'})
    category = human_agreement(a, b, 'evidence_category', sorted(CATEGORIES))
    claim = human_agreement(a, b, 'claim_status', sorted(CLAIM_STATUSES))
    n = len(ids)
    return {'version': VERSION, 'rubric_version': 'phase2.1', 'assigned_pairs': n, 'matched_completed_pairs': n,
        'completion': {r: {'numerator': n, 'denominator': n} for r in REVIEWERS},
        'missing_or_invalid_records': {r: 0 for r in REVIEWERS}, 'evidence_category': category, 'claim_status': claim,
        'raw_category_agreement': {'numerator': sum(c['category_agreement'] for c in cases), 'denominator': n},
        'reviewers': {r: {'category_counts': dict(Counter(x['evidence_category'] for x in ordered[r])),
            'confidence_counts': dict(Counter(x['reviewer_confidence'] for x in ordered[r])),
            'abstentions': {'numerator': sum(x['evidence_category'] == 'abstain_insufficient_evidence' for x in ordered[r]), 'denominator': n},
            'abstention_reasons': dict(Counter(x['abstention_reason'] for x in ordered[r] if x['abstention_reason']))} for r in REVIEWERS},
        'disagreement_pairs': sum(not c['category_agreement'] or not c['claim_status_agreement'] for c in cases),
        'adjudication_queue_pairs': len(queue), 'adjudicated_pairs': 0, 'unadjudicated_pairs': n,
        'evidence_flag_counts': dict(Counter(f for c in cases for f in c['flags'])),
        'queue': queue, 'cases': cases,
        'warning': 'Pre-adjudication nominal agreement measures consistency, not correctness or proficiency. Abstention is not an ordinal skill grade. No performance gate is inferred from Phase II proposals.'}


def compare_finalized(root, batch, output):
    """No comparison content is produced until both archived submissions are final."""
    root = Path(root).resolve(); batch = Path(batch).resolve()
    manifest, packets = load_batch(root, batch)
    locations = {r: finalized_location(root, manifest, r) for r in REVIEWERS}
    ready = {r: (p / 'receipt.json').is_file() for r, p in locations.items()}
    if not all(ready.values()):
        return {'status': 'AWAITING_BOTH_FINAL_SUBMISSIONS', 'assigned_pairs': len(packets),
                'finalized_submission_present': ready, 'comparison_released': False}
    reviews, receipts = {}, {}
    for reviewer, path in locations.items():
        receipt = read_json(path / 'receipt.json')
        if any(receipt.get(k) != v for k, v in {'reviewer_id': reviewer, 'status': 'FINALIZED',
                'plan_id': manifest['plan_id'], 'batch_id': manifest['batch_id'], 'pair_ids': manifest['pair_ids'],
                'rubric_version': 'phase2.1', 'confirmed_final': True, 'later_review_authorization_attested_by_coordinator': True}.items()):
            raise ValueError('Final submission receipt mismatch')
        verify_hashes(path, {'human_review.csv': receipt['sha256']})
        if not validate(path / 'human_review.csv', packets, reviewer)['finalizable']:
            raise ValueError('Frozen submission no longer validates')
        reviews[reviewer] = csv_rows(path / 'human_review.csv')[1]
        receipts[reviewer] = {'path': (path / 'receipt.json').relative_to(root).as_posix(),
                              'sha256': hash_file(path / 'receipt.json'), 'submission_sha256': receipt['sha256']}
    result = comparison(reviews, packets)
    result.update(batch_id=manifest['batch_id'], plan_id=manifest['plan_id'], final_submission_provenance=receipts)
    output = new_directory(root, output)
    privacy(root, [output / 'comparison.json', output / 'adjudication/worksheet.csv'])
    output.mkdir(parents=True); target = output / 'adjudication'; target.mkdir()
    save_json(output / 'comparison.json', result)
    selected = {q['pair_id'] for q in result['queue']}
    _, lines = jsonl(batch / 'reviewer_a/source_packets.jsonl')
    (target / 'source_packets.jsonl').write_bytes(b''.join(lines[p['pair_id']] for p in packets if p['pair_id'] in selected))
    save_json(target / 'queue.json', result['queue'])
    for reviewer, location in locations.items():
        (target / (reviewer + '.final.csv')).write_bytes((location / 'human_review.csv').read_bytes())
    for name in DOCS:
        (target / name).write_bytes((root / 'docs' / name).read_bytes())
    aligned = {r: {row['pair_id']: row for row in reviews[r]} for r in REVIEWERS}
    write_adjudication(target / 'worksheet.csv',
        [aligned['reviewer_a'][p['pair_id']] for p in packets if p['pair_id'] in selected],
        [aligned['reviewer_b'][p['pair_id']] for p in packets if p['pair_id'] in selected])
    (target / 'README.md').write_text('Coordinator/adjudicator only. Both independent reviews are finalized.\n'
        'The queue contains mechanical/administrative flags, not AI category recommendations.\n'
        'Review full source evidence and both exact original CSVs. All worksheet adjudicator fields are blank.\n'
        'Worksheet uses the existing Phase III-D schema, which is not a complete reference-set schema.\n'
        'No final-reference export or decision importer is provided. Do not infer uncollected assessments.\n'
        'Adjudicator identity, independence and exposure must be documented before later adjudication.\n', encoding='utf-8')
    agreement = result['evidence_category']
    report = ['# Independent human-review comparison', '', result['warning'], '',
        f"Matched completed pairs: {len(packets)}/{len(packets)}. Missing/invalid finalized records: 0.",
        f"Category agreement: {result['raw_category_agreement']['numerator']}/{len(packets)}; Cohen's kappa: {agreement['cohens_kappa']}.",
        f"Claim-status agreement: {result['claim_status']['overall_agreement']}; kappa: {result['claim_status']['cohens_kappa']}.",
        f"Disagreements: {result['disagreement_pairs']}; queued: {len(selected)}; adjudicated: 0; unadjudicated: {len(packets)}.", '',
        'The JSON contains both nominal confusion matrices, per-category positive agreement, reviewer distributions, confidence, abstentions and evidence flags. No category is treated as ordinal.', '']
    (output / 'comparison.md').write_text('\n'.join(report), encoding='utf-8', newline='\n')
    save_json(output / 'file_hashes.json', {p.relative_to(output).as_posix(): hash_file(p) for p in sorted(output.rglob('*')) if p.is_file()})
    privacy(root, [p for p in output.rglob('*') if p.is_file()])
    return result
