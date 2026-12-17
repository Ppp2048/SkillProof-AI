"""Prepare the Phase III-E human handoff only. Never choose final labels."""

import csv
from datetime import datetime, timezone
from pathlib import Path
import stat
import subprocess

from skillproof.data.audit import file_identity
from skillproof.data.human_package import check_ignored, protected_snapshot, read_json
from skillproof.evaluation.human_review import (
    ADJUDICATION_FIELDS, COPIED_FIELDS, WORKSHEET_FIELDS, preflight, reviewer_report,
)
from skillproof.labeling.calibration import hash_file
from skillproof.labeling.dual_review import save_json
from skillproof.schemas.annotation import IDENTITY_FIELDS, REVIEW_FIELDS, csv_safe


STATUS = "HANDOFF PREPARED — AWAITING HUMAN ADJUDICATION"
EXPECTED_REVIEWERS = {
    "reviewer_a": "ca7b0b793d5677c6bde827c9b47faf234ecf889e88fbf95c48923cc2ad943b1f",
    "reviewer_b": "e921d71935f769c40ab4bac37be51c5843aef35a63a6a40ec2d99dd314770098",
}
EXPECTED_DATASET = "de7b8cae39a9f9378a2cd4f8153bfc1f84960bce0ae520f263423d129df4b335"
HASH_CORRECTION = {
    "original_expected_hash": "e921d71935f769c40ab4bac37be51c5843a6a40ec2d99dd314770098",
    "corrected_expected_hash": EXPECTED_REVIEWERS["reviewer_b"],
    "authority": "User confirmation on 2026-12-01 (Asia/Calcutta), matching the Phase III-D record",
    "scope": "Correction of a 56-character transcription to the recorded 64-character expected SHA-256 only; source submission unchanged",
}
DOCS = ("annotation_guidelines.md", "annotation_workflow.md", "phase2_evaluation_plan.md")
REQUIRED = tuple("docs/" + name for name in DOCS) + (
    "data/annotation/phase3c/reviewer_a/human_review.csv",
    "data/annotation/phase3c/reviewer_b/human_review.csv",
    "data/annotation/phase3c/source_packets.jsonl", "data/annotation/phase3c/README.md",
    "data/annotation/phase3d/adjudication/adjudication_worksheet.csv",
    "data/annotation/phase3d/adjudication/README.md",
    "data/annotation/phase3d/derived/reviewer_agreement.json",
    "data/annotation/phase3d/derived/evidence_quality.json",
    "data/annotation/phase3d/derived/integrity.json",
    "reports/phase3d/human_agreement_report.md", "reports/phase3d/evidence_quality_report.md",
    "reports/phase3d/ai_vs_human_evaluation.md", "reports/phase3d/phase3d_completion_report.md",
)
FINAL_CITATIONS = ("final_primary_quote", "final_primary_source_path", "final_secondary_quote",
                  "final_secondary_source_path", "final_counterevidence_quote", "final_counterevidence_source_path")
DISAGREEMENT_FIELDS = ("adjudicator_id", "final_claim_status", "final_evidence_category", *FINAL_CITATIONS,
                       "adjudication_rationale", "confidence", "unresolved", "unresolved_reason")
EVIDENCE_FIELDS = ("adjudicator_id", "evidence_quality_decision", "final_evidence_category", *FINAL_CITATIONS,
                   "review_rationale", "confidence", "unresolved", "unresolved_reason")
CONTEXT_FIELDS = (*IDENTITY_FIELDS, "source_text", "phase3d_flags", "phase3d_recorded_reason", "rubric_reference",
                  *(name + "_" + field for name in EXPECTED_REVIEWERS for field in REVIEW_FIELDS))
TABLES = {
    "disagreement_cases.csv": (CONTEXT_FIELDS + DISAGREEMENT_FIELDS, DISAGREEMENT_FIELDS),
    "evidence_review_cases.csv": (CONTEXT_FIELDS + ("original_agreed_category",) + EVIDENCE_FIELDS, EVIDENCE_FIELDS),
}


