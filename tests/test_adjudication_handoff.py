"""Fictional, offline handoff tests; no real candidate text or adjudication."""

import copy
import csv
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from test_human_analysis import human
from test_human_package import prepared_inputs
from skillproof.data import adjudication_handoff as handoff
from skillproof.data.human_package import verified_sources
from skillproof.evaluation.human_review import reviewer_report, write_adjudication
from skillproof.labeling.calibration import hash_file
from skillproof.schemas.annotation import CSV_FIELDS, REVIEW_FIELDS


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def inputs(root):
    prepared_inputs(root)
    _, packets, raw, _ = verified_sources(root)
    for relative in handoff.REQUIRED:
        path = root / relative
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Fictional fixture document", encoding="utf-8")
    (root / "docs/phase3e_adjudicator_instructions.md").write_text("Fictional handoff instructions", encoding="utf-8")
    (root / "data/annotation/phase3c/source_packets.jsonl").write_bytes(raw)
    reviews = {name: [human(p, name) for p in packets] for name in handoff.EXPECTED_REVIEWERS}
    for row in reviews["reviewer_b"][:2]:
        row.update(evidence_category="abstain_insufficient_evidence", abstention_reason="unclear_attribution")
    for name, rows in reviews.items():
        with (root / "data/annotation/phase3c" / name / "human_review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
    worksheet = root / "data/annotation/phase3d/adjudication/adjudication_worksheet.csv"
    worksheet.unlink()  # Remove only this freshly created fictional placeholder.
    write_adjudication(worksheet, reviews["reviewer_a"], reviews["reviewer_b"])
    report = reviewer_report(reviews, packets)
    write_json(root / "data/annotation/phase3d/derived/reviewer_agreement.json", report)
    quality = {"human_targeted_flagged_pairs": 10, "human_pair_notes": [
        {"pair_id": p["pair_id"], "flags": ["fictional_boundary"] if i < 10 else [],
         "note": "Fictional inspection question.", "extra_ai_field": "DO_NOT_EXPORT"}
        for i, p in enumerate(packets)], "ai_assessment_notes": [{"secret": "DO_NOT_EXPORT"}]}
    write_json(root / "data/annotation/phase3d/derived/evidence_quality.json", quality)
    hashes = {name: hash_file(root / "data/annotation/phase3c" / name / "human_review.csv") for name in reviews}
    write_json(root / "data/annotation/phase3d/derived/integrity.json", {"human_sha256": hashes})
    return hashes


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.hashes = inputs(self.root)
        self.hash_patch = patch.object(handoff, "EXPECTED_REVIEWERS", self.hashes)
        self.source_patch = patch.object(handoff, "EXPECTED_DATASET", hash_file(self.root / "data/candidates.jsonl"))
        self.hash_patch.start()
        self.source_patch.start()

    def tearDown(self):
        self.hash_patch.stop()
        self.source_patch.stop()
        for path in self.root.rglob("*"):
            if path.is_file():
                path.chmod(stat.S_IREAD | stat.S_IWRITE)
        self.temporary.cleanup()

    def test_full_package_blank_exact_private_and_nonoverwriting(self):
        before = handoff.snapshot(self.root)
        checked = handoff.audit(self.root)
        result = handoff.prepare(self.root)
        output = self.root / "data/annotation/phase3e"
        self.assertEqual(before, handoff.snapshot(self.root))
        self.assertEqual(result["status"], handoff.STATUS)
        self.assertIsNone(result["adjudicator_id"])
        self.assertEqual(result["adjudicator_independence"], "not_yet_supplied")
        self.assertFalse(result["final_reference_created"])
        self.assertTrue(result["privacy"]["all_paths_ignored"])
        self.assertTrue(handoff.validate_handoff(self.root, checked)["all_decision_fields_blank"])
        for filename, (fields, blank) in handoff.TABLES.items():
            rows = handoff.read_csv(output / "adjudication" / filename, fields)
            self.assertEqual(len(rows), 2 if filename.startswith("disagreement") else 8)
            self.assertTrue(all(r[f] == "" for r in rows for f in blank))
            self.assertEqual(len(rows), len({r["pair_id"] for r in rows}))
            for row in rows:
                for reviewer, originals in checked["reviews"].items():
                    original = next(r for r in originals if r["pair_id"] == row["pair_id"])
                    self.assertTrue(all(row[reviewer + "_" + f] == original[f] for f in REVIEW_FIELDS))
        self.assertNotIn("DO_NOT_EXPORT", "".join(p.read_text(encoding="utf-8-sig") for p in output.rglob("*") if p.is_file()))
        with self.assertRaises(FileExistsError):
            handoff.prepare(self.root)

    def test_missing_required_artifact_stops_without_output(self):
        (self.root / "reports/phase3d/evidence_quality_report.md").unlink()
        with self.assertRaisesRegex(ValueError, "mandatory artifacts missing"):
            handoff.prepare(self.root)
        self.assertFalse((self.root / "data/annotation/phase3e").exists())

    def test_reviewer_hash_mismatch_never_repaired(self):
        path = self.root / "data/annotation/phase3c/reviewer_b/human_review.csv"
        changed = path.read_bytes() + b"\n"
        path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            handoff.prepare(self.root)
        self.assertEqual(path.read_bytes(), changed)
        self.assertFalse((self.root / "data/annotation/phase3e").exists())

    def test_dataset_mismatch_and_source_packet_mismatch(self):
        with patch.object(handoff, "EXPECTED_DATASET", "0" * 64):
            with self.assertRaisesRegex(ValueError, "dataset SHA-256"):
                handoff.audit(self.root)
        path = self.root / "data/annotation/phase3c/source_packets.jsonl"
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "source packets differ"):
            handoff.audit(self.root)

    def test_worksheet_rejects_decisions_and_changed_original_fields(self):
        checked = handoff.audit(self.root)
        path = self.root / "data/annotation/phase3d/adjudication/adjudication_worksheet.csv"
        original = path.read_bytes()
        for field, value in (("adjudication_decision", "supported"), ("reviewer_a_reviewer_rationale", "altered"),
                             ("pair_id", "unknown")):
            with self.subTest(field=field):
                rows = handoff.read_csv(path, handoff.WORKSHEET_FIELDS)
                rows[0][field] = value
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=handoff.WORKSHEET_FIELDS)
                    writer.writeheader(); writer.writerows(rows)
                with self.assertRaisesRegex(ValueError, "worksheet differs"):
                    handoff.validate_worksheet(path, checked["reviews"])
                path.write_bytes(original)

    def test_flag_selection_uses_stable_ids_and_recorded_flags_only(self):
        checked = handoff.audit(self.root)
        path = self.root / "data/annotation/phase3d/derived/evidence_quality.json"
        quality = json.loads(path.read_text(encoding="utf-8"))
        expected = handoff.select_tasks(checked["selection"]["pair_ids"], checked["report"], quality)
        quality["human_pair_notes"].reverse()
        actual = handoff.select_tasks(checked["selection"]["pair_ids"], checked["report"], quality)
        self.assertEqual(actual, expected)
        bad = copy.deepcopy(quality)
        bad["human_pair_notes"][0] = copy.deepcopy(bad["human_pair_notes"][1])
        with self.assertRaises(ValueError):
            handoff.select_tasks(checked["selection"]["pair_ids"], checked["report"], bad)
        bad = copy.deepcopy(quality)
        next(n for n in bad["human_pair_notes"] if n["flags"])["flags"] = []
        with self.assertRaises(ValueError):
            handoff.select_tasks(checked["selection"]["pair_ids"], checked["report"], bad)

    def test_export_rejects_filled_decisions_and_unexpected_ai_files(self):
        checked = handoff.audit(self.root)
        handoff.prepare(self.root)
        output = self.root / "data/annotation/phase3e"
        path = output / "adjudication/disagreement_cases.csv"
        original = path.read_bytes()
        fields = handoff.TABLES[path.name][0]
        rows = handoff.read_csv(path, fields)
        rows[0]["final_evidence_category"] = "supported"
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader(); writer.writerows(rows)
        with self.assertRaisesRegex(ValueError, "nonblank human decisions"):
            handoff.validate_handoff(self.root, checked)
        path.write_bytes(original)
        (output / "ai_results.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected handoff file"):
            handoff.validate_handoff(self.root, checked)

    def test_report_mismatch_and_deterministic_rows(self):
        checked = handoff.audit(self.root)
        self.assertEqual(handoff.task_rows(checked), handoff.task_rows(copy.deepcopy(checked)))
        path = self.root / "data/annotation/phase3d/derived/reviewer_agreement.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        report["evidence_category"]["overall_agreement"] = 1
        write_json(path, report)
        with self.assertRaisesRegex(ValueError, "agreement differs"):
            handoff.audit(self.root)


if __name__ == "__main__":
    unittest.main()
