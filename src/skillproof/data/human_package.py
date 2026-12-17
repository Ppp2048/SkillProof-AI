"""Prepare blank, local human-review packets from an existing frozen selection.

No sampling, inference, labels, identity mapping or secret key is used for export.
Reuse the established Phase II CSV writer and human validation contract.
"""

import csv
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

from skillproof.data.audit import file_identity
from skillproof.data.pilot import write_csv
from skillproof.labeling.calibration import hash_file, load_calibration_packets
from skillproof.labeling.dual_review import save_json
from skillproof.schemas.annotation import CSV_FIELDS, REVIEW_FIELDS, validate_review, validate_template


BASELINE_RUNS = {"phase3a": "20261130T100553Z_f44613b5", "phase3b": "20261130T130205Z_d4a958e7"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def verified_sources(root):
    """Fail closed before creating output; never create or replace a selection."""
    root = Path(root).resolve()
    selection_path = root / "data/annotation/phase3a/calibration_selection.json"
    if not selection_path.is_file():
        raise ValueError("STOP: frozen Phase III-A selection is missing")
    selection = read_json(selection_path)
    manifest_path = root / "data/annotation/phase2_sampling_manifest.json"
    packets = load_calibration_packets(manifest_path, selection)
    for phase, run_id in BASELINE_RUNS.items():
        run = root / "data/annotation" / phase / "runs" / run_id
        if read_json(run / "selection.json") != selection or read_json(run / "packets.json") != packets:
            raise ValueError("STOP: Phase II source records or frozen IDs differ from " + phase)
        if read_json(run / "run.json")["status"] != "completed":
            raise ValueError("STOP: expected completed baseline run")
    manifest = read_json(manifest_path)
    for relative, expected in manifest["artifact_sha256"].items():
        if hash_file(manifest_path.parent / relative) != expected:
            raise ValueError("STOP: a Phase II artifact differs from the frozen manifest")
    if hash_file(root / "docs/annotation_workflow.md") != selection["workflow_sha256"]:
        raise ValueError("STOP: canonical workflow differs from the frozen selection")
    for phase, run_id in BASELINE_RUNS.items():
        run = root / "data/annotation" / phase / "runs" / run_id
        guide = root / "docs/annotation_guidelines.md"
        # Calibration saved rubric copies with Windows CRLF. Verify the canonical
        # original hash recorded at inference, plus equal decoded rubric content.
        if (hash_file(guide) != read_json(run / "preflight.json")["rubric_sha256"]
                or guide.read_text(encoding="utf-8") != (run / "rubric.md").read_text(encoding="utf-8")):
            raise ValueError("STOP: canonical rubric differs from the calibration rubric")
    source_identity = file_identity(root / "data/candidates.jsonl")
    if source_identity != manifest["source_identity_after"]:
        raise ValueError("STOP: original dataset identity changed")
    # Keep the original UTF-8 JSONL line bytes, including original escaping/newlines.
    selected = set(selection["pair_ids"])
    lines = {}
    with (manifest_path.parent / "phase2_pilot_template.jsonl").open("rb") as handle:
        for line in handle:
            packet = json.loads(line)
            if packet["pair_id"] in selected:
                if packet["pair_id"] in lines:
                    raise ValueError("STOP: duplicate selected source record")
                lines[packet["pair_id"]] = line
    raw = b"".join(lines[pair_id] for pair_id in selection["pair_ids"])
    if [json.loads(line) for line in raw.splitlines()] != packets:
        raise ValueError("STOP: exact source correspondence could not be established")
    return selection, packets, raw, source_identity


def protected_snapshot(root):
    """Hash earlier artifacts without copying any mapping/key into the package."""
    root = Path(root)
    paths = [root / "data/candidates.jsonl", root / ".gitignore",
             root / "docs/annotation_guidelines.md", root / "docs/annotation_workflow.md"]
    for folder in ("data/annotation", "data/annotation_private", "reports"):
        paths.extend(p for p in (root / folder).rglob("*") if p.is_file()
                     and not p.is_relative_to(root / "data/annotation/phase3c")
                     and not p.is_relative_to(root / "reports/phase3c"))
    return {str(p.relative_to(root)): file_identity(p) for p in paths}


def check_ignored(root, relative_paths):
    """Use real Git ignore semantics in isolation, without initializing this workspace."""
    root = Path(root)
    with tempfile.TemporaryDirectory(prefix="skillproof-ignore-") as temporary:
        isolated = Path(temporary)
        (isolated / ".gitignore").write_bytes((root / ".gitignore").read_bytes())
        subprocess.run(["git", "init", "--quiet", str(isolated)], check=True, capture_output=True)
        checked = subprocess.run(["git", "-C", str(isolated), "check-ignore", "--no-index", "-z", "--stdin"],
                                 input=("\0".join(relative_paths) + "\0").encode("utf-8"), capture_output=True)
        matched = set(checked.stdout.decode("utf-8").rstrip("\0").split("\0"))
        if checked.returncode not in (0, 1) or matched != set(relative_paths):
            raise ValueError("STOP: package files are not all covered by .gitignore")
    # Ignore rules do not protect already tracked files in a later initialized repo.
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--", "data/annotation/phase3c", "reports/phase3c"],
                             capture_output=True, text=True, encoding="utf-8")
    if tracked.returncode == 0 and tracked.stdout.strip():
        raise ValueError("STOP: Phase III-C material is already Git tracked")
    return {"all_paths_ignored": True, "paths_checked": len(relative_paths),
            "method": "git check-ignore --no-index in isolated temporary repository",
            "workspace_git_available": tracked.returncode == 0, "tracked_phase3c_files": 0}


