"""Phase III-G inventory and blank batches; never create human decisions."""

from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess

from skillproof.data.audit import file_identity, normalized
from skillproof.data.human_package import check_ignored, read_json, verified_sources
from skillproof.data.pilot import write_csv
from skillproof.labeling.calibration import hash_file
from skillproof.labeling.dual_review import save_json, stable_json
from skillproof.schemas.annotation import CSV_FIELDS, REVIEW_FIELDS, validate_review, validate_template

REVIEWERS = ('reviewer_a', 'reviewer_b')
DOCS = ('annotation_guidelines.md', 'annotation_workflow.md', 'phase2_evaluation_plan.md')
MASTER = 'data/annotation/phase2_pilot_template.jsonl'
DATA = 'data/annotation/phase3g'
REPORTS = 'reports/phase3g'
VERSION = 'phase3g.v1'


def digest(value):
    return hashlib.sha256(stable_json(value).encode('utf-8')).hexdigest()


def jsonl(path):
    records, lines = [], {}
    with Path(path).open('rb') as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                raise ValueError(f'Blank source record at {path}:{number}')
            row = json.loads(line)
            pid = row.get('pair_id')
            if not isinstance(pid, str) or pid in lines:
                raise ValueError('Missing/duplicate pair ID in ' + str(path))
            records.append(row); lines[pid] = line
    return records, lines


def csv_rows(path):
    csv.field_size_limit(10_000_000)
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        rows = list(reader)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError('Missing/duplicate CSV columns')
        if any(None in row or any(v is None for v in row.values()) for row in rows):
            raise ValueError('Missing/extra CSV cells')
        return reader.fieldnames, rows


def new_directory(root, path):
    root, path = Path(root).resolve(), Path(path).resolve()
    if not any(path.is_relative_to(root / folder) and path != root / folder for folder in (DATA, REPORTS)):
        raise ValueError('Operational output must be inside a new Phase III-G data/report directory')
    if path.exists():
        raise FileExistsError('Refusing to overwrite ' + str(path))
    return path


def privacy(root, paths):
    root = Path(root).resolve()
    result = check_ignored(root, [Path(p).resolve().relative_to(root).as_posix() for p in paths])
    tracked = subprocess.run(['git', '-C', str(root), 'ls-files', '--', DATA, REPORTS], capture_output=True, text=True)
    if tracked.returncode == 0 and tracked.stdout.strip():
        raise ValueError('Phase III-G operational files are already Git tracked')
    result.pop('tracked_phase3c_files', None)
    result['tracked_phase3g_files'] = 0
    return result


def verify_hashes(root, hashes):
    for name, expected in hashes.items():
        path = Path(root) / name
        if not path.is_file() or hash_file(path) != expected:
            raise ValueError('Protected input SHA-256 mismatch: ' + name)


def history_guard(root):
    """Verify published local completion records without running old phase writers."""
    root = Path(root)
    phasef = read_json(root / 'reports/phase3f/development-v1/validation.json')
    if phasef['status'] != 'COMPLETED_WITH_CAVEATS' or phasef['reference_pairs'] != 10:
        raise ValueError('Phase III-F is not the completed ten-case development package')
    ledger = read_json(root / 'reports/phase3f/development-v1/file_hashes.json')['files']
    verify_hashes(root, {p: v['sha256'] for p, v in ledger.items()})
    # Preserve both the original 394-file baseline and all inputs protected by III-F.
    for name in ('reports/phase3e/integrity.json', 'reports/phase3f/development-v1/integrity.json'):
        for path, expected in read_json(root / name)['protected_before'].items():
            if file_identity(root / path) != expected:
                raise ValueError('Historical protected file changed: ' + path)
    phasee = read_json(root / 'reports/phase3e/phase3e_revalidation_corrected.json')
    if phasee['status'] != 'VALIDATED_WITH_CAVEATS' or phasee['human_corrections_remaining']:
        raise ValueError('Phase III-E corrections are not complete')
    return {'phase3e': phasee['status'], 'phase3f': phasef['status'], 'historical_hashes_verified': True}


