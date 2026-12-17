"""Read-only human preflight, nominal agreement and reference-relative AI metrics.

Neither human is ground truth. No semantic adjudication or model call is made.
"""

from collections import Counter
import csv
from pathlib import Path

from skillproof.data.human_package import verified_sources, read_json, BASELINE_RUNS
from skillproof.schemas.annotation import CSV_FIELDS, CATEGORIES, CLAIM_STATUSES, csv_safe, validate_review
from skillproof.schemas.agent_annotation import MODEL_FIELDS, validate_agent_response
from .agreement import agreement


LABELS = sorted(CATEGORIES)
UNAVAILABLE = "unavailable_invalid_or_missing"
POSITIVE = {"supported", "strongly_demonstrated"}
ADJUDICATION_FIELDS = ("adjudication_decision", "adjudicator_rationale", "final_evidence_quotation",
                       "final_source_path", "adjudicator_id", "adjudicator_confidence")
COPIED_FIELDS = ("claim_status", "evidence_category", "evidence_quotation", "source_path",
                 "evidence_quotation_2", "source_path_2", "counterevidence_quotation", "counterevidence_path",
                 "reviewer_rationale")
WORKSHEET_FIELDS = ("pair_id", "candidate_pseudonym", "claimed_skill", *(
    reviewer + "_" + field for reviewer in ("reviewer_a", "reviewer_b") for field in COPIED_FIELDS), *ADJUDICATION_FIELDS)


def preflight(root):
    root = Path(root)
    selection, packets, raw, dataset_identity = verified_sources(root)
    directory = root / "data/annotation/phase3c"
    if (directory / "source_packets.jsonl").read_bytes() != raw:
        raise ValueError("STOP: Phase III-C source packets differ from frozen Phase II records")
    reviews = {}
    csv.field_size_limit(10_000_000)
    for name in ("reviewer_a", "reviewer_b"):
        with (directory / name / "human_review.csv").open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
            if reader.fieldnames != list(CSV_FIELDS):
                raise ValueError("STOP: malformed CSV columns for " + name)
        validate_submission(rows, packets, name)
        reviews[name] = rows
    return selection, packets, reviews, dataset_identity


def validate_submission(rows, packets, reviewer):
    ids = [r.get("pair_id") for r in rows]
    if len(rows) != 20 or len(set(ids)) != 20 or ids != [p["pair_id"] for p in packets]:
        raise ValueError("STOP: exactly the frozen 20 unique IDs in identical order required for " + reviewer)
    for index, (row, packet) in enumerate(zip(rows, packets), 1):
        if set(row) != set(CSV_FIELDS) or any(not isinstance(row[f], str) for f in CSV_FIELDS):
            raise ValueError(f"STOP: malformed {reviewer} record {index}")
        errors = validate_review(row, packet)
        if row["reviewer_id"] != reviewer:
            errors.append("Incorrect reviewer_id")
        if errors:
            raise ValueError(f"STOP: {reviewer} record {index}: " + "; ".join(errors))


def human_agreement(left, right, field, labels):
    if [r["pair_id"] for r in left] != [r["pair_id"] for r in right]:
        raise ValueError("Reviewer IDs/order differ")
    result = agreement([(a[field], b[field]) for a, b in zip(left, right)], labels=labels)
    for old, new in (("agent_a_category_counts", "reviewer_a_counts"), ("agent_b_category_counts", "reviewer_b_counts")):
        result[new] = result.pop(old)
    n = result["pairs"]
    result["disagreements"] = sum(a[field] != b[field] for a, b in zip(left, right))
    result["disagreement_fraction"] = result["disagreements"] / n if n else None
    result["prevalence"] = {reviewer: {c: count / n if n else None for c, count in result[reviewer + "_counts"].items()}
                            for reviewer in ("reviewer_a", "reviewer_b")}
    result["row_proportions"] = {a: {b: v / sum(row.values()) if sum(row.values()) else None for b, v in row.items()}
                                 for a, row in result["confusion_matrix_rows_a_columns_b"].items()}
    return result


def citations(row, packet):
    sources = {s["path"]: s["text"] for s in packet["sources"]}
    results = []
    for kind, quote, path in (("primary", "evidence_quotation", "source_path"),
                              ("secondary", "evidence_quotation_2", "source_path_2"),
                              ("counterevidence", "counterevidence_quotation", "counterevidence_path")):
        if row[quote] or row[path]:
            exists = row[path] in sources
            results.append({"kind": kind, "path_valid": exists,
                            "quote_valid": bool(row[quote].strip()) and exists and row[quote] in sources[row[path]]})
    return results


