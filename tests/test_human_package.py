"""Phase III-C integrity tests use fictional fixture packets and no model calls."""

import csv
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from test_dual_review import fixture_root
from skillproof.data.human_package import (BASELINE_RUNS, check_ignored, prepare_package,
                                          validate_package, verified_sources)
from skillproof.labeling.calibration import freeze_selection, hash_file, load_calibration_packets
from skillproof.labeling.dual_review import save_json
from skillproof.schemas.annotation import CSV_FIELDS, REVIEW_FIELDS


def prepared_inputs(root):
    config, _, _ = fixture_root(root)
    settings = config["annotation"]
    selection_path = root / "data/annotation/phase3a/calibration_selection.json"
    selection = freeze_selection(settings["manifest_path"], selection_path, root / "docs/annotation_workflow.md")
    packets = load_calibration_packets(settings["manifest_path"], selection)
    for phase, run_id in BASELINE_RUNS.items():
        target = root / "data/annotation" / phase / "runs" / run_id
        target.mkdir(parents=True)
        save_json(target / "selection.json", selection)
        save_json(target / "packets.json", packets)
        save_json(target / "run.json", {"status": "completed"})
        save_json(target / "preflight.json", {"rubric_sha256": hash_file(root / "docs/annotation_guidelines.md")})
        (target / "rubric.md").write_bytes((root / "docs/annotation_guidelines.md").read_bytes())
    (root / ".gitignore").write_text("/data/\n/reports/\n", encoding="utf-8")
    instructions = root / "docs/instructions.md"
    instructions.write_text("Independent review. Never inspect other reviewer or AI assessments.", encoding="utf-8")
    return instructions, packets


def make_writable(root):
    path = root / "data/annotation/phase3c/source_packets.jsonl"
    if path.exists():
        path.chmod(stat.S_IREAD | stat.S_IWRITE)