def catalog(root, templates, calibration):
    """Account for every annotation artifact without treating copies as new reviews."""
    root = Path(root); rows = []; issues = []; reviewed = set()
    for path in sorted((root / 'data/annotation').rglob('*')):
        if not path.is_file() or path.is_relative_to(root / DATA):
            continue
        relative = path.relative_to(root).as_posix()
        item = {'path': relative, 'sha256': hash_file(path), 'kind': 'supporting_artifact'}
        if 'private' in path.parts:
            item['kind'] = 'private_mapping_not_read_or_exported'
        elif path.suffix == '.csv':
            try:
                header, records = csv_rows(path)
                ids = [r.get('pair_id') for r in records]
                item.update(records=len(records), unique_ids=len(set(ids)))
                if None in ids or len(set(ids)) != len(ids) or not set(ids) <= set(templates):
                    raise ValueError('Unknown/missing/duplicate pair IDs')
                if 'reviewer_id' in header:
                    if header != list(CSV_FIELDS):
                        raise ValueError('Human CSV schema differs from phase2.1')
                    counts = Counter()
                    for row in records:
                        pid = row['pair_id']; attempted = any(row[f] != '' for f in REVIEW_FIELDS)
                        errors = validate_review(row, templates[pid], complete=False)
                        status = 'invalid' if errors else 'completed' if attempted else 'blank'
                        counts[status] += 1
                        if attempted:
                            reviewed.add(pid)
                        if errors:
                            issues.append({'path': relative, 'pair_id': pid, 'errors': errors})
                    item.update(kind='human_review_csv', completion=dict(counts))
                elif 'adjudicator_id' in header:
                    decision = 'final_evidence_category' if 'final_evidence_category' in header else 'adjudication_decision'
                    completed = [r for r in records if r.get(decision)]
                    item.update(kind='historical_adjudication_form', submitted_decisions=len(completed),
                                completion_authority='Historical copies/revisions; only III-E corrected submissions are authoritative')
                    reviewed.update(r['pair_id'] for r in completed)
                else:
                    raise ValueError('Unrecognized annotation CSV schema; manual classification required')
            except (ValueError, csv.Error, UnicodeError, KeyError, TypeError) as exc:
                item['kind'] = 'malformed_annotation_csv'
                issues.append({'path': relative, 'error': type(exc).__name__ + ': ' + str(exc)})
        elif path.suffix == '.jsonl':
            try:
                records, _ = jsonl(path)
                item['records'] = len(records)
                if records and 'sources' in records[0]:
                    for record in records:
                        validate_template(record)
                        if record != templates.get(record['pair_id']):
                            raise ValueError('Source copy differs from master packet')
                    item['kind'] = 'blank_source_packet_copy'
                elif relative.endswith('phase3f/development-v1/development_reference.jsonl'):
                    item['kind'] = 'ten_adjudicated_development_cases'
                elif relative.endswith('phase3f/development-v1/calibration_inventory.jsonl'):
                    item['kind'] = 'calibration_inventory_not_new_decisions'
                else:
                    raise ValueError('Unrecognized annotation JSONL; manual classification required')
            except (ValueError, KeyError, TypeError) as exc:
                issues.append({'path': relative, 'error': type(exc).__name__ + ': ' + str(exc)})
                item['kind'] = 'malformed_or_unrecognized_annotation_jsonl'
        elif path.name == 'result.json' and any(phase in path.parts for phase in ('phase3a', 'phase3b')):
            result = read_json(path)
            item.update(kind='saved_ai_output_not_human_review', status=result.get('status'))
        rows.append(item)
    extra = sorted(reviewed - set(calibration))
    if extra:
        issues.append({'error': 'Previously attempted/reviewed non-calibration pairs require coordinator investigation', 'pair_ids': extra})
    return rows, issues, reviewed