def validate_package(directory, packets, raw_source):
    directory = Path(directory)
    ids = [p["pair_id"] for p in packets]
    if len(ids) != 20 or len(set(ids)) != 20:
        raise ValueError("Exactly 20 unique source pairs required")
    for packet in packets:
        validate_template(packet)
    if (directory / "source_packets.jsonl").read_bytes() != raw_source:
        raise ValueError("Exported source records differ from original JSONL bytes")
    orders = []
    csv.field_size_limit(10_000_000)
    for reviewer in ("reviewer_a", "reviewer_b"):
        with (directory / reviewer / "human_review.csv").open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != list(CSV_FIELDS):
                raise ValueError("CSV schema/column order changed")
            rows = list(reader)
        order = [row["pair_id"] for row in rows]
        if order != ids:
            raise ValueError("CSV must contain exactly the frozen 20 IDs in identical order")
        for row, packet in zip(rows, packets):
            if any(row[field] != "" for field in REVIEW_FIELDS):
                raise ValueError("Human annotation fields must all be blank")
            if validate_review(row, packet, complete=False):
                raise ValueError("CSV source context/identity differs from frozen template")
        orders.append(order)
    if os.path.samefile(directory / "reviewer_a/human_review.csv", directory / "reviewer_b/human_review.csv"):
        raise ValueError("Reviewer files must be separate editable files")
    return {"pairs_per_csv": 20, "unique_ids_per_csv": 20, "identical_order": orders[0] == orders[1],
            "source_records_byte_exact": True, "all_human_fields_blank": True,
            "blank_fields_per_row": len(REVIEW_FIELDS), "ai_assessment_fields_included": False,
            "independent_csv_files": True}


def prepare_package(root, instruction_path):
    root = Path(root).resolve()
    selection, packets, raw, source_identity = verified_sources(root)
    output = root / "data/annotation/phase3c"
    reports = root / "reports/phase3c"
    if output.exists() or reports.exists():
        raise FileExistsError("Phase III-C directories already exist; refusing to overwrite any work")
    instructions = Path(instruction_path).read_bytes()
    privacy = check_ignored(root, ["data/annotation/phase3c/reviewer_a/human_review.csv",
                                "data/annotation/phase3c/reviewer_b/human_review.csv",
                                "data/annotation/phase3c/source_packets.jsonl", "data/annotation/phase3c/README.md",
                                "reports/phase3c/package_preparation.md", "reports/phase3c/integrity.json",
                                "reports/phase3c/test_results.txt"])
    before = protected_snapshot(root)
    output.mkdir(parents=True)
    reports.mkdir(parents=True)
    for reviewer in ("reviewer_a", "reviewer_b"):
        (output / reviewer).mkdir()
        write_csv(output / reviewer / "human_review.csv", packets)
    with (output / "source_packets.jsonl").open("xb") as handle:
        handle.write(raw)
    with (output / "README.md").open("xb") as handle:
        handle.write(instructions)
    validation = validate_package(output, packets, raw)
    # On Windows this sets the read-only file attribute; reviewer CSVs stay writable.
    (output / "source_packets.jsonl").chmod(stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    after = protected_snapshot(root)
    if before != after:
        raise RuntimeError("Protected files changed; package must not be distributed")
    provenance = {"status": "prepared", "baseline_runs": BASELINE_RUNS,
                  "selection_sha256": hash_file(root / "data/annotation/phase3a/calibration_selection.json"),
                  "source_identity_before": source_identity,
                  "source_identity_after": file_identity(root / "data/candidates.jsonl"),
                  "protected_files_unchanged": before == after, "protected_file_count": len(before),
                  "protected_before": before, "protected_after": after,
                  "validation": validation, "privacy": privacy,
                  "output_sha256": {str(p.relative_to(root)): hash_file(p) for p in output.rglob("*") if p.is_file()}}
    save_json(reports / "integrity.json", provenance)
    return provenance