def read_csv(path, fields):
    csv.field_size_limit(10_000_000)
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        if reader.fieldnames != list(fields) or any(set(r) != set(fields) or None in r.values() for r in rows):
            raise ValueError("STOP: malformed handoff/worksheet CSV: " + str(path))
    return rows


def validate_worksheet(path, reviews):
    paired = list(zip(reviews["reviewer_a"], reviews["reviewer_b"]))
    paired.sort(key=lambda ab: all(ab[0][f] == ab[1][f] for f in ("claim_status", "evidence_category")))
    expected = []
    for a, b in paired:
        row = {k: a[k] for k in ("pair_id", "candidate_pseudonym", "claimed_skill")}
        for name, review in (("reviewer_a", a), ("reviewer_b", b)):
            row.update({name + "_" + field: review[field] for field in COPIED_FIELDS})
        row.update(dict.fromkeys(ADJUDICATION_FIELDS, ""))
        expected.append({k: csv_safe(v) for k, v in row.items()})
    if read_csv(path, WORKSHEET_FIELDS) != expected:
        raise ValueError("STOP: Phase III-D worksheet differs from original reviews or is no longer blank")


def select_tasks(ids, report, quality):
    notes = quality["human_pair_notes"]
    if len(notes) != 20 or {n["pair_id"] for n in notes} != set(ids):
        raise ValueError("STOP: Phase III-D human notes do not uniquely cover the frozen 20 pairs")
    indexed = {n["pair_id"]: n for n in notes}
    for note in notes:
        if (not isinstance(note["flags"], list) or any(not isinstance(f, str) or not f for f in note["flags"])
                or not isinstance(note["note"], str) or not note["note"].strip()):
            raise ValueError("STOP: invalid recorded flag/reason")
    disagreements = report["disagreement_pair_ids"]
    flagged = {pid for pid, n in indexed.items() if n["flags"]}
    evidence = [pid for pid in ids if pid in flagged and pid not in disagreements]
    if (len(disagreements) != 2 or len(set(disagreements)) != 2 or not set(disagreements) <= flagged
            or len(flagged) != 10 or len(evidence) != 8 or quality["human_targeted_flagged_pairs"] != 10):
        raise ValueError("STOP: expected exactly two disagreements and eight additional recorded flagged agreements")
    return disagreements, evidence, indexed


def audit(root):
    root = Path(root)
    missing = [p for p in REQUIRED if not (root / p).is_file()]
    if missing:
        raise ValueError("STOP: mandatory artifacts missing: " + ", ".join(missing))
    hashes = {name: hash_file(root / "data/annotation/phase3c" / name / "human_review.csv") for name in EXPECTED_REVIEWERS}
    if hashes != EXPECTED_REVIEWERS:
        raise ValueError("STOP: original reviewer SHA-256 mismatch; no repair or replacement permitted")
    recorded = read_json(root / "data/annotation/phase3d/derived/integrity.json")
    if recorded["human_sha256"] != hashes:
        raise ValueError("STOP: reviewer hashes differ from the Phase III-D record")
    selection, packets, reviews, dataset = preflight(root)
    if dataset["sha256"] != EXPECTED_DATASET:
        raise ValueError("STOP: original dataset SHA-256 mismatch")
    report = reviewer_report(reviews, packets)
    if report != read_json(root / "data/annotation/phase3d/derived/reviewer_agreement.json"):
        raise ValueError("STOP: human agreement differs from the Phase III-D record")
    validate_worksheet(root / "data/annotation/phase3d/adjudication/adjudication_worksheet.csv", reviews)
    quality = read_json(root / "data/annotation/phase3d/derived/evidence_quality.json")
    disagreements, evidence, notes = select_tasks(selection["pair_ids"], report, quality)
    return {"selection": selection, "packets": packets, "reviews": reviews, "dataset": dataset,
            "report": report, "disagreements": disagreements, "evidence": evidence, "notes": notes,
            "source_sha256": {p: hash_file(root / p) for p in REQUIRED}}


