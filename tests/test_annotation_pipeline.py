"""Phase III-G behavioral tests use fictional packets in temporary directories."""

from collections import Counter
import copy
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_dual_review import packet
from test_human_analysis import human
from skillproof.data import annotation_pipeline as data
from skillproof.data.audit import file_identity, normalized
from skillproof.data.pilot import write_csv
from skillproof.evaluation import annotation_pipeline as review
from skillproof.labeling.calibration import hash_file
from skillproof.schemas.annotation import CSV_FIELDS, REVIEW_FIELDS


def write_rows(path, rows, fields=CSV_FIELDS):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf-8')


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.path = self.root / 'human.csv'
        self.packets = [packet() for _ in range(4)]
        for i, p in enumerate(self.packets):
            p['pair_id'] = 'p_' + f'{i:024x}'
        self.rows = [human(p) for p in self.packets]

    def test_valid_reordered_submission_and_exact_spans(self):
        write_rows(self.path, list(reversed(self.rows)))
        before = self.path.read_bytes()
        result = review.validate(self.path, self.packets, 'reviewer_a')
        self.assertTrue(result['finalizable']); self.assertEqual(result['completion']['numerator'], 4)
        self.assertEqual(before, self.path.read_bytes())
        self.rows[0]['evidence_quotation'] = 'invented'
        write_rows(self.path, self.rows)
        result = review.validate(self.path, self.packets, 'reviewer_a')
        self.assertEqual(result['status_counts']['invalid'], 1)
        self.assertFalse(result['citations'][0]['quote_valid'])

    def test_missing_blank_incomplete_duplicate_and_unknown(self):
        missing = review.validate(self.path, self.packets, 'reviewer_a')
        self.assertEqual(missing['status_counts']['missing'], 4)
        blank = {**self.rows[0], **dict.fromkeys(REVIEW_FIELDS, '')}
        partial = dict(self.rows[1], reviewer_rationale='')
        write_rows(self.path, [blank, partial, self.rows[2], self.rows[2], dict(self.rows[3], pair_id='unknown')])
        result = review.validate(self.path, self.packets, 'reviewer_a')
        self.assertEqual(result['status_counts'], {'completed': 0, 'blank': 1, 'incomplete': 1, 'invalid': 0, 'missing': 1, 'duplicate': 1})
        self.assertEqual(result['unknown_pair_ids'], ['unknown'])
        self.assertFalse(result['finalizable'])

    def test_schema_identity_rationale_and_path_errors(self):
        for change in ({'evidence_category': 'Mentioned'}, {'reviewer_id': 'reviewer_b'},
                       {'source_path': 'unknown.path'}, {'source_text': 'altered'},
                       {'reviewer_rationale': ''}, {'reviewer_confidence': '0.9'}):
            with self.subTest(change=change):
                rows = copy.deepcopy(self.rows); rows[0].update(change)
                write_rows(self.path, rows)
                self.assertFalse(review.validate(self.path, self.packets, 'reviewer_a')['finalizable'])
        self.path.write_text('pair_id,pair_id\nx,x\n', encoding='utf-8')
        self.assertTrue(review.validate(self.path, self.packets, 'reviewer_a')['file_errors'])

    def test_abstention_requires_reason_and_is_completed_not_missing(self):
        self.rows[0].update(evidence_category='abstain_insufficient_evidence', evidence_quotation='',
                            source_path='', abstention_reason='conflicting_evidence')
        write_rows(self.path, self.rows)
        result = review.validate(self.path, self.packets, 'reviewer_a')
        self.assertTrue(result['finalizable']); self.assertEqual(result['abstentions']['numerator'], 1)
        self.rows[0]['abstention_reason'] = ''
        write_rows(self.path, self.rows)
        self.assertFalse(review.validate(self.path, self.packets, 'reviewer_a')['finalizable'])

    def test_nominal_confusion_kappa_and_stable_ids(self):
        a = copy.deepcopy(self.rows); b = [human(p, 'reviewer_b') for p in self.packets]
        for rows, indices in ((a, [2, 3]), (b, [1, 3])):
            for index in indices:
                rows[index].update(evidence_category='abstain_insufficient_evidence', abstention_reason='unclear_attribution')
        result = review.comparison({'reviewer_a': a, 'reviewer_b': list(reversed(b))}, self.packets)
        self.assertEqual(result['evidence_category']['overall_agreement'], .5)
        self.assertEqual(result['evidence_category']['cohens_kappa'], 0)
        self.assertEqual(result['evidence_category']['per_category_positive_agreement']['mention_only'], .5)
        self.assertEqual(result['disagreement_pairs'], 2)
        self.assertEqual(result['adjudicated_pairs'], 0)
        self.assertEqual(result, review.comparison({'reviewer_a': a, 'reviewer_b': b}, self.packets))

    def test_evidence_flags_are_separate_and_do_not_change_decisions(self):
        a = copy.deepcopy(self.rows); b = [human(p, 'reviewer_b') for p in self.packets]
        b[0]['reviewer_confidence'] = 'low'; b[1]['counterevidence_or_caveats'] = 'Fictional scope limitation'
        before = copy.deepcopy(b)
        result = review.comparison({'reviewer_a': a, 'reviewer_b': b}, self.packets)
        self.assertEqual(result['raw_category_agreement'], {'numerator': 4, 'denominator': 4})
        self.assertIsNone(result['evidence_category']['cohens_kappa'])
        self.assertGreaterEqual(result['adjudication_queue_pairs'], 2)
        self.assertEqual(b, before)
        b.pop()
        with self.assertRaises(ValueError):
            review.comparison({'reviewer_a': a, 'reviewer_b': b}, self.packets)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); root = self.root
        self.packets = [packet() for _ in range(400)]
        for i, p in enumerate(self.packets):
            p['pair_id'] = 'p_' + f'{i:024x}'
        directory = root / 'data/annotation'; directory.mkdir(parents=True)
        (root / '.gitignore').write_text('/data/\n/reports/\n', encoding='utf-8')
        (root / 'data/candidates.jsonl').write_text('fictional dataset fixture only\n', encoding='utf-8')
        (root / 'docs').mkdir()
        for name in (*data.DOCS, 'phase3g_pipeline.md'):
            (root / 'docs' / name).write_text('Fictional phase2.1 instructions. Do not share peer reviews.', encoding='utf-8')
        with (root / data.MASTER).open('wb') as stream:
            for p in reversed(self.packets):
                stream.write((json.dumps(p, ensure_ascii=False) + '\r\n').encode('utf-8'))
        write_csv(directory / 'phase2_pilot_template.csv', self.packets)
        for reviewer in data.REVIEWERS:
            (directory / reviewer).mkdir()
            write_csv(directory / reviewer / 'phase2_review.csv', self.packets)
        self.selection = {'pair_ids': [p['pair_id'] for p in self.packets[:20]]}
        write_json(directory / 'phase3a/calibration_selection.json', self.selection)
        write_json(directory / 'phase2_sampling_manifest.json', {'members': [
            {'pair_id': p['pair_id'], 'candidate_pseudonym': p['candidate_pseudonym'], 'skill': normalized(p['claimed_skill'])} for p in self.packets]})
        for reviewer in data.REVIEWERS:
            target = directory / 'phase3c' / reviewer; target.mkdir(parents=True)
            write_rows(target / 'human_review.csv', [human(p, reviewer) for p in self.packets[:20]])
        f = directory / 'phase3f/development-v1'; f.mkdir(parents=True)
        (f / 'development_reference.jsonl').write_text(''.join(json.dumps({'pair_id': p['pair_id']}) + '\n' for p in self.packets[:10]), encoding='utf-8')
        # Only the historical preflight is stubbed for fictional inputs; all new code runs.
        guard = patch.object(data, 'history_guard', return_value={'fixture_historical_guard': True})
        guard.start(); self.addCleanup(guard.stop)
        verified = patch.object(data, 'verified_sources', return_value=(self.selection, self.packets[:20], b'', file_identity(root / 'data/candidates.jsonl')))
        verified.start(); self.addCleanup(verified.stop)
        self.inv_dir = root / data.DATA / 'inventory-v1'
        self.inv = data.write_inventory(root, self.inv_dir)

    def prepare(self, suffix='v1', size=40):
        output = self.root / data.DATA / ('batches-' + suffix)
        plan = data.prepare(self.root, self.inv_dir / 'inventory.json', output, size)
        return output, plan, output / plan['batches'][0]['batch_id']

    def returned(self, batch, reviewer):
        _, packets = data.load_batch(self.root, batch)
        rows = [human(p, reviewer) for p in packets]
        path = self.root / (reviewer + '.returned.csv')
        if reviewer == 'reviewer_b':
            rows[0].update(evidence_category='abstain_insufficient_evidence', abstention_reason='unclear_attribution')
        write_rows(path, list(reversed(rows)))
        return path

    def test_exact_inventory_excludes_calibration_not_agreement_cases(self):
        self.assertEqual(self.inv['status'], 'READY_FOR_PREPARATION')
        self.assertEqual(self.inv['remaining_pair_ids'], [p['pair_id'] for p in self.packets[20:]])
        self.assertEqual(Counter(p['status'] for p in self.inv['pairs']),
                         {'unstarted_remaining': 380, 'adjudicated_calibration': 10, 'unadjudicated_calibration': 10})
        self.assertEqual(self.inv, data.inventory(self.root))

    def test_balanced_plan_configurable_deterministic_and_rejects_bad_inventory(self):
        a = data.batch_plan(self.inv); b = data.batch_plan(copy.deepcopy(self.inv))
        self.assertEqual(a, b); self.assertEqual([len(x['pair_ids']) for x in a['batches']], [38] * 10)
        small = data.batch_plan(self.inv, 25)
        self.assertEqual(len(small['batches']), 16)
        self.assertLessEqual(max(len(x['pair_ids']) for x in small['batches']), 25)
        for size in (0, True, -1, 401):
            with self.assertRaises(ValueError): data.batch_plan(self.inv, size)
        invalid = copy.deepcopy(self.inv); invalid['remaining_pair_ids'][0] = invalid['remaining_pair_ids'][1]
        with self.assertRaises(ValueError): data.batch_plan(invalid)

    def test_batches_blank_separate_exact_and_reproducible(self):
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        output, plan, first = self.prepare()
        other, plan2, _ = self.prepare('v2')
        self.assertEqual(plan, plan2)
        for source in output.rglob('*'):
            if source.is_file(): self.assertEqual(source.read_bytes(), (other / source.relative_to(output)).read_bytes())
        self.assertTrue(all(p.read_bytes() == content for p, content in before.items()))
        _, original = data.jsonl(self.root / data.MASTER)
        for batch in plan['batches']:
            left = output / batch['batch_id'] / 'reviewer_a'
            right = output / batch['batch_id'] / 'reviewer_b'
            self.assertFalse((left / 'human_review.csv').samefile(right / 'human_review.csv'))
            self.assertEqual((left / 'source_packets.jsonl').read_bytes(), b''.join(original[p] for p in batch['pair_ids']))
            self.assertEqual(set(p.name for p in left.iterdir()), {'human_review.csv', 'source_packets.jsonl', 'assignment.json', 'README.md', *data.DOCS})
            rows = data.csv_rows(left / 'human_review.csv')[1]
            self.assertTrue(all(row[f] == '' for row in rows for f in REVIEW_FIELDS))
        with self.assertRaises(FileExistsError): self.prepare()

    def test_previously_attempted_or_malformed_remaining_records_block(self):
        path = self.root / 'data/annotation/reviewer_a/phase2_review.csv'
        rows = data.csv_rows(path)[1]; rows[21]['reviewer_id'] = 'reviewer_a'; write_rows(path, rows)
        inv = data.inventory(self.root)
        self.assertEqual(inv['status'], 'BLOCKED'); self.assertTrue(inv['findings'])
        with self.assertRaises(ValueError): data.batch_plan(inv)
        write_rows(path, rows + [rows[0]])
        self.assertEqual(data.inventory(self.root)['status'], 'BLOCKED')

    def test_modified_sources_and_unsafe_output_refused(self):
        for target in (self.root / 'data/annotation/phase3e/new', self.root / 'reports/phase3f/new', self.root.parent / 'outside'):
            with self.assertRaises(ValueError): data.new_directory(self.root, target)
        p = self.root / data.MASTER; p.write_bytes(p.read_bytes() + b'\n')
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'): self.prepare()

    def test_finalization_gate_independence_immutable_archives_and_queue(self):
        output, plan, first = self.prepare()
        empty = review.progress(self.root, output / 'plan.json')
        self.assertEqual(empty['reviewers']['reviewer_a']['not_submitted_pairs'], 380)
        report = self.root / data.REPORTS / 'compare1'
        self.assertFalse(review.compare_finalized(self.root, first, report)['comparison_released'])
        self.assertFalse(report.exists())
        a = self.returned(first, 'reviewer_a'); a_bytes = a.read_bytes()
        with self.assertRaisesRegex(ValueError, 'authorization'):
            review.finalize(self.root, first, 'reviewer_a', a, confirmed_final=True)
        receipt = review.finalize(self.root, first, 'reviewer_a', a, confirmed_final=True, reviews_authorized=True)
        self.assertEqual(receipt['sha256'], hash_file(a)); self.assertEqual(a.read_bytes(), a_bytes)
        pending = review.compare_finalized(self.root, first, report)
        self.assertEqual(pending['finalized_submission_present'], {'reviewer_a': True, 'reviewer_b': False})
        self.assertNotIn('evidence_category', pending); self.assertFalse(report.exists())
        with self.assertRaises(FileExistsError):
            review.finalize(self.root, first, 'reviewer_a', a, confirmed_final=True, reviews_authorized=True)
        b = self.returned(first, 'reviewer_b')
        review.finalize(self.root, first, 'reviewer_b', b, confirmed_final=True, reviews_authorized=True)
        result = review.compare_finalized(self.root, first, report)
        self.assertEqual(result['disagreement_pairs'], 1)
        self.assertEqual(result['matched_completed_pairs'], 38)
        self.assertEqual(result['adjudicated_pairs'], 0)
        self.assertEqual((report / 'adjudication/reviewer_a.final.csv').read_bytes(), a_bytes)
        rows = data.csv_rows(report / 'adjudication/worksheet.csv')[1]
        for row in rows:
            for field in ('adjudication_decision', 'adjudicator_rationale', 'adjudicator_id'):
                self.assertEqual(row[field], '')
        second = self.root / data.REPORTS / 'compare2'
        self.assertEqual(result, review.compare_finalized(self.root, first, second))
        for p in report.rglob('*'):
            if p.is_file(): self.assertEqual(p.read_bytes(), (second / p.relative_to(report)).read_bytes())
        with self.assertRaises(FileExistsError): review.compare_finalized(self.root, first, report)
        frozen = review.finalized_location(self.root, data.read_json(first / 'manifest.json'), 'reviewer_a') / 'human_review.csv'
        frozen.write_bytes(frozen.read_bytes() + b'\n')
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            review.compare_finalized(self.root, first, self.root / data.REPORTS / 'compare3')

    def test_cross_plan_duplicate_finalization_and_tampered_batch(self):
        _, _, first = self.prepare()
        a = self.returned(first, 'reviewer_a')
        review.finalize(self.root, first, 'reviewer_a', a, confirmed_final=True, reviews_authorized=True)
        _, _, other = self.prepare('different', 39)
        another = self.returned(other, 'reviewer_a')
        with self.assertRaisesRegex(ValueError, 'Duplicate finalized'):
            review.finalize(self.root, other, 'reviewer_a', another, confirmed_final=True, reviews_authorized=True)
        p = first / 'reviewer_a/source_packets.jsonl'; p.write_bytes(p.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'): data.load_batch(self.root, first)


if __name__ == '__main__':
    unittest.main()
