"""Phase II tests use only existing fictional fixture data and in-memory examples."""

import copy
import csv
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.audit import file_identity
from skillproof.data.pilot import (Pools, annotation_sources, export_record, generate_pilot,
                                  pair_candidates, pseudonym, select_pairs)
from skillproof.schemas.annotation import (CSV_FIELDS, REVIEW_FIELDS, csv_safe, source_text,
                                           validate_review, validate_template)

FIXTURE = Path(__file__).parent / "fixtures/candidates.jsonl"
KEY = b"test-key-never-use-in-production!!"


def fictional_record():
    return json.loads(FIXTURE.read_text(encoding="utf-8").splitlines()[0])


def pair_for(record):
    return next(pair_candidates(record, 1, {"python": 100, "sql": 100}, 42, date(2026, 11, 30), {}))


def review_row(template):
    return {field: csv_safe(source_text(template["sources"])) if field == "source_text"
            else csv_safe(template[field]) for field in CSV_FIELDS}


class PilotTests(unittest.TestCase):
    def test_pseudonyms_are_stable_keyed_and_domain_separated(self):
        self.assertEqual(pseudonym(KEY, "c", "one"), pseudonym(KEY, "c", "one"))
        self.assertNotEqual(pseudonym(KEY, "c", "one"), pseudonym(KEY, "c", "two"))
        self.assertNotEqual(pseudonym(KEY, "c", "one"), pseudonym(KEY, "p", "one"))
        self.assertNotEqual(pseudonym(KEY, "c", "one"), pseudonym(b"x" * 32, "c", "one"))
        self.assertNotIn("one", pseudonym(KEY, "c", "one"))
        with self.assertRaises(ValueError):
            pseudonym(b"short", "c", "one")

    def test_whitelist_hides_scores_identity_and_proficiency(self):
        record = fictional_record()
        record["profile"].update(anonymized_name="PRIVATE_NAME", location="PRIVATE_LOCATION")
        record["redrob_signals"] = {"skill_assessment_scores": {"Python": "PRIVATE_SCORE"}}
        record["skills"][0].update(proficiency="PRIVATE_LEVEL", endorsements=12345)
        record["career_history"][0]["company"] = "PRIVATE_COMPANY"
        before = copy.deepcopy(record)
        text = json.dumps(annotation_sources(record, 0))
        for hidden in ("PRIVATE_NAME", "PRIVATE_LOCATION", "PRIVATE_SCORE", "PRIVATE_LEVEL", "PRIVATE_COMPANY", "12345"):
            self.assertNotIn(hidden, text)
        self.assertEqual(record, before)

    def test_blank_template_and_exact_citations(self):
        record = fictional_record()
        template = export_record(record, pair_for(record), KEY)
        validate_template(template)
        self.assertTrue(all(template[field] == "" for field in REVIEW_FIELDS))
        review = review_row(template)
        self.assertEqual(validate_review(review, template, complete=False), [])
        self.assertTrue(validate_review(review, template))
        review.update(reviewer_id="reviewer_a", claim_status="claimed", evidence_category="supported",
                      reviewer_confidence="medium", reviewer_rationale="The quoted sentence describes an application.",
                      task_or_contribution="CSV validation", source_path="career_history[0].description",
                      evidence_quotation=record["career_history"][0]["description"])
        self.assertEqual(validate_review(review, template), [])
        review["evidence_quotation"] = "This quotation is absent."
        self.assertTrue(validate_review(review, template))
        review["evidence_quotation"] = "Python"
        review["source_path"] = "skills[0].name"
        self.assertIn("Supported categories require primary narrative evidence", validate_review(review, template))

    def test_schema_rejects_guess_labels_and_unknown_categories(self):
        record = fictional_record()
        template = export_record(record, pair_for(record), KEY)
        broken = copy.deepcopy(template)
        broken["evidence_category"] = "supported"
        with self.assertRaises(ValueError):
            validate_template(broken)
        review = review_row(template)
        review.update(reviewer_id="a", claim_status="claimed", evidence_category="excellent",
                      reviewer_confidence="high", reviewer_rationale="Example")
        self.assertIn("Unknown evidence_category", validate_review(review, template))
        review["evidence_category"] = "abstain_insufficient_evidence"
        review["abstention_reason"] = "ambiguous_skill"
        self.assertEqual(validate_review(review, template), [])
        review["pair_id"] = "changed"
        self.assertTrue(validate_review(review, template))

    def test_csv_formula_guard(self):
        for value in ("=SUM(A1)", "+cmd", "-cmd", "@cmd", "  =cmd", "\tcmd"):
            self.assertEqual(csv_safe(value), "'" + value)
        self.assertEqual(csv_safe("Python"), "Python")

    def test_strong_category_requires_outcome_or_distinct_second_source(self):
        record = fictional_record()
        template = export_record(record, pair_for(record), KEY)
        review = review_row(template)
        review.update(reviewer_id="a", claim_status="claimed", evidence_category="strongly_demonstrated",
                      reviewer_confidence="medium", reviewer_rationale="Specific described application.",
                      task_or_contribution="CSV validation", source_path="career_history[0].description",
                      evidence_quotation=record["career_history"][0]["description"])
        self.assertTrue(validate_review(review, template))
        review["source_path_2"] = review["source_path"]
        review["evidence_quotation_2"] = review["evidence_quotation"]
        self.assertTrue(validate_review(review, template))
        review["outcome"] = "Reduced manual checks by the stated amount."
        self.assertEqual(validate_review(review, template), [])

    def test_selection_is_seeded_unique_and_independent_of_insertion_order(self):
        pairs = []
        for index in range(10):
            record = fictional_record()
            record["candidate_id"] = f"fictional-{index}"
            record["profile"]["summary"] = f"Fictional topic {chr(65 + index)}"
            pairs.extend(pair_candidates(record, index + 1, {"python": 100, "sql": 100}, 42, date(2026, 11, 30), {}))
        first, second = Pools(), Pools()
        for pair in pairs:
            first.add(pair)
        for pair in reversed(pairs):
            second.add(pair)
        a = select_pairs(first, 8)[0]
        b = select_pairs(second, 8)[0]
        self.assertEqual(a, b)
        self.assertEqual(len({p.signature for p in a}), 8)
        self.assertEqual(len({(p.candidate_id, p.skill) for p in a}), 8)
        changed = next(pair_candidates(fictional_record(), 1, {"python": 100, "sql": 100}, 43, date(2026, 11, 30), {}))
        self.assertNotEqual(changed.priority, pair_for(fictional_record()).priority)

    def test_generate_repeatable_exports_preserves_input_and_blanks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "fixture.jsonl"
            source.write_bytes(FIXTURE.read_bytes())
            before = file_identity(source)
            audit = root / "audit.json"
            audit.write_text(json.dumps({"source_identity_after": before,
                                        "skills": {"python": {"profiles": 2}, "sql": {"profiles": 1}},
                                        "counts": {"valid_records": 2, "candidate_skill_pairs": 3}}), encoding="utf-8")
            key = root / "private/key"
            key.parent.mkdir()
            key.write_bytes(KEY)
            for name in ("first", "second"):
                result = generate_pilot(source, audit, root / name, size=3, key_path=key)
                self.assertEqual(result["sample_pairs"], 3)
                self.assertTrue(result["source_unchanged"])
                for reviewer in ("reviewer_a", "reviewer_b"):
                    with (root / name / reviewer / "phase2_review.csv").open(encoding="utf-8-sig", newline="") as handle:
                        rows = list(csv.DictReader(handle))
                    self.assertEqual(len(rows), 3)
                    self.assertTrue(all(row[field] == "" for row in rows for field in REVIEW_FIELDS))
                manifest = (root / name / "phase2_sampling_manifest.json").read_text(encoding="utf-8")
                self.assertNotIn("fictional-001", manifest)
            self.assertEqual(file_identity(source), before)
            for file in (root / "first").rglob("*"):
                if file.is_file():
                    self.assertEqual(file.read_bytes(), (root / "second" / file.relative_to(root / "first")).read_bytes())
            with self.assertRaises(ValueError):
                generate_pilot(source, audit, root / "first", size=3, key_path=key)
            changed = json.loads(audit.read_text())
            changed["source_identity_after"]["sha256"] = "incorrect"
            audit.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                generate_pilot(source, audit, root / "third", size=3, key_path=key)
            self.assertFalse((root / "third").exists())


if __name__ == "__main__":
    unittest.main()