def inventory(root):
    root = Path(root).resolve()
    historical = history_guard(root)
    selection, _, _, dataset = verified_sources(root)
    packets, lines = jsonl(root / MASTER)
    if len(packets) != 400:
        raise ValueError('Expected the existing 400-pair Phase II master')
    for packet in packets:
        validate_template(packet)
    indexed = {p['pair_id']: p for p in packets}
    manifest = read_json(root / 'data/annotation/phase2_sampling_manifest.json')
    members = {m['pair_id']: m for m in manifest['members']}
    if len(members) != 400 or len(manifest['members']) != 400 or set(members) != set(indexed):
        raise ValueError('Sampling manifest membership mismatch')
    for pid, packet in indexed.items():
        member = members[pid]
        if member['candidate_pseudonym'] != packet['candidate_pseudonym'] or member['skill'] != normalized(packet['claimed_skill']):
            raise ValueError('Manifest candidate/normalized-skill mismatch')
    header, master_rows = csv_rows(root / 'data/annotation/phase2_pilot_template.csv')
    order = [r['pair_id'] for r in master_rows]
    if header != list(CSV_FIELDS) or len(order) != 400 or set(order) != set(indexed):
        raise ValueError('Master CSV ID/schema mismatch')
    if any(validate_review(r, indexed[r['pair_id']], complete=False) or any(r[f] for f in REVIEW_FIELDS) for r in master_rows):
        raise ValueError('Master CSV is not a matching blank source template')
    calibration = selection['pair_ids']
    if len(calibration) != 20 or len(set(calibration)) != 20 or not set(calibration) <= set(indexed):
        raise ValueError('Frozen calibration selection mismatch')
    remaining = [pid for pid in order if pid not in set(calibration)]
    files, issues, reviewed = catalog(root, indexed, calibration)
    ref, _ = jsonl(root / 'data/annotation/phase3f/development-v1/development_reference.jsonl')
    adjudicated = {r['pair_id'] for r in ref}
    if len(ref) != 10 or not adjudicated <= set(calibration):
        raise ValueError('Frozen development-reference membership mismatch')
    packet_records = {p['pair_id']: i for i, p in enumerate(packets, 1)}
    metadata = [{'pair_id': pid, 'candidate_pseudonym': indexed[pid]['candidate_pseudonym'],
        'claimed_skill': indexed[pid]['claimed_skill'], 'source_record': packet_records[pid],
        'source_line_sha256': hashlib.sha256(lines[pid]).hexdigest(),
        'source_paths': [s['path'] for s in indexed[pid]['sources']],
        'status': 'adjudicated_calibration' if pid in adjudicated else 'unadjudicated_calibration' if pid in calibration else 'previously_attempted' if pid in reviewed else 'unstarted_remaining'} for pid in order]
    paths = [MASTER, 'data/annotation/phase2_pilot_template.csv', 'data/annotation/phase2_sampling_manifest.json',
             'data/annotation/phase3a/calibration_selection.json', *(f'docs/{name}' for name in DOCS)]
    # Catalog hashes bind every pre-existing operational source, not just the master.
    hashes = {name: hash_file(root / name) for name in paths}
    hashes.update({r['path']: r['sha256'] for r in files})
    return {'version': VERSION, 'rubric_version': 'phase2.1', 'status': 'READY_FOR_PREPARATION' if not issues else 'BLOCKED',
        'master_pairs': 400, 'calibration_pairs': 20, 'adjudicated_calibration_pairs': 10,
        'remaining_pairs': len(remaining), 'remaining_pair_ids': remaining, 'pairs': metadata,
        'historical': historical, 'dataset_identity': dataset, 'source_sha256': hashes,
        'annotation_artifacts': files, 'findings': issues,
        'review_start_authorized': False, 'separate_skill_id_exists': False,
        'skill_membership_check': 'Existing manifest uses normalized skill text; exported claimed_skill remains exact.',
        'limitations': ['Pseudonymization is not anonymization.',
            'Canonical workflow contains historical Phase II status and 40–50 batch guidance; phase III-G defaults to maximum 40.',
            'Unchanged validator requires a distinct source path for a second application without an outcome; prose rubric may allow two applications in one field. Escalate such cases; do not force a category.',
            'Review cannot start until explicitly authorized and separate reviewer access is arranged.']}


