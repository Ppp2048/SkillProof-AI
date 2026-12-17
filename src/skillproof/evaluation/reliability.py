"""Aggregate local saved attempts without exporting candidate-level text."""

from collections import Counter
import json
from pathlib import Path
from statistics import median


def reliability_metrics(run_directory):
    root = Path(run_directory)
    statuses, errors, reasons, attempt_errors, finish_reasons = (Counter() for _ in range(5))
    output_tokens, prompt_tokens, elapsed = [], [], 0.0
    citations = {}
    raw_archives = 0
    for file in root.glob("agent_*/*/result.json"):
        result = json.loads(file.read_text(encoding="utf-8"))
        statuses[result["status"]] += 1
        validation = result.get("validation") or {}
        errors.update(validation.get("errors", []))
        annotation = result.get("annotation") or {}
        if annotation.get("evidence_category") == "abstain_insufficient_evidence":
            reasons[annotation.get("abstention_reason", "")] += 1
        for citation in validation.get("citations", []):
            counts = citations.setdefault(citation["kind"], {"submitted": 0, "invalid_quotes": 0, "invalid_paths": 0})
            counts["submitted"] += 1
            counts["invalid_quotes"] += not citation["quote_valid"]
            counts["invalid_paths"] += not citation["path_valid"]
    attempts = list(root.glob("agent_*/*/attempt_*.json"))
    for file in attempts:
        capture = json.loads(file.read_text(encoding="utf-8"))
        envelope = capture.get("envelope") or {}
        if capture.get("error"):
            attempt_errors[capture["error"]] += 1
        finish_reasons[envelope.get("done_reason", "unavailable")] += 1
        if "eval_count" in envelope:
            output_tokens.append(envelope["eval_count"])
        if "prompt_eval_count" in envelope:
            prompt_tokens.append(envelope["prompt_eval_count"])
        elapsed += capture.get("elapsed_seconds", 0)
        raw_archives += file.with_suffix(".response.bin").exists()

    def distribution(values):
        return {"n": len(values), "min": min(values), "median": median(values), "max": max(values)} if values else {"n": 0}

    return {"assessment_statuses": dict(statuses), "validation_error_counts_overlapping": dict(errors),
            "conditional_field_violations": sum(n for e, n in errors.items() if "Abstention" in e),
            "abstention_reason_counts": dict(reasons), "citations_by_kind": citations,
            "attempts": len(attempts), "attempt_errors": dict(attempt_errors),
            "truncated_attempts": finish_reasons["length"], "finish_reasons": dict(finish_reasons),
            "output_token_counts": distribution(output_tokens), "prompt_token_counts": distribution(prompt_tokens),
            "request_seconds_sum": round(elapsed, 3), "preparse_response_archives": raw_archives,
            "semantic_correctness": "not_established_no_independent_human_reference"}