def task_rows(checked):
    reviews = {name: {r["pair_id"]: r for r in rows} for name, rows in checked["reviews"].items()}
    result = {}
    for filename, ids in (("disagreement_cases.csv", checked["disagreements"]),
                          ("evidence_review_cases.csv", checked["evidence"])):
        fields, blank_fields = TABLES[filename]
        rows = []
        for pid in ids:
            a = reviews["reviewer_a"][pid]
            row = {f: a[f] for f in (*IDENTITY_FIELDS, "source_text")}
            note = checked["notes"][pid]
            row.update(phase3d_flags="; ".join(note["flags"]), phase3d_recorded_reason=note["note"],
                       rubric_reference="../reference/annotation_guidelines.md#decision-sequence-and-difficult-boundaries")
            for name, indexed in reviews.items():
                row.update({name + "_" + f: indexed[pid][f] for f in REVIEW_FIELDS})
            if filename == "evidence_review_cases.csv":
                row["original_agreed_category"] = a["evidence_category"]
            row.update(dict.fromkeys(blank_fields, ""))
            rows.append({f: csv_safe(row[f]) for f in fields})
        result[filename] = rows
    return result


def snapshot(root):
    root = Path(root)
    result = {p: v for p, v in protected_snapshot(root).items()
              if not (root / p).is_relative_to(root / "data/annotation/phase3e")
              and not (root / p).is_relative_to(root / "reports/phase3e")}
    for folder in ("data/annotation/phase3c", "reports/phase3c"):
        for path in (root / folder).rglob("*"):
            if path.is_file():
                result[str(path.relative_to(root))] = file_identity(path)
    for name in DOCS:
        result["docs/" + name] = file_identity(root / "docs" / name)
    return result


def validate_handoff(root, checked):
    root = Path(root)
    output = root / "data/annotation/phase3e"
    for name, expected in task_rows(checked).items():
        actual = read_csv(output / "adjudication" / name, TABLES[name][0])
        if actual != expected:
            raise ValueError("STOP: altered context, task IDs, flags, columns or nonblank human decisions in " + name)
    if (output / "source_packets.jsonl").read_bytes() != (root / "data/annotation/phase3c/source_packets.jsonl").read_bytes():
        raise ValueError("STOP: handoff source packet bytes differ")
    for name in DOCS:
        if (output / "reference" / name).read_bytes() != (root / "docs" / name).read_bytes():
            raise ValueError("STOP: handoff canonical document differs: " + name)
    allowed = {"source_packets.jsonl", "phase3e_manifest.json", "adjudication/README.md",
               *("adjudication/" + name for name in TABLES), *("reference/" + name for name in DOCS)}
    actual_paths = {p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()}
    if actual_paths - allowed or (allowed - {"phase3e_manifest.json"}) - actual_paths:
        raise ValueError("STOP: missing or unexpected handoff file; private/AI artifacts are forbidden")
    return {"source_pairs": 20, "disagreement_rows": 2, "evidence_review_rows": 8,
            "all_decision_fields_blank": True, "original_reviews_preserved": True,
            "exact_source_and_canonical_copies": True, "recorded_flags_preserved": True,
            "ai_assessments_included": False, "private_mapping_or_key_copied": False}


