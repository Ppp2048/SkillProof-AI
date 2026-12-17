"""Compare saved Phase III-A/B development runs; no inference or candidate export."""

import argparse
from collections import Counter
import html
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.evaluation.agreement import agreement
from skillproof.evaluation.reliability import reliability_metrics
from skillproof.labeling.dual_review import save_json


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def self_check_flags(result):
    """Surface explicit inconsistencies, not an automated semantic truth judgment."""
    generated = result.get("generated_response") or {}
    flags = []
    if generated.get("evidence_category") == "mention_only" and generated.get("skill_relevance") == "target_application":
        flags.append("mention_only_with_self_reported_target_application")
    if generated.get("target_action") in {"mention_only", "supported", "strongly_demonstrated", "select", "mention", "describe"}:
        flags.append("action_field_contains_category_or_selection_placeholder")
    if generated.get("evidence_category") in {"supported", "strongly_demonstrated"} and generated.get("target_action", "").strip().casefold() in {
        "", "none", "select", "mention", "describe", "mention_only", "supported", "strongly_demonstrated"
    }:
        flags.append("positive_category_with_absent_or_placeholder_action")
    if generated.get("target_skill_meaning") == "identify what the target skill actually means":
        flags.append("skill_meaning_repeats_instruction")
    if generated.get("target_skill_meaning") in {"skill definition", "candidate skill definition", "The skill being assessed"}:
        flags.append("skill_meaning_is_generic_placeholder")
    return flags


def compare_saved_runs(baseline, new):
    baseline, new = Path(baseline), Path(new)
    if read(baseline / "selection.json") != read(new / "selection.json"):
        raise ValueError("Run selections differ")
    if read(baseline / "packets.json") != read(new / "packets.json"):
        raise ValueError("Run source packets differ")
    comparisons = [read(p / "comparisons/comparison.json") for p in (baseline, new)]
    case_maps = [{case["pair_id"]: case for case in comparison["cases"]} for comparison in comparisons]
    ids = read(baseline / "selection.json")["pair_ids"]
    if len(ids) != 20 or any(set(mapping) != set(ids) for mapping in case_maps):
        raise ValueError("Comparisons must contain the same 20 pair IDs")
    common = [pid for pid in ids if all(mapping[pid][reviewer]["status"] == "valid"
              for mapping in case_maps for reviewer in ("agent_a", "agent_b"))]
    results = {}
    for name, directory, comparison, cases in zip(("phase3a", "phase3b"), (baseline, new), comparisons, case_maps):
        results[name] = {"run_id": directory.name,
                         "agreement": {key: value for key, value in comparison.items() if key != "cases"},
                         "reliability": reliability_metrics(directory),
                         "self_check_screen_counts_not_error_rates": dict(Counter(
                             flag for case in cases.values() for reviewer in ("agent_a", "agent_b")
                             for flag in self_check_flags(case[reviewer]))),
                         "common_jointly_valid_pair_agreement": agreement([
                             (cases[pid]["agent_a"]["annotation"]["evidence_category"],
                              cases[pid]["agent_b"]["annotation"]["evidence_category"]) for pid in common])}
    results["warning"] = comparisons[1]["warning"]
    results["exact_same_20_ids_and_packets"] = True
    results["new_run_protected_files_unchanged"] = read(new / "run.json")["protected_files_unchanged"]
    request_checks = []
    for pair_id in ids:
        requests = [read(new / reviewer / pair_id / "request.json") for reviewer in ("agent_a", "agent_b")]
        request_checks.append(all(len(request["messages"]) == 2 for request in requests)
                              and requests[0]["messages"][1] == requests[1]["messages"][1]
                              and requests[0]["response_schema"] == requests[1]["response_schema"])
    results["new_run_identical_two_message_inputs_and_schemas"] = {"passed": sum(request_checks), "pairs": len(ids)}
    return results


def write_private_checks(new):
    """Supplement the existing side-by-side report with the original V2 self-checks."""
    comparison = read(new / "comparisons/comparison.json")
    sections = ["<!doctype html><meta charset='utf-8'><title>Private V2 self-check inspection</title>",
                "<style>body{font:16px system-ui;margin:2rem}table{width:100%;table-layout:fixed}td{vertical-align:top;border:1px solid #aaa;padding:1rem}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>",
                "<h1>V2 self-check inspection</h1><p>Private candidate material. Automated flags are inspection cues, not human correctness labels. Preserve corrections separately.</p>"]
    for case in comparison["cases"]:
        sections.append("<h2>" + html.escape(case["pair_id"]) + "</h2><table><tr><th>Agent A</th><th>Agent B</th></tr><tr>")
        for reviewer in ("agent_a", "agent_b"):
            result = case[reviewer]
            sections.append("<td><p>" + html.escape(", ".join(self_check_flags(result)) or "No self-check screen flag; correctness unverified")
                            + "</p><pre>" + html.escape(json.dumps(result, ensure_ascii=False, indent=2)) + "</pre></td>")
        sections.append("</tr></table>")
    with (new / "comparisons/self_checks.html").open("x", encoding="utf-8") as handle:
        handle.write("\n".join(sections))