def reviewer_report(reviews, packets):
    a, b = reviews["reviewer_a"], reviews["reviewer_b"]
    result = {"claim_status": human_agreement(a, b, "claim_status", sorted(CLAIM_STATUSES)),
              "evidence_category": human_agreement(a, b, "evidence_category", LABELS), "reviewers": {},
              "disagreement_pair_ids": [], "abstention_vs_substantive": [], "boundary_counts": {}}
    for name, rows in reviews.items():
        counts = {kind: {"submitted": 0, "valid_quotes": 0, "valid_paths": 0} for kind in ("primary", "secondary", "counterevidence")}
        for row, packet in zip(rows, packets):
            for c in citations(row, packet):
                counts[c["kind"]]["submitted"] += 1
                counts[c["kind"]]["valid_quotes"] += c["quote_valid"]
                counts[c["kind"]]["valid_paths"] += c["path_valid"]
        result["reviewers"][name] = {"confidence": dict(Counter(r["reviewer_confidence"] for r in rows)),
                                    "citations": counts, "abstention_reasons": dict(Counter(
                                        r["abstention_reason"] for r in rows if r["evidence_category"] == "abstain_insufficient_evidence"))}
    for x, y in zip(a, b):
        cx, cy = x["evidence_category"], y["evidence_category"]
        if cx != cy or x["claim_status"] != y["claim_status"]:
            result["disagreement_pair_ids"].append(x["pair_id"])
        if cx != cy:
            boundary = " versus ".join(sorted((cx, cy)))
            result["boundary_counts"][boundary] = result["boundary_counts"].get(boundary, 0) + 1
            if "abstain_insufficient_evidence" in (cx, cy):
                result["abstention_vs_substantive"].append({"pair_id": x["pair_id"], "reviewer_a": cx, "reviewer_b": cy,
                                                          "positive_other": cx in POSITIVE or cy in POSITIVE})
    result["mechanical_correctness_agreement"] = {}
    for key in ("quote_valid", "path_valid"):
        pairs = [(str(all(c[key] for c in citations(x, packet))), str(all(c[key] for c in citations(y, packet))))
                 for x, y, packet in zip(a, b, packets)]
        result["mechanical_correctness_agreement"][key] = agreement(pairs, labels=["False", "True"])
    result["exact_primary_quote_and_path_equal"] = sum((x["evidence_quotation"], x["source_path"]) ==
                                                       (y["evidence_quotation"], y["source_path"]) for x, y in zip(a, b))
    result["warning"] = "Twenty development pairs; human submissions are unadjudicated judgments, not infallible ground truth."
    return result


def prediction_metrics(reference, predictions):
    """Four reference classes and a separately visible unavailable prediction column."""
    if len(reference) != len(predictions) or not reference:
        raise ValueError("Nonempty aligned reference/prediction lists required")
    if any(r not in CATEGORIES for r in reference) or any(p not in CATEGORIES | {UNAVAILABLE} for p in predictions):
        raise ValueError("Unknown classification value")
    matrix = {r: {p: 0 for p in LABELS + [UNAVAILABLE]} for r in LABELS}
    for r, p in zip(reference, predictions):
        matrix[r][p] += 1
    per_class = {}
    for c in LABELS:
        tp = matrix[c][c]; support = sum(matrix[c].values()); predicted = sum(row[c] for row in matrix.values())
        fp, fn = predicted - tp, support - tp
        negatives = len(reference) - support
        per_class[c] = {"support": support, "predicted": predicted, "tp": tp, "fp": fp, "fn": fn,
                        "precision": tp / predicted if predicted else None, "recall": tp / support if support else None,
                        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
                        "reference_negatives": negatives, "false_positive_rate": fp / negatives if negatives else None}
    active = [v for v in per_class.values() if v["support"] or v["predicted"]]
    available = sum(p != UNAVAILABLE for p in predictions)
    substantive = sum(p in CATEGORIES - {"abstain_insufficient_evidence"} for p in predictions)
    return {"denominator": len(reference), "matches": sum(a == b for a, b in zip(reference, predictions)),
            "accuracy": sum(a == b for a, b in zip(reference, predictions)) / len(reference),
            "macro_f1_four_classes": sum(v["f1"] for v in per_class.values()) / 4,
            "macro_f1_active_classes": sum(v["f1"] for v in active) / len(active),
            "per_class": per_class, "confusion_rows_human_columns_ai": matrix,
            "available": available, "unavailable": len(reference) - available,
            "non_abstained_judgments": substantive, "non_abstained_coverage": substantive / len(reference),
            "abstentions": predictions.count("abstain_insufficient_evidence"),
            "human_abstention_ai_predictions": dict(Counter(p for r, p in zip(reference, predictions)
                                                           if r == "abstain_insufficient_evidence"))}