def prepare(root):
    root = Path(root).resolve()
    output, reports = root / "data/annotation/phase3e", root / "reports/phase3e"
    if output.exists() or reports.exists():
        raise FileExistsError("Phase III-E output exists; refusing to overwrite any handoff or human work")
    before = snapshot(root)
    checked = audit(root)
    instructions = (root / "docs/phase3e_adjudicator_instructions.md").read_bytes()
    # Reuse actual Git ignore semantics; also check this phase's tracked paths.
    privacy = check_ignored(root, ["data/annotation/phase3e/adjudication/disagreement_cases.csv",
        "data/annotation/phase3e/adjudication/evidence_review_cases.csv", "data/annotation/phase3e/source_packets.jsonl",
        "data/annotation/phase3e/phase3e_manifest.json", "data/annotation/phase3e/submissions/returned.csv",
        "reports/phase3e/phase3e_handoff_report.md"])
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--", "data/annotation/phase3e", "reports/phase3e"],
                             capture_output=True, text=True, encoding="utf-8")
    if tracked.returncode == 0 and tracked.stdout.strip():
        raise ValueError("STOP: Phase III-E paths are tracked")
    privacy.pop("tracked_phase3c_files", None)
    privacy["tracked_phase3e_files"] = 0
    (output / "adjudication").mkdir(parents=True)
    (output / "reference").mkdir()
    (output / "submissions").mkdir()
    reports.mkdir(parents=True)
    for name, rows in task_rows(checked).items():
        with (output / "adjudication" / name).open("x", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=TABLES[name][0])
            writer.writeheader()
            writer.writerows(rows)
    with (output / "adjudication/README.md").open("xb") as handle:
        handle.write(instructions)
    copies = [(root / "data/annotation/phase3c/source_packets.jsonl", output / "source_packets.jsonl")]
    copies += [(root / "docs" / name, output / "reference" / name) for name in DOCS]
    for source, destination in copies:
        with destination.open("xb") as handle:
            handle.write(source.read_bytes())
        destination.chmod(stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    validation = validate_handoff(root, checked)
    # Check every exported path, including documentation, provenance and future submissions.
    privacy = check_ignored(root, [p.relative_to(root).as_posix() for p in output.rglob("*") if p.is_file()] + [
        "data/annotation/phase3e/phase3e_manifest.json", "data/annotation/phase3e/submissions/returned.csv",
        "reports/phase3e/integrity.json", "reports/phase3e/phase3e_integrity_report.md",
        "reports/phase3e/phase3e_handoff_report.md", "reports/phase3e/test_results.txt"])
    privacy.pop("tracked_phase3c_files", None)
    privacy["tracked_phase3e_files"] = 0
    after = snapshot(root)
    if before != after:
        raise RuntimeError("STOP: protected artifacts changed; do not distribute handoff")
    manifest = {"status": STATUS, "created_utc": datetime.now(timezone.utc).isoformat(),
        "rubric_version": "phase2.1", "pair_ids": checked["selection"]["pair_ids"],
        "disagreement_pair_ids": checked["disagreements"], "evidence_review_pair_ids": checked["evidence"],
        "source_sha256": checked["source_sha256"], "reviewer_sha256": EXPECTED_REVIEWERS,
        "dataset_identity": checked["dataset"], "expected_hash_correction": HASH_CORRECTION,
        "selection_sha256": hash_file(root / "data/annotation/phase3a/calibration_selection.json"),
        "validation": validation, "privacy": privacy,
        "protected_file_count": len({(root / p).resolve() for p in before}),
        "protected_identity_entry_count": len(before),
        "protected_files_unchanged": True, "adjudicator_id": None, "adjudicator_independence": "not_yet_supplied",
        "independence_limitation": "Identity, relationship to the original reviewers and prior exposure must be disclosed by the human; independent adjudication is not established.",
        "human_decisions_received": False, "final_reference_created": False,
        "reference_scope": "20-pair development/calibration material, not an independent final test set",
        "output_sha256": {p.relative_to(output).as_posix(): hash_file(p) for p in output.rglob("*") if p.is_file()}}
    save_json(output / "phase3e_manifest.json", manifest)
    save_json(reports / "integrity.json", {"protected_before": before, "protected_after": after,
                                          "protected_files_unchanged": True, "expected_hash_correction": HASH_CORRECTION})
    return manifest
