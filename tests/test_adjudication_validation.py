"""Completed-form checks use fictional packets; no human submissions or inference."""

import csv
from pathlib import Path
import tempfile
import unittest

from test_dual_review import packet
from skillproof.data.adjudication_handoff import TABLES
from skillproof.evaluation.adjudication_validation import validate_completed


class CompletedAdjudicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "submission.csv"
        self.packet = packet()

    def tearDown(self):
        self.temp.cleanup()

    def run_case(self, changes=None, task="disagreement_cases.csv", duplicate=False):
        fields, editable = TABLES[task]
        template = dict.fromkeys(fields, "")
        template.update(pair_id=self.packet["pair_id"], claimed_skill="Python", schema_version="phase2.1")
        if "original_agreed_category" in template:
            template["original_agreed_category"] = "mention_only"
        row = dict(template, adjudicator_id="ADJ01", final_evidence_category="mention_only",
                   final_primary_quote="Python", final_primary_source_path="skills[0].name",
                   confidence="medium", unresolved="false")
        if task == "disagreement_cases.csv":
            row.update(final_claim_status="claimed", adjudication_rationale="Fictional rationale")
        else:
            row.update(evidence_quality_decision="upheld", review_rationale="Fictional rationale")
        row.update(changes or {})
        with self.path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader(); writer.writerows([row, row] if duplicate else [row])
        before = self.path.read_bytes()
        result = validate_completed(self.path, [template], [self.packet], task)
        self.assertEqual(before, self.path.read_bytes())
        return result

    def test_complete_abstention_is_not_unresolved(self):
        result = self.run_case({"final_evidence_category": "abstain_insufficient_evidence",
                               "adjudication_rationale": "Fictional conflicting_evidence reason"})
        self.assertTrue(result["valid"])
        self.assertTrue(result["cases"][0]["completed_abstention"])
        self.assertFalse(result["cases"][0]["unresolved"])

    def test_unresolved_without_forced_category(self):
        result = self.run_case({"unresolved": "true", "unresolved_reason": "Attribution pending",
                               "final_evidence_category": "", "final_claim_status": ""})
        self.assertTrue(result["valid"])
        self.assertFalse(self.run_case({"unresolved": "true"})["valid"])

    def test_exact_citation_and_pair_local_path(self):
        for changes in ({"final_primary_quote": "invented"}, {"final_primary_source_path": "other_pair.text"},
                        {"final_secondary_source_path": "skills[0].name"}):
            with self.subTest(changes=changes):
                self.assertFalse(self.run_case(changes)["valid"])
        self.assertTrue(self.run_case()["valid"])

    def test_immutable_fields_and_disclosed_identity(self):
        for changes in ({"reviewer_a_reviewer_rationale": "changed"}, {"source_text": "tampered"},
                        {"adjudicator_id": "ADJ02"}, {"confidence": "0.8"}, {"unresolved": "False"},
                        {"final_claim_status": "yes"}, {"adjudication_rationale": ""}):
            with self.subTest(changes=changes):
                self.assertFalse(self.run_case(changes)["valid"])

    def test_duplicate_and_unknown_ids(self):
        self.assertFalse(self.run_case(duplicate=True)["valid"])
        self.assertFalse(self.run_case({"pair_id": "unexpected"})["valid"])

    def test_upheld_revised_unresolved_consistency(self):
        task = "evidence_review_cases.csv"
        self.assertTrue(self.run_case(task=task)["valid"])
        for changes in ({"evidence_quality_decision": "revised"}, {"final_evidence_category": "supported"},
                        {"original_agreed_category": "supported"}, {"evidence_quality_decision": "unresolved"}):
            with self.subTest(changes=changes):
                self.assertFalse(self.run_case(changes, task)["valid"])

    def test_positive_label_cannot_use_skill_list_as_primary(self):
        self.assertFalse(self.run_case({"final_evidence_category": "supported"})["valid"])

    def test_header_and_short_rows_rejected(self):
        self.path.write_text("pair_id,adjudicator_id\nwrong\n", encoding="utf-8")
        result = validate_completed(self.path, [], [], "disagreement_cases.csv")
        self.assertFalse(result["valid"])


if __name__ == "__main__":
    unittest.main()
