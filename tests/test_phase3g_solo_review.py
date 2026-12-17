from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from skillproof.evaluation import solo_review


class SoloReviewTests(unittest.TestCase):
    def setUp(self):
        self.expected = [
            {"case_id": "p_one", "skill_claim": "Python", "candidate_evidence": "[skills[0].name]\nPython"},
            {"case_id": "p_two", "skill_claim": "SQL", "candidate_evidence": "[skills[1].name]\nSQL"},
        ]

    def complete_records(self):
        return [
            {"case_id": row["case_id"], "skill_claim": row["skill_claim"],
             "candidate_evidence": row["candidate_evidence"], "human_label": label,
             "review_completed": "Complete", "reviewed_at_local": 46000.5,
             "_row_number": line}
            for row, label, line in zip(self.expected, ("supported", "mention_only"), (6, 7))
        ]

    @staticmethod
    def formula_metadata(records):
        return {"formulas": {
            row["case_id"]: {
                "review_completed": f'IF(E{row["_row_number"]}="","Pending","Complete")',
                "reviewed_at_local": f'IF(E{row["_row_number"]}="","",IF(G{row["_row_number"]}="",NOW(),G{row["_row_number"]}))',
            } for row in records
        }}

    def test_labels_are_exact_canonical_set(self):
        self.assertEqual(set(solo_review.LABELS), {
            "mention_only", "supported", "strongly_demonstrated", "abstain_insufficient_evidence"
        })

    def test_complete_submission_requires_exact_unique_ids_and_allowed_labels(self):
        records = self.complete_records()
        metadata = self.formula_metadata(records)
        status = solo_review.inspect_human_submission(records, metadata, self.expected)
        self.assertTrue(status["complete"])
        self.assertEqual(status["valid_labels"], 2)

    def test_duplicate_ids_are_blocked(self):
        records = self.complete_records()
        records[1]["case_id"] = records[0]["case_id"]
        status = solo_review.inspect_human_submission(records, self.formula_metadata(records), self.expected)
        self.assertFalse(status["complete"])
        self.assertEqual(status["duplicates"], ["p_one"])
        self.assertIn("p_two", status["missing_ids"])

    def test_invalid_and_blank_labels_are_not_counted_as_complete(self):
        records = self.complete_records()
        records[0]["human_label"] = "proficient"
        records[1]["human_label"] = ""
        status = solo_review.inspect_human_submission(records, self.formula_metadata(records), self.expected)
        self.assertFalse(status["complete"])
        self.assertEqual(status["valid_labels"], 0)
        self.assertEqual(status["missing_labels"], 1)
        self.assertEqual(status["invalid_labels"][0]["value"], "proficient")

    def test_immutable_claim_and_evidence_must_match_frozen_assignment(self):
        records = self.complete_records()
        records[0]["candidate_evidence"] += " changed"
        status = solo_review.inspect_human_submission(records, self.formula_metadata(records), self.expected)
        self.assertFalse(status["complete"])
        self.assertEqual(status["immutable_mismatches"], [{"pair_id": "p_one", "field": "candidate_evidence"}])

    def test_missing_or_wrong_completion_formulas_block_finalization(self):
        records = self.complete_records()
        metadata = self.formula_metadata(records)
        metadata["formulas"]["p_one"]["reviewed_at_local"] = "NOW()"
        status = solo_review.inspect_human_submission(records, metadata, self.expected)
        self.assertFalse(status["complete"])
        self.assertIn({"pair_id": "p_one", "field": "reviewed_at_local"}, status["formula_issues"])

    def test_timestamp_must_be_calculated_for_every_submitted_label(self):
        records = self.complete_records()
        records[1]["reviewed_at_local"] = ""
        status = solo_review.inspect_human_submission(records, self.formula_metadata(records), self.expected)
        self.assertFalse(status["complete"])
        self.assertEqual(status["timestamp_missing_ids"], ["p_two"])

    def test_completion_status_must_match_label_presence(self):
        records = self.complete_records()
        records[0]["review_completed"] = "Pending"
        status = solo_review.inspect_human_submission(records, self.formula_metadata(records), self.expected)
        self.assertFalse(status["complete"])
        self.assertEqual(status["completion_status_issues"][0]["pair_id"], "p_one")

    def test_excel_timestamp_serials_are_reported_as_iso_local_values(self):
        self.assertEqual(solo_review._iso_timestamp(46000.5), "2025-12-09T12:00:00")

    def test_human_machine_confusion_counts_use_explicit_denominator(self):
        records = self.complete_records()
        status = solo_review.inspect_human_submission(records, self.formula_metadata(records), self.expected)
        machine = {
            "reviewer_a": {"p_one": "supported", "p_two": "supported"},
            "reviewer_b": {"p_one": "strongly_demonstrated", "p_two": "mention_only"},
        }
        report = solo_review.build_comparison_report(self.expected, records, machine, status)
        a = report["human_vs_machine"]["reviewer_a"]
        self.assertEqual(a["denominator"], 2)
        self.assertEqual(a["matches"], 1)
        self.assertEqual(a["disagreements"], 1)
        self.assertEqual(a["confusion_matrix_human_rows_machine_columns"]["mention_only"]["supported"], 1)
        self.assertEqual(report["any_machine_disagreement"]["cases"], 2)
        self.assertTrue(any("single-human" in text for text in report["interpretation_limits"]))

    def test_no_machine_outputs_are_read_until_all_human_labels_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            workbook = Path(directory) / "review.xlsx"
            workbook.write_bytes(b"placeholder")
            records = self.complete_records()
            records[1]["human_label"] = ""
            with patch.object(solo_review, "load_expected_cases", return_value=self.expected), \
                 patch.object(solo_review, "read_review_workbook", return_value=(records, self.formula_metadata(records))), \
                 patch.object(solo_review, "load_machine_assessments", side_effect=AssertionError("machine files read early")):
                result = solo_review.finalize_if_complete(Path(directory), workbook, Path(directory) / "reports")
            self.assertFalse(result["complete"])
            self.assertEqual(result["reports"], [])

    def test_xlsx_reader_preserves_multiline_evidence_and_reads_timestamp_formula(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.xlsx"
            strings = [*solo_review.REVIEW_HEADERS, "p_one", "Python", "[skills[0].name]\nPython\nsecond line", "supported", "Complete"]
            shared = "".join(f'<si><t xml:space="preserve">{_xml(text)}</t></si>' for text in strings)
            cells = [f'<c r="{cell}" t="s"><v>{index}</v></c>' for cell, index in zip(
                ("B5", "C5", "D5", "E5", "F5", "G5"), range(6))]
            cells += [f'<c r="B6" t="s"><v>6</v></c>', f'<c r="C6" t="s"><v>7</v></c>',
                      f'<c r="D6" t="s"><v>8</v></c>', f'<c r="E6" t="s"><v>9</v></c>',
                      '<c r="F6" t="str"><f>IF(E6="","Pending","Complete")</f><v>Complete</v></c>',
                      '<c r="G6" s="1"><f>IF(E6="","",IF(G6="",NOW(),G6))</f><v>46000.5</v></c>']
            sheet = '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="5">' + ''.join(cells[:6]) + '</row><row r="6">' + ''.join(cells[6:]) + '</row></sheetData></worksheet>'
            workbook_xml = '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Review" sheetId="1" r:id="rId1"/></sheets></workbook>'
            rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/></Relationships>'
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("xl/workbook.xml", workbook_xml)
                archive.writestr("xl/_rels/workbook.xml.rels", rels)
                archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{shared}</sst>')
                archive.writestr("xl/worksheets/sheet1.xml", sheet)
            records, metadata = solo_review.read_review_workbook(path)
            self.assertEqual(records[0]["candidate_evidence"], "[skills[0].name]\nPython\nsecond line")
            self.assertEqual(records[0]["reviewed_at_local"], "46000.5")
            self.assertIsNotNone(metadata["formulas"]["p_one"]["reviewed_at_local"])

    def test_xlsx_reader_expands_excel_shared_formulas_for_every_row(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shared.xlsx"
            expected = [
                {"case_id": "p_one", "skill_claim": "Python", "candidate_evidence": "evidence one"},
                {"case_id": "p_two", "skill_claim": "SQL", "candidate_evidence": "evidence two"},
            ]
            strings = [*solo_review.REVIEW_HEADERS, "p_one", "Python", "evidence one", "supported",
                       "Complete", "p_two", "SQL", "evidence two", "mention_only"]
            shared = "".join(f'<si><t xml:space="preserve">{_xml(text)}</t></si>' for text in strings)
            rows = [
                '<row r="5">' + "".join(f'<c r="{cell}" t="s"><v>{i}</v></c>' for i, cell in enumerate(("B5", "C5", "D5", "E5", "F5", "G5"))) + '</row>',
                '<row r="6"><c r="B6" t="s"><v>6</v></c><c r="C6" t="s"><v>7</v></c><c r="D6" t="s"><v>8</v></c><c r="E6" t="s"><v>9</v></c><c r="F6" t="str"><f t="shared" si="0" ref="F6:F7">IF(E6="","Pending","Complete")</f><v>Complete</v></c><c r="G6"><f t="shared" si="1" ref="G6:G7">IF(E6="","",IF(G6="",NOW(),G6))</f><v>46000.5</v></c></row>',
                '<row r="7"><c r="B7" t="s"><v>11</v></c><c r="C7" t="s"><v>12</v></c><c r="D7" t="s"><v>13</v></c><c r="E7" t="s"><v>14</v></c><c r="F7" t="str"><f t="shared" si="0"/><v>Complete</v></c><c r="G7"><f t="shared" si="1"/><v>46001.5</v></c></row>',
            ]
            sheet = '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + "".join(rows) + '</sheetData></worksheet>'
            workbook_xml = '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Review" sheetId="1" r:id="rId1"/></sheets></workbook>'
            rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/></Relationships>'
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("xl/workbook.xml", workbook_xml)
                archive.writestr("xl/_rels/workbook.xml.rels", rels)
                archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{shared}</sst>')
                archive.writestr("xl/worksheets/sheet1.xml", sheet)
            records, metadata = solo_review.read_review_workbook(path)
            status = solo_review.inspect_human_submission(records, metadata, expected)
            self.assertEqual(metadata["formulas"]["p_two"]["review_completed"], 'IF(E7="","Pending","Complete")')
            self.assertEqual(metadata["formulas"]["p_two"]["reviewed_at_local"], 'IF(E7="","",IF(G7="",NOW(),G7))')
            self.assertTrue(status["complete"])

    def test_generated_workbook_has_380_blank_rows_and_one_human_label_dropdown(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "solo.xlsx"
            cases = [
                {"case_id": f"p_{index:03}", "skill_claim": "Python", "candidate_evidence": f"[skills[0].name]\nPython\ncase {index}"}
                for index in range(solo_review.EXPECTED_CASE_COUNT)
            ]
            solo_review.write_solo_review_workbook(path, cases)
            records, metadata = solo_review.read_review_workbook(path)
            status = solo_review.inspect_human_submission(records, metadata, cases)
            self.assertEqual(len(records), 380)
            self.assertEqual(status["valid_labels"], 0)
            self.assertEqual(status["missing_labels"], 380)
            self.assertFalse(status["invalid_labels"])
            with zipfile.ZipFile(path) as archive:
                review_xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
                workbook_xml = archive.read("xl/workbook.xml").decode("utf-8")
                self.assertEqual(review_xml.count("<dataValidation "), 1)
                self.assertIn('sqref="E6:E385"', review_xml)
                self.assertIn('"mention_only,supported,strongly_demonstrated,abstain_insufficient_evidence"', review_xml)
                self.assertIn('iterate="1" iterateCount="100" iterateDelta="0.001"', workbook_xml)

    def test_workbook_writer_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "already.xlsx"
            path.write_bytes(b"preserve")
            cases = [
                {"case_id": f"p_{index:03}", "skill_claim": "Python", "candidate_evidence": "text"}
                for index in range(solo_review.EXPECTED_CASE_COUNT)
            ]
            with self.assertRaises(FileExistsError):
                solo_review.write_solo_review_workbook(path, cases)
            self.assertEqual(path.read_bytes(), b"preserve")


def _xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


if __name__ == "__main__":
    unittest.main()
