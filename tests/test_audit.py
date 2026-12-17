"""Audit arithmetic checks using the existing fictional fixture, never real labels."""

from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.audit import DuplicateIndex, FieldInventory, NumericStats, audit_dataset, template

FIXTURE = Path(__file__).parent / "fixtures/candidates.jsonl"


class AuditTests(unittest.TestCase):
    def test_negative_sentinels_remain_distinct_from_null_and_zero(self):
        stats = NumericStats()
        for value in (-1, -1, 0, 50):
            stats.add(value)
        result = stats.result()
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["minus_one_count"], 2)
        self.assertEqual(result["negative_count"], 2)
        self.assertEqual(result["zero_count"], 1)

    def test_field_missing_null_and_empty_have_separate_denominators(self):
        inventory = FieldInventory()
        inventory.visit_record({"items": [{"x": None}, {}, {"x": " "}], "blank": []})
        inventory.visit_record({"items": [], "blank": []})
        result = inventory.result(2)
        self.assertEqual(result["items[].x"]["parent_objects"], 3)
        self.assertEqual(result["items[].x"]["missing_from_parent_objects"], 1)
        self.assertEqual(result["items[].x"]["null"], 1)
        self.assertEqual(result["items[].x"]["blank_string"], 1)
        self.assertEqual(result["items[].x"]["records_present"], 1)
        self.assertEqual(result["items"]["empty_array"], 1)

    def test_dynamic_score_keys_are_not_schema_columns(self):
        inventory = FieldInventory()
        inventory.visit_record({"redrob_signals": {"skill_assessment_scores": {"Python": 70, "SQL": 60}}})
        result = inventory.result(1)
        self.assertEqual(result["redrob_signals.skill_assessment_scores.{skill}"]["occurrences"], 2)
        self.assertNotIn("redrob_signals.skill_assessment_scores.Python", result)

    def test_template_screen_masks_numbers_but_not_skills(self):
        self.assertEqual(template("  Built  3 tools in 1.5 years "), template("built 9 tools in 2.1 years"))
        self.assertNotEqual(template("Used Python"), template("Used Java"))

    def test_duplicate_units_distinguished_from_cross_profile_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            index = DuplicateIndex(Path(directory) / "test.sqlite")
            try:
                index.add("test", "same", 1)
                index.add("test", "same", 1)
                index.add("test", "different", 2)
                result = index.result()["test"]
                self.assertEqual(result["excess_units"], 1)
                self.assertEqual(result["profiles_in_cross_profile_repeated_groups"], 0)
                index.add("test", "same", 2)
                result = index.result()["test"]
                self.assertEqual(result["cross_profile_repeated_groups"], 1)
                self.assertEqual(result["profiles_in_cross_profile_repeated_groups"], 2)
            finally:
                index.db.close()

    def test_full_fixture_audit_counts_and_identity(self):
        before = FIXTURE.read_bytes()
        report = audit_dataset(FIXTURE, as_of=date(2026, 11, 30))
        self.assertEqual(FIXTURE.read_bytes(), before)
        self.assertTrue(report["source_unchanged"])
        self.assertEqual(report["counts"]["valid_records"], 2)
        self.assertEqual(report["counts"]["candidate_skill_pairs"], 3)
        self.assertEqual(report["counts"]["skill_pairs_literal_match_career"], 1)
        self.assertEqual(report["counts"]["skill_pairs_literal_match_project_or_achievement"], 1)
        self.assertEqual(report["counts"]["skill_pairs_literal_match_any_narrative"], 2)
        self.assertEqual(report["skills"]["python"]["profiles"], 2)
        self.assertEqual(report["fields"]["education"]["occurrences"] if "education" in report["fields"] else 0, 0)
        self.assertNotIn("fictional-001", json.dumps(report))
        self.assertNotIn("Built a Python CSV", json.dumps(report))

    def test_invalid_rows_counted_and_duplicate_profiles_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "fixture.jsonl"
            first = FIXTURE.read_bytes().splitlines()[0] + b"\n"
            source.write_bytes(first + first + b"invalid\n")
            report = audit_dataset(source, as_of=date(2026, 11, 30))
        self.assertEqual(report["counts"]["physical_lines"], 3)
        self.assertEqual(report["counts"]["invalid_records"], 1)
        self.assertEqual(report["duplicates"]["candidate_id"]["excess_units"], 1)
        self.assertEqual(report["duplicates"]["ordered_narratives"]["excess_units"], 1)

    def test_near_duplicate_threshold_and_unique_text_cap(self):
        with tempfile.TemporaryDirectory() as directory:
            index = DuplicateIndex(Path(directory) / "test.sqlite")
            try:
                text = " ".join(f"word{i}" for i in range(40))
                variant = text + " extra"
                index.add("career_description", text, 1, text=text)
                index.add("career_description", variant, 2, text=variant)
                self.assertFalse(index.near_career(maximum_unique=1)["completed"])
                result = index.near_career()
                self.assertEqual(result["matched_distinct_text_pairs"], 1)
                self.assertEqual(result["profiles_with_matched_text"], 2)
            finally:
                index.db.close()

    def test_temporal_and_duration_flags(self):
        record = json.loads(FIXTURE.read_text(encoding="utf-8").splitlines()[0])
        record["profile"]["years_of_experience"] = 1
        record["career_history"][0].update(start_date="2020-01-01", end_date="2019-01-01",
                                           duration_months=60, is_current=True)
        record["skills"][0]["duration_months"] = 90
        record["education"] = [{"start_year": 2021, "end_year": 2020}]
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "fixture.jsonl"
            source.write_text(json.dumps(record) + "\n", encoding="utf-8")
            report = audit_dataset(source, as_of=date(2026, 11, 30))
        for key in ("career_end_before_start", "current_job_has_end_date", "education_end_before_start",
                    "skill_duration_gt_experience_plus_12_months",
                    "reported_experience_vs_summed_durations_diff_gt_12_months"):
            self.assertEqual(report["profile_flags"][key], 1)


if __name__ == "__main__":
    unittest.main()