def write_inventory(root, output):
    output = new_directory(root, output)
    result = inventory(root)
    privacy(root, [output / 'inventory.json', output / 'inventory.md'])
    output.mkdir(parents=True)
    save_json(output / 'inventory.json', result)
    report = ['# Phase III-G annotation inventory', '', 'Status: ' + result['status'], '',
        'Master: 400 pairs. Frozen calibration: 20 (10 adjudicated, 10 original-reviewer agreements without adjudication).',
        f"Remaining: {result['remaining_pairs']}. Human review is not authorized to start.", '',
        'Existing source packets, pseudonyms, pair IDs, skill text and source paths are retained. The manifest skill is normalized by the original sampler; the export is not normalized.', '',
        '| Artifact | Kind | Records | Completion |', '|---|---|---:|---|']
    for row in result['annotation_artifacts']:
        if 'records' in row:
            report.append('| ' + row['path'] + ' | ' + row['kind'] + ' | ' + str(row['records']) + ' | '
                + stable_json(row.get('completion', {'submitted_decisions': row['submitted_decisions']} if 'submitted_decisions' in row else {})) + ' |')
    report += ['', 'Historical revised forms and source copies are counted as artifacts, not additional human reviews. Saved AI outputs are classified separately and cannot establish reviewer completion.', '',
               'Findings: ' + stable_json(result['findings']), '', '## Limitations and conflicts', '']
    report += ['- ' + text for text in result['limitations']]
    (output / 'inventory.md').write_text('\n'.join(report) + '\n', encoding='utf-8', newline='\n')
    return result


def batch_plan(inv, batch_size=40):
    if inv['status'] != 'READY_FOR_PREPARATION' or inv['remaining_pairs'] != 380:
        raise ValueError('The exact 380 pairs are not ready; never reconstruct or substitute')
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 400:
        raise ValueError('Batch maximum must be an integer from 1 to 400; initial recommendation 25–40')
    ids = inv['remaining_pair_ids']
    if len(ids) != 380 or len(set(ids)) != 380:
        raise ValueError('Remaining IDs must be exactly 380 unique pairs')
    count = math.ceil(len(ids) / batch_size)
    size, extra = divmod(len(ids), count)
    plan = {'version': VERSION, 'rubric_version': 'phase2.1', 'batch_maximum': batch_size,
            'inventory_sha256': digest(inv), 'source_sha256': inv['source_sha256'],
            'dataset_identity': inv['dataset_identity'], 'review_start_authorized': False, 'batches': []}
    offset = 0
    for i in range(count):
        selected = ids[offset:offset + size + (i < extra)]; offset += len(selected)
        plan['batches'].append({'batch_id': f'batch_{i + 1:03d}_' + digest(selected)[:12], 'pair_ids': selected})
    plan['plan_id'] = digest(plan)
    return plan


def prepare(root, inventory_path, output, batch_size=40):
    root = Path(root).resolve(); output = new_directory(root, output)
    inv = read_json(inventory_path)
    verify_hashes(root, inv['source_sha256'])
    if file_identity(root / 'data/candidates.jsonl') != inv['dataset_identity']:
        raise ValueError('Original dataset changed')
    # A fresh inventory catches newly added or previously unknown submissions too.
    if inventory(root) != inv:
        raise ValueError('Inventory is stale; investigate before preparing batches')
    plan = batch_plan(inv, batch_size)
    packets, lines = jsonl(root / MASTER); indexed = {p['pair_id']: p for p in packets}
    privacy(root, [output / 'plan.json', output / 'batch/reviewer_a/human_review.csv',
                   output / 'batch/reviewer_b/source_packets.jsonl', output / 'batch/manifest.json'])
    output.mkdir(parents=True)
    save_json(output / 'plan.json', plan)
    instructions = (root / 'docs/phase3g_pipeline.md').read_bytes()
    for batch in plan['batches']:
        directory = output / batch['batch_id']; directory.mkdir()
        raw = b''.join(lines[pid] for pid in batch['pair_ids'])
        selected = [indexed[pid] for pid in batch['pair_ids']]
        for reviewer in REVIEWERS:
            target = directory / reviewer; target.mkdir()
            write_csv(target / 'human_review.csv', selected)
            (target / 'source_packets.jsonl').write_bytes(raw)
            for name in DOCS:
                (target / name).write_bytes((root / 'docs' / name).read_bytes())
            (target / 'README.md').write_bytes(instructions)
            save_json(target / 'assignment.json', {'version': VERSION, 'rubric_version': 'phase2.1',
                'plan_id': plan['plan_id'], 'batch_id': batch['batch_id'], 'reviewer_id': reviewer,
                'pair_ids': batch['pair_ids'], 'status': 'DRAFT_NOT_RELEASED', 'review_start_authorized': False})
        files = {p.relative_to(directory).as_posix(): hash_file(p) for p in directory.rglob('*') if p.is_file()}
        save_json(directory / 'manifest.json', {'version': VERSION, 'plan_id': plan['plan_id'], **batch,
            'rubric_version': 'phase2.1', 'status': 'DRAFT_NOT_RELEASED', 'file_sha256': files,
            'source_sha256': {MASTER: inv['source_sha256'][MASTER], **{f'docs/{n}': inv['source_sha256'][f'docs/{n}'] for n in DOCS}}})
        load_batch(root, directory)
    verify_hashes(root, inv['source_sha256'])
    if file_identity(root / 'data/candidates.jsonl') != inv['dataset_identity']:
        raise ValueError('Original dataset changed during preparation')
    privacy(root, [p for p in output.rglob('*') if p.is_file()])
    return plan