class HumanPackageTests(unittest.TestCase):
    def test_rubric_windows_copy_newlines_do_not_change_canonical_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); _, _ = prepared_inputs(root)
            guide = root / "docs/annotation_guidelines.md"
            guide.write_bytes(b"unchanged guide\nsecond line\n")
            for phase, run_id in BASELINE_RUNS.items():
                run = root / "data/annotation" / phase / "runs" / run_id
                (run / "preflight.json").write_text(json.dumps({"rubric_sha256": hash_file(guide)}))
                (run / "rubric.md").write_bytes(b"unchanged guide\r\nsecond line\r\n")
            self.assertEqual(len(verified_sources(root)[1]), 20)
            guide.write_bytes(b"changed guide\nsecond line\n")
            with self.assertRaises(ValueError): verified_sources(root)

    def test_exact_20_blank_separate_csvs_and_readonly_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); instructions, expected = prepared_inputs(root)
            _, _, raw, _ = verified_sources(root)
            try:
                result = prepare_package(root, instructions)
                directory = root / "data/annotation/phase3c"
                self.assertTrue(result["protected_files_unchanged"])
                self.assertTrue(result["privacy"]["all_paths_ignored"])
                self.assertEqual(result["validation"]["pairs_per_csv"], 20)
                self.assertEqual((directory / "source_packets.jsonl").read_bytes(), raw)
                if os.name == "nt":
                    self.assertTrue((directory / "source_packets.jsonl").stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
                else:
                    self.assertFalse((directory / "source_packets.jsonl").stat().st_mode & stat.S_IWUSR)
                paths = [directory / reviewer / "human_review.csv" for reviewer in ("reviewer_a", "reviewer_b")]
                self.assertEqual(paths[0].read_bytes(), paths[1].read_bytes())
                for path in paths:
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        reader = csv.DictReader(handle); rows = list(reader)
                        self.assertEqual(reader.fieldnames, list(CSV_FIELDS))
                    self.assertEqual([r["pair_id"] for r in rows], [p["pair_id"] for p in expected])
                    self.assertTrue(all(row[field] == "" for row in rows for field in REVIEW_FIELDS))
                original_b = paths[1].read_bytes()
                with paths[0].open("a", encoding="utf-8") as handle: handle.write("\n")
                self.assertEqual(paths[1].read_bytes(), original_b)
            finally:
                make_writable(root)

    def test_missing_selection_stops_before_any_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); instructions, _ = prepared_inputs(root)
            (root / "data/annotation/phase3a/calibration_selection.json").unlink()
            with self.assertRaises(ValueError): prepare_package(root, instructions)
            self.assertFalse((root / "data/annotation/phase3c").exists())

    def test_mismatched_baseline_selection_or_packet_stops(self):
        for filename in ("selection.json", "packets.json"):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary); instructions, _ = prepared_inputs(root)
                file = root / "data/annotation/phase3b/runs" / BASELINE_RUNS["phase3b"] / filename
                content = json.loads(file.read_text(encoding="utf-8"))
                if filename == "selection.json": content["pair_ids"].reverse()
                else: content[0]["sources"][0]["text"] = "Changed fictional text"
                file.write_text(json.dumps(content), encoding="utf-8")
                with self.assertRaises(ValueError): prepare_package(root, instructions)
                self.assertFalse((root / "data/annotation/phase3c").exists())

    def test_changed_master_or_original_dataset_stops(self):
        for relative in ("data/candidates.jsonl", "data/annotation/phase2_pilot_template.jsonl"):
            with self.subTest(relative=relative), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary); instructions, _ = prepared_inputs(root)
                with (root / relative).open("ab") as handle: handle.write(b"\n")
                with self.assertRaises(ValueError): prepare_package(root, instructions)
                self.assertFalse((root / "data/annotation/phase3c").exists())

    def test_ai_assessment_in_source_is_rejected_not_blank_repaired(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); instructions, _ = prepared_inputs(root)
            with patch("skillproof.data.human_package.load_calibration_packets") as load:
                load.return_value = [{"pair_id": "fake", "evidence_category": "supported"}]
                with self.assertRaises(ValueError): prepare_package(root, instructions)
            self.assertFalse((root / "data/annotation/phase3c").exists())

    def test_existing_output_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); instructions, _ = prepared_inputs(root)
            try:
                prepare_package(root, instructions)
                path = root / "data/annotation/phase3c/reviewer_a/human_review.csv"
                before = path.read_bytes()
                with self.assertRaises(FileExistsError): prepare_package(root, instructions)
                self.assertEqual(path.read_bytes(), before)
            finally:
                make_writable(root)

    def test_validator_rejects_prefilled_review_and_modified_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); instructions, packets = prepared_inputs(root)
            _, _, raw, _ = verified_sources(root)
            try:
                prepare_package(root, instructions)
                directory = root / "data/annotation/phase3c"
                path = directory / "reviewer_a/human_review.csv"
                original = path.read_bytes()
                for field, value in (("reviewer_confidence", "high"), ("pair_id", "duplicate"), ("source_text", "altered")):
                    path.write_bytes(original)
                    with path.open(encoding="utf-8-sig", newline="") as handle: rows = list(csv.DictReader(handle))
                    rows[0][field] = value
                    with path.open("w", encoding="utf-8-sig", newline="") as handle:
                        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS); writer.writeheader(); writer.writerows(rows)
                    with self.assertRaises(ValueError): validate_package(directory, packets, raw)
                path.write_bytes(original)
                make_writable(root)
                with (directory / "source_packets.jsonl").open("ab") as handle: handle.write(b"\n")
                with self.assertRaises(ValueError): validate_package(directory, packets, raw)
            finally:
                make_writable(root)

    def test_unignored_package_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); instructions, _ = prepared_inputs(root)
            (root / ".gitignore").write_text("# no protection\n", encoding="utf-8")
            with self.assertRaises(ValueError): prepare_package(root, instructions)
            self.assertFalse((root / "data/annotation/phase3c").exists())


if __name__ == "__main__":
    unittest.main()
