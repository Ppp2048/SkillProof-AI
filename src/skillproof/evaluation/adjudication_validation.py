"""Read-only mechanical checks for completed Phase III-E task CSVs.

Semantic adequacy and disclosure truth require a separately documented review.
This module never selects categories, repairs cells or creates reference labels.
"""

import csv
from collections import Counter
from pathlib import Path
import re

from skillproof.data.adjudication_handoff import TABLES
from skillproof.schemas.annotation import ABSTENTION_REASONS, CATEGORIES, CLAIM_STATUSES


def validate_completed(path, template_rows, packets, task_filename):
    """Return field-level findings without altering even malformed submissions.

Record numbers are 1-based CSV data records, not physical lines (multiline cells).
Immutable fields are compared by pair ID against the frozen task, not row position.
"""
    path = Path(path)
    fields, editable = TABLES[task_filename]
    findings, citations, cases = [], [], []

    def issue(record, pair_id, field, reason):
        findings.append({"file": str(path), "record": record, "pair_id": pair_id,
                         "field": field, "reason": reason})

    try:
        csv.field_size_limit(10_000_000)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            rows = list(reader)
            header = reader.fieldnames
    except (OSError, UnicodeError, csv.Error) as exc:
        issue(None, None, "file", f"Unreadable CSV: {type(exc).__name__}")
        return {"valid": False, "findings": findings, "citations": [], "cases": [], "records": 0}
    if header != list(fields):
        issue(None, None, "header", "Expected exact Phase III-E task schema and column order")
    expected = {r["pair_id"]: r for r in template_rows}
    sources = {p["pair_id"]: {s["path"]: s for s in p["sources"]} for p in packets}
    if len(expected) != len(template_rows) or not set(expected) <= set(sources):
        raise ValueError("Invalid trusted template/source correspondence")
    ids = [r.get("pair_id") for r in rows]
    if len(rows) != len(template_rows):
        issue(None, None, "pair_id", f"Expected {len(template_rows)} records, received {len(rows)}")
    for pid in sorted(set(expected) - set(ids)):
        issue(None, pid, "pair_id", "Missing expected pair")
    counts = Counter(ids)
    rationale_field = "adjudication_rationale" if task_filename == "disagreement_cases.csv" else "review_rationale"
    for number, row in enumerate(rows, 1):
        pid = row.get("pair_id")
        start = len(findings)
        if counts[pid] != 1:
            issue(number, pid, "pair_id", "Duplicate pair ID")
        if pid not in expected:
            issue(number, pid, "pair_id", "Unexpected pair ID")
            continue
        if set(row) != set(fields) or any(not isinstance(row.get(f), str) for f in fields):
            issue(number, pid, "row", "Missing/extra columns or non-string cells")
            continue
        for field in fields:
            if field not in editable and row[field] != expected[pid][field]:
                issue(number, pid, field, "Immutable original context/reviewer field altered")
        if row["adjudicator_id"] != "ADJ01":
            issue(number, pid, "adjudicator_id", "Must exactly match disclosed ADJ01")
        if row["confidence"] not in {"low", "medium", "high"}:
            issue(number, pid, "confidence", "Expected low, medium or high")
        if row["unresolved"] not in {"true", "false"}:
            issue(number, pid, "unresolved", "Expected true or false")
        unresolved = row["unresolved"] == "true"
        if unresolved and not row["unresolved_reason"].strip():
            issue(number, pid, "unresolved_reason", "Unresolved adjudication requires a reason")
        if not unresolved and row["unresolved_reason"] != "":
            issue(number, pid, "unresolved_reason", "Resolved adjudication must leave unresolved_reason blank")
        if not row[rationale_field].strip():
            issue(number, pid, rationale_field, "Human rationale required")
        category = row["final_evidence_category"]
        if category not in CATEGORIES and not (unresolved and category == ""):
            issue(number, pid, "final_evidence_category", "Invalid or missing final category")
        if "final_claim_status" in row:
            if row["final_claim_status"] not in CLAIM_STATUSES and not (unresolved and row["final_claim_status"] == ""):
                issue(number, pid, "final_claim_status", "Invalid or missing final claim status")
        else:
            decision = row["evidence_quality_decision"]
            if decision not in {"upheld", "revised", "unresolved"}:
                issue(number, pid, "evidence_quality_decision", "Expected upheld, revised or unresolved")
            if (decision == "unresolved") != unresolved:
                issue(number, pid, "evidence_quality_decision", "Decision and unresolved flag disagree")
            if decision == "upheld" and category != row["original_agreed_category"]:
                issue(number, pid, "final_evidence_category", "Upheld must retain original agreed category")
            if decision == "revised" and category == row["original_agreed_category"]:
                issue(number, pid, "final_evidence_category", "Revised requires a changed category under this task's vocabulary")
        if category == "abstain_insufficient_evidence" and not any(
                re.search(r"\b" + re.escape(reason) + r"\b", row[rationale_field]) for reason in ABSTENTION_REASONS):
            issue(number, pid, rationale_field, "Completed abstention must state a canonical abstention reason")
        if not unresolved and category in CATEGORIES - {"abstain_insufficient_evidence"} and not row["final_primary_quote"].strip():
            issue(number, pid, "final_primary_quote", "Non-abstained decision requires a primary citation")
        for slot in ("primary", "secondary", "counterevidence"):
            qfield, pfield = f"final_{slot}_quote", f"final_{slot}_source_path"
            quote, source_path = row[qfield], row[pfield]
            if not quote and not source_path:
                continue
            source = sources[pid].get(source_path)
            path_valid = source is not None
            exact = bool(quote.strip()) and path_valid and quote in source["text"]
            citations.append({"record": number, "pair_id": pid, "slot": slot, "source_path": source_path,
                              "path_valid": path_valid, "exact_substring": exact})
            if not quote.strip():
                issue(number, pid, qfield, "Citation path has no nonblank quote")
            if not path_valid:
                issue(number, pid, pfield, "Source path does not exist in this pair's authoritative JSONL packet")
            if quote.strip() and path_valid and not exact:
                issue(number, pid, qfield, "Quote is not an exact substring of the stated source")
            if slot == "primary" and category in {"supported", "strongly_demonstrated"} and path_valid and source["role"] != "narrative":
                issue(number, pid, pfield, "Positive category requires narrative primary evidence")
        cases.append({"record": number, "pair_id": pid, "submitted_category": category,
                      "mechanically_valid": len(findings) == start,
                      "completed_abstention": not unresolved and category == "abstain_insufficient_evidence",
                      "unresolved": unresolved})
    return {"valid": not findings, "records": len(rows), "expected_records": len(template_rows),
            "unique_ids": len(set(ids)), "same_order_as_task": ids == list(expected),
            "findings": findings, "citations": citations, "cases": cases}