def load_batch(root, directory):
    root, directory = Path(root).resolve(), Path(directory).resolve()
    if not directory.is_relative_to(root / DATA):
        raise ValueError('Batch must be a coordinator-held Phase III-G packet')
    manifest = read_json(directory / 'manifest.json')
    if manifest['rubric_version'] != 'phase2.1' or directory.name != manifest['batch_id']:
        raise ValueError('Batch identity/rubric mismatch')
    verify_hashes(root, manifest['source_sha256'])
    verify_hashes(directory, manifest['file_sha256'])
    plan = read_json(directory.parent / 'plan.json')
    unsigned = {k: v for k, v in plan.items() if k != 'plan_id'}
    if digest(unsigned) != plan['plan_id'] or plan['plan_id'] != manifest['plan_id']:
        raise ValueError('Plan identity mismatch')
    if plan['rubric_version'] != 'phase2.1':
        raise ValueError('Plan rubric mismatch')
    verify_hashes(root, plan['source_sha256'])
    all_ids = [pid for b in plan['batches'] for pid in b['pair_ids']]
    if len(all_ids) != 380 or len(set(all_ids)) != 380:
        raise ValueError('Plan contains duplicate/missing IDs')
    expected = next((b['pair_ids'] for b in plan['batches'] if b['batch_id'] == manifest['batch_id']), None)
    if expected != manifest['pair_ids']:
        raise ValueError('Batch IDs differ from plan')
    packets, raw = jsonl(directory / 'reviewer_a/source_packets.jsonl')
    originals, original_lines = jsonl(root / MASTER); original_index = {p['pair_id']: p for p in originals}
    selection = read_json(root / 'data/annotation/phase3a/calibration_selection.json')
    if set(all_ids) != set(original_index) - set(selection['pair_ids']):
        raise ValueError('Plan does not match exact non-calibration set')
    if [p['pair_id'] for p in packets] != expected or any(raw[pid] != original_lines[pid] for pid in expected):
        raise ValueError('Source bytes/order differ from the original master')
    for reviewer in REVIEWERS:
        target = directory / reviewer
        if (target / 'source_packets.jsonl').read_bytes() != b''.join(raw[pid] for pid in expected):
            raise ValueError('Reviewer source packets differ')
        header, rows = csv_rows(target / 'human_review.csv')
        if header != list(CSV_FIELDS) or [r['pair_id'] for r in rows] != expected:
            raise ValueError('Reviewer packet schema/IDs differ')
        if any(validate_review(row, packet, complete=False) or any(row[f] for f in REVIEW_FIELDS) for row, packet in zip(rows, packets)):
            raise ValueError('Canonical packet is not blank/exact; work on a separate reviewer copy')
    return manifest, packets