def render_report(results):
    a, b = results["phase3a"], results["phase3b"]
    def rate(value):
        return "undefined" if value is None else f"{value:.4f}"
    lines = ["# Phase III-B calibration comparison", "", results["warning"], "",
             f"Baseline: `{a['run_id']}`. New run: `{b['run_id']}`.", "",
             "Exact same 20 pair IDs and source packets: **True**. Protected source/Phase II/Phase III-A files unchanged: **"
             + str(results["new_run_protected_files_unchanged"]) + "**.", "",
             "Identical two-message reviewer inputs and schemas: "
             + str(results["new_run_identical_two_message_inputs_and_schemas"]) + ".", "",
             "## Mechanical completion and agreement", "",
             "| Measure | Phase III-A | Phase III-B |", "| --- | ---: | ---: |"]
    for status in ("valid", "invalid", "inference_failed", "not_run_preflight_failed"):
        values = [v["reliability"]["assessment_statuses"].get(status, 0) for v in (a, b)]
        lines.append(f"| {status} assessments / 40 | {values[0]} | {values[1]} |")
    for key in ("valid_paired_agreement", "emitted_category_agreement_including_invalid", "common_jointly_valid_pair_agreement"):
        values = [v[key] if key.startswith("common") else v["agreement"][key] for v in (a, b)]
        for measure in ("pairs", "overall_agreement", "cohens_kappa"):
            numbers = [str(v[measure]) if measure == "pairs" else rate(v[measure]) for v in values]
            lines.append(f"| {key}: {measure} | {numbers[0]} | {numbers[1]} |")
    for key in ("conditional_field_violations", "attempts", "truncated_attempts", "request_seconds_sum"):
        lines.append(f"| {key} | {a['reliability'][key]} | {b['reliability'][key]} |")
    lines.extend(["", "Agreement values are fractions. Jointly valid denominators change when mechanical validity changes.",
                  "The common-pair rows restrict both runs to exactly the pairs valid for both reviewers in both runs.",
                  "Neither population is an independent test set. Kappa on at most 20 templated development pairs is unstable;",
                  "marginal category shifts and absent classes can dominate it. Do not interpret this as accuracy or a causal effect.", ""])
    for name, experiment in (("Phase III-A", a), ("Phase III-B", b)):
        metrics = experiment["agreement"]
        labels = list(metrics["valid_paired_agreement"]["confusion_matrix_rows_a_columns_b"])
        lines += [f"## {name}: jointly valid confusion matrix", "", "Rows are Agent A; columns are Agent B.", "",
                  "| A / B | " + " | ".join(labels) + " |", "| --- | " + " | ".join("---:" for _ in labels) + " |"]
        for label, row in metrics["valid_paired_agreement"]["confusion_matrix_rows_a_columns_b"].items():
            lines.append("| " + label + " | " + " | ".join(str(row[c]) for c in labels) + " |")
        lines += ["", "| Category | Symmetric per-category agreement |", "| --- | ---: |"]
        for label, value in metrics["valid_paired_agreement"]["per_category_positive_agreement"].items():
            lines.append(f"| {label} | {rate(value)} |")
        lines += ["", "Per-category agreement is 2 × matching count / the sum of reviewer category counts; absent classes are undefined.",
                  "", "Reviewer-level completion, confidence, abstention and citation validity:", "", "```json",
                  json.dumps(metrics["reviewers"], indent=2), "```", "", "Failure reasons, citation slots and token counts:",
                  "", "```json", json.dumps(experiment["reliability"], indent=2), "```", ""]
        lines += ["Self-check screening counts (overlapping review cues, not adjudicated errors):", "", "```json",
                  json.dumps(experiment["self_check_screen_counts_not_error_rates"], indent=2), "```", ""]
    lines += ["## Interpretation and human review", "",
              "V2 selects complete existing fields by ID and resolves their text and path without editing them. Better citation",
              "validity is therefore a protocol improvement, not evidence that the model understands the skill better.",
              "Target relevance and attribution fields remain model self-reports. Unsupported reasoning can pass validation.",
              "Abstention frequency is descriptive; zero abstentions is neither a success nor an automatic failure.",
              "No quota, consensus labels, adjudicated references or human reliability estimates were created.", "",
              "See the separate case-inspection addendum below for semantic concerns and the readiness decision.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--report", type=Path, default=Path("reports/phase3b_calibration_comparison.md"))
    args = parser.parse_args()
    results = compare_saved_runs(args.baseline, args.new)
    if args.report.exists() or args.report.with_suffix(".json").exists():
        raise FileExistsError("Comparison outputs already exist")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    save_json(args.report.with_suffix(".json"), results)
    with args.report.open("x", encoding="utf-8") as handle:
        handle.write(render_report(results))
    write_private_checks(args.new)
    print("Saved aggregate comparison; candidate-level annotations remain in ignored data directories.")


if __name__ == "__main__":
    main()
