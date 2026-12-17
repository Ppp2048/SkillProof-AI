"""Nominal agreement between two AI reviewers, never correctness or human reliability."""

from collections import Counter
from skillproof.schemas.annotation import CATEGORIES


LABELS = sorted(CATEGORIES)
WARNING = ("AI persona agreement is not correctness, independent human ground truth or statistical independence. "
           "Kappa is sensitive to prevalence and reviewer marginals; this 20-pair development set is small and templated.")


def agreement(pairs, *, labels=None):
    labels = list(LABELS if labels is None else labels)
    if not labels or len(set(labels)) != len(labels):
        raise ValueError("Agreement labels must be nonempty and unique")
    matrix = {a: {b: 0 for b in labels} for a in labels}
    for a, b in pairs:
        if a not in matrix or b not in matrix:
            raise ValueError("Unknown category in agreement input")
        matrix[a][b] += 1
    n = len(pairs)
    a_counts = {label: sum(matrix[label].values()) for label in labels}
    b_counts = {label: sum(row[label] for row in matrix.values()) for label in labels}
    observed = sum(matrix[c][c] for c in labels) / n if n else None
    expected = sum(a_counts[c] * b_counts[c] for c in labels) / (n * n) if n else None
    kappa = (observed - expected) / (1 - expected) if n and expected < 1 else None
    return {"pairs": n, "overall_agreement": observed, "cohens_kappa": kappa,
            "kappa_undefined_reason": "no paired observations" if not n else "expected agreement equals one" if expected == 1 else None,
            "confusion_matrix_rows_a_columns_b": matrix, "agent_a_category_counts": a_counts,
            "agent_b_category_counts": b_counts,
            "per_category_positive_agreement": {c: 2 * matrix[c][c] / (a_counts[c] + b_counts[c])
                                                 if a_counts[c] + b_counts[c] else None for c in labels}}


def compare_results(agent_a, agent_b, pair_ids):
    def index(rows):
        result = {r["pair_id"]: r for r in rows}
        if len(result) != len(rows) or set(result) != set(pair_ids):
            raise ValueError("Reviewer results must uniquely cover the designated IDs")
        return result

    if len(set(pair_ids)) != len(pair_ids):
        raise ValueError("Duplicate designated pair IDs")
    a, b = index(agent_a), index(agent_b)
    valid_pairs, emitted_pairs, cases = [], [], []
    for pair_id in pair_ids:
        left, right = a[pair_id], b[pair_id]
        x, y = left.get("annotation") or {}, right.get("annotation") or {}
        flags = []
        cx, cy = x.get("evidence_category"), y.get("evidence_category")
        if isinstance(cx, str) and isinstance(cy, str) and cx in CATEGORIES and cy in CATEGORIES:
            emitted_pairs.append((cx, cy))
            if left["status"] == right["status"] == "valid":
                valid_pairs.append((cx, cy))
            if cx != cy:
                flags.extend(["category_disagreement", "potential_rubric_boundary_ambiguity"])
            elif left["status"] != "valid" or right["status"] != "valid":
                flags.append("agreement_with_invalid_assessment")
            if "abstain_insufficient_evidence" in (cx, cy) and any(c in {"supported", "strongly_demonstrated"} for c in (cx, cy)):
                flags.append("abstention_versus_positive")
            if cx == cy and cx in {"supported", "strongly_demonstrated"}:
                flags.append("agreed_positive_semantics_unverified")
        if x.get("exact_evidence_quote") != y.get("exact_evidence_quote") or x.get("source_path") != y.get("source_path"):
            flags.append("different_primary_evidence")
        for field in ("rationale", "caveats", "counterevidence", "claim_status"):
            if x.get(field) != y.get(field):
                flags.append("different_" + field)
        for result in (left, right):
            if result["status"] != "valid":
                flags.append(result["reviewer_id"] + ":" + result["status"])
            flags.extend((result.get("validation") or {}).get("flags", []))
        cases.append({"pair_id": pair_id, "flags": sorted(set(flags)), "agent_a": left, "agent_b": right,
                      "semantic_entailment": "unreviewed", "ground_truth": False})
    statistics = {}
    for name, rows in (("agent_a", agent_a), ("agent_b", agent_b)):
        structurally_readable = [r["annotation"] for r in rows if isinstance(r.get("annotation"), dict)
                                 and isinstance(r["annotation"].get("confidence"), str)
                                 and isinstance(r["annotation"].get("evidence_category"), str)]
        citations = [c for r in rows for c in (r.get("validation") or {}).get("citations", [])]
        abstentions = sum(r.get("evidence_category") == "abstain_insufficient_evidence" for r in structurally_readable)
        statistics[name] = {"assigned": len(rows), "statuses": dict(Counter(r["status"] for r in rows)),
                            "readable_annotations": len(structurally_readable),
                            "confidence_counts": dict(Counter(r.get("confidence") for r in structurally_readable)),
                            "abstentions": abstentions,
                            "abstention_fraction_readable": abstentions / len(structurally_readable) if structurally_readable else None,
                            "submitted_citations": len(citations),
                            "valid_quotes": sum(c["quote_valid"] for c in citations),
                            "valid_paths": sum(c["path_valid"] for c in citations),
                            "quote_validity": sum(c["quote_valid"] for c in citations) / len(citations) if citations else None,
                            "path_validity": sum(c["path_valid"] for c in citations) / len(citations) if citations else None}
    return {"warning": WARNING, "assigned_pairs": len(pair_ids),
            "valid_paired_agreement": agreement(valid_pairs),
            "emitted_category_agreement_including_invalid": agreement(emitted_pairs),
            "reviewers": statistics, "flag_counts": dict(Counter(flag for case in cases for flag in case["flags"])),
            "cases": cases}