def ai_comparison(results, human_rows):
    indexed = {r["pair_id"]: r for r in results}
    ids = [r["pair_id"] for r in human_rows]
    if len(indexed) != len(results) or set(indexed) != set(ids):
        raise ValueError("AI results must uniquely cover the same human pair IDs")
    rows = [indexed[pid] for pid in ids]
    reference = [r["evidence_category"] for r in human_rows]
    def emitted(row):
        category = (row.get("annotation") or {}).get("evidence_category")
        return category if category in CATEGORIES else UNAVAILABLE
    usable = [emitted(r) if r["status"] == "valid" else UNAVAILABLE for r in rows]
    valid_indices = [i for i, r in enumerate(rows) if r["status"] == "valid"]
    return {"statuses": dict(Counter(r["status"] for r in rows)),
            "all_20_usable_predictions": prediction_metrics(reference, usable),
            "all_20_emitted_categories_including_invalid": prediction_metrics(reference, [emitted(r) for r in rows]),
            "valid_only": prediction_metrics([reference[i] for i in valid_indices], [usable[i] for i in valid_indices]) if valid_indices else None,
            "excluded_from_valid_only": [{"pair_id": r["pair_id"], "status": r["status"]} for r in rows if r["status"] != "valid"]}


def load_ai(root, packets):
    result = {}
    ids = {p["pair_id"] for p in packets}
    for phase, run_id in BASELINE_RUNS.items():
        run = Path(root) / "data/annotation" / phase / "runs" / run_id
        if read_json(run / "run.json")["run_id"] != run_id:
            raise ValueError("AI run ID mismatch")
        result[phase] = {}
        for name in ("agent_a", "agent_b"):
            if {p.name for p in (run / name).iterdir() if p.is_dir()} - ids:
                raise ValueError("Unexpected AI pair directory")
            rows = []
            for packet in packets:
                file = run / name / packet["pair_id"] / "result.json"
                if not file.exists():
                    rows.append({"pair_id": packet["pair_id"], "status": "missing_file", "annotation": None})
                    continue
                row = read_json(file)
                if row["pair_id"] != packet["pair_id"] or row["reviewer_id"] != name:
                    raise ValueError("AI result identity mismatch")
                a = row.get("annotation")
                if a:
                    if a.get("candidate_id") != packet["candidate_pseudonym"] or a.get("target_skill") != packet["claimed_skill"]:
                        raise ValueError("AI candidate/skill mismatch")
                    validation = validate_agent_response({k: a[k] for k in MODEL_FIELDS if k in a}, packet)
                    if (row["status"] == "valid") != validation["valid"]:
                        raise ValueError("AI mechanical status differs on revalidation")
                elif row["status"] == "valid":
                    raise ValueError("Valid AI result has no annotation")
                rows.append(row)
            result[phase][name] = rows
    return result


def write_adjudication(path, left, right):
    if [r["pair_id"] for r in left] != [r["pair_id"] for r in right]:
        raise ValueError("Worksheet inputs are not aligned")
    paired = list(zip(left, right))
    disagrees = lambda pair: any(pair[0][f] != pair[1][f] for f in ("claim_status", "evidence_category"))
    # No extra decision/status field is added: disagreements come first, described
    # explicitly in the adjacent README; all adjudicator fields remain blank.
    paired.sort(key=lambda pair: not disagrees(pair))
    with Path(path).open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=WORKSHEET_FIELDS)
        writer.writeheader()
        for a, b in paired:
            row = {key: a[key] for key in ("pair_id", "candidate_pseudonym", "claimed_skill")}
            for name, review in (("reviewer_a", a), ("reviewer_b", b)):
                row.update({name + "_" + field: review[field] for field in COPIED_FIELDS})
            row.update(dict.fromkeys(ADJUDICATION_FIELDS, ""))
            writer.writerow({key: csv_safe(value) for key, value in row.items()})
    return [a["pair_id"] for a, b in paired if disagrees((a, b))]
