"""Phase III-D: existing human/AI submissions only; no inference or adjudication."""

from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.audit import file_identity
from skillproof.data.human_package import protected_snapshot, check_ignored, BASELINE_RUNS
from skillproof.evaluation.human_review import preflight, reviewer_report, load_ai, ai_comparison, write_adjudication
from skillproof.labeling.dual_review import save_json


def snapshot(root):
    identities = {p: identity for p, identity in protected_snapshot(root).items()
                  if not Path(p).is_relative_to(Path("data/annotation/phase3d"))
                  and not Path(p).is_relative_to(Path("reports/phase3d"))}
    identities.update({str(p.relative_to(root)): file_identity(p) for p in (root / "data/annotation/phase3c").rglob("*") if p.is_file()})
    return identities


def block(value):
    return "\n```json\n" + json.dumps(value, ensure_ascii=False, indent=2) + "\n```\n"


def percentage(value):
    return "undefined" if value is None else f"{100 * value:.2f}%"


def run(root):
    root = Path(root).resolve()
    before = snapshot(root)
    selection, packets, human, source_identity = preflight(root)
    ai = load_ai(root, packets)
    output, reports = root / "data/annotation/phase3d", root / "reports/phase3d"
    if output.exists() or reports.exists():
        raise FileExistsError("Refusing to overwrite Phase III-D artifacts")
    privacy = check_ignored(root, ["data/annotation/phase3d/adjudication/adjudication_worksheet.csv",
                                  "data/annotation/phase3d/derived/reviewer_agreement.json",
                                  "data/annotation/phase3d/derived/ai_human_comparison.json",
                                  "reports/phase3d/human_agreement_report.md"])
    (output / "adjudication").mkdir(parents=True)
    (output / "derived").mkdir()
    reports.mkdir(parents=True)
    agreement = reviewer_report(human, packets)
    comparison = {phase: {agent: {reviewer: ai_comparison(rows, refs) for reviewer, refs in human.items()}
                          for agent, rows in agents.items()} for phase, agents in ai.items()}
    save_json(output / "derived/reviewer_agreement.json", agreement)
    save_json(output / "derived/ai_human_comparison.json", {
        "reference_kind": "two separate unadjudicated human submissions; neither is ground truth",
        "baseline_runs": BASELINE_RUNS, "pair_ids": selection["pair_ids"], "comparisons": comparison,
        "metric_conventions": {
            "primary": "All 20 references; invalid/missing AI becomes unavailable, counted as an incorrect unusable prediction.",
            "sensitivity": "Emitted categories include invalid annotations; missing categories still count as unavailable in denominator 20.",
            "valid_only": "Secondary conditional metric; denominator and excluded IDs/statuses are explicit.",
            "macro_f1": "Four fixed classes; F1=0 when 2TP+FP+FN=0. Also report active-class macro F1. Precision/recall with zero denominator are null.",
            "fpr": "One-vs-rest FP / number of human references outside that class, including human abstention. Not a correctness rate for ambiguous cases.",
            "coverage": "Non-abstained category judgments / 20; missing/invalid is distinct from abstention."}})
    disagreement_ids = write_adjudication(output / "adjudication/adjudication_worksheet.csv", human["reviewer_a"], human["reviewer_b"])
    with (output / "adjudication/README.md").open("x", encoding="utf-8") as f:
        f.write("# Human adjudication handoff\n\nAll 20 pairs are included. The first " + str(len(disagreement_ids))
                + " data records are disagreements in claim status and/or evidence category; the remaining records are agreements. "
                "Within each group, frozen selection order is retained. No extra worksheet fields or suggested decisions were added.\n\n"
                + "Disagreement pair IDs:\n\n" + "\n".join("- `" + p + "`" for p in disagreement_ids)
                + "\n\nAll six adjudicator fields are blank, including decisions, rationales, final citations, identity and confidence. "
                "Only an authorized human may complete them. Retain both human submissions unchanged. "
                "Use the unchanged docs/annotation_guidelines.md and complete Phase III-C source_packets.jsonl. "
                "The worksheet carries the original primary, secondary and counterevidence citations and rationales. "
                "Use the original reviews for contribution, outcome, caveats and confidence. "
                "CSV formula escaping follows csv_safe; no source human cell was modified.\n\n"
                "Keep the file local. Freeze a separately named completed copy, retain this blank worksheet, "
                "and do not use AI comparisons to select a supposedly correct reviewer. "
                "Agreements may still need evidence review. No adjudication has been performed.\n")
    evidence = agreement["evidence_category"]; claim = agreement["claim_status"]
    kappa_text = "undefined" if evidence["cohens_kappa"] is None else f"{evidence['cohens_kappa']:.4f}"
    human_report = ("# Human agreement report\n\nBoth submissions passed the strict 20-pair preflight with zero invalid rows. "
                    "All IDs/order, reviewer IDs, source packets, schema fields and exact citations passed. "
                    "No human fields were repaired or normalized.\n\n"
                    f"Evidence category: {20-evidence['disagreements']}/20 agreement ({percentage(evidence['overall_agreement'])}), "
                    f"Cohen's kappa {kappa_text}. Disagreements: {evidence['disagreements']}/20 "
                    f"({percentage(evidence['disagreement_fraction'])}).\n\n"
                    f"Claim status: {percentage(claim['overall_agreement'])} agreement. Kappa is "
                    + ("undefined because expected agreement equals one" if claim["cohens_kappa"] is None else str(claim["cohens_kappa"]))
                    + ".\n\n## Category marginals, prevalence and confusion\n"
                    + block(evidence) + "\n## Claim status\n" + block(claim)
                    + "\n## Confidence, abstention and citation counts\n" + block(agreement["reviewers"])
                    + "\n## Disagreement boundaries\n" + block(agreement["boundary_counts"])
                    + "\nAbstention is a separate nominal status, not an ordinal proficiency level. "
                    "The pair-specific abstention-versus-substantive case and disagreement IDs are in the private derived JSON and worksheet README. "
                    "Other boundary cells with no observations are uncharacterized, not reliably resolved.\n\n"
                    "## Mechanical citation agreement\n" + block(agreement["mechanical_correctness_agreement"])
                    + f"\nPrimary quotation and source path are identical on {agreement['exact_primary_quote_and_path_equal']}/20 pairs. "
                    "Different exact quotes need not disagree in correctness. Mechanical correctness checks test text membership, "
                    "not relevance, attribution or entailment.\n\n"
                    "## Limits\n\nTwenty calibration/development pairs provide limited precision. The large mention-only "
                    "prevalence dominates raw agreement; kappa depends on these marginals. Rare categories have too few "
                    "observations for dependable per-category conclusions. No confidence interval or population accuracy "
                    "claim is made given the small, selected, templated sample. The corpus has repeated narratives; pairs "
                    "are not necessarily independent evidence units. These examples informed AI prompt development and "
                    "are not a held-out test set. Reviewers were described as independent by the user; file contents do "
                    "not independently verify blinding or prior exposure. Neither human is infallible; no consensus "
                    "ground truth has been created. Any disputed cases await human adjudication.\n")
    (reports / "human_agreement_report.md").write_text(human_report, encoding="utf-8")
    lines = ["# AI versus human review evaluation", "",
             "Each saved AI agent is compared separately with each human. No persona outputs are pooled or voted into a consensus.",
             "The original 20 IDs and source packets match both saved run selections. All readable AI annotations were mechanically revalidated; saved statuses agree.", "",
             "| Version / agent | Human | Usable correct / 20 | All-20 usable accuracy | All-20 macro-F1 (4 classes) | Valid-only accuracy (n) | Emitted-category accuracy /20 |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for phase, agents in comparison.items():
        for agent, people in agents.items():
            for reviewer, metrics in people.items():
                full=metrics["all_20_usable_predictions"]; valid=metrics["valid_only"]; emitted=metrics["all_20_emitted_categories_including_invalid"]
                valid_text = f"{percentage(valid['accuracy'])} ({valid['denominator']})" if valid else "undefined (0)"
                lines.append(f"| {phase}/{agent} | {reviewer} | {full['matches']} | {percentage(full['accuracy'])} | "
                             f"{full['macro_f1_four_classes']:.4f} | {valid_text} | {percentage(emitted['accuracy'])} |")
    lines += ["", "## Denominators and interpretation", "",
              "The primary usable-output metric keeps all 20 references: invalid or missing AI responses occupy an explicit unavailable prediction column, contributing a false negative for the human class. They are not silently discarded or counted as abstentions.",
              "The emitted-category sensitivity analysis counts parsed categories even when the annotation is invalid; it is not usable evidence quality. Missing categories remain unavailable, with denominator 20. Valid-only results are conditional on passing validation and show their smaller denominator and exclusion list in the private JSON.",
              "Macro-F1 averages all four fixed categories. Classes absent from both reference and predictions have F1=0 by convention; active-class macro-F1 is also supplied. Undefined precision/recall are null. This convention can depress macro-F1 on an otherwise accurate single-class prediction set.",
              "Per-class false-positive rate is FP/reference negatives (one versus rest). A human abstention counts as a nonmember of a positive class for this descriptive metric but is not proof the AI is wrong. Inspect the separate human-abstention behavior before interpreting those counts. Unavailable AI outputs reduce positive opportunities, so read FPR together with coverage, recall and missingness.",
              "No new inference was run. Semantic concerns are separately screened and not inferred merely from category mismatch. Neither human is an adjudicated reference; results do not validate the system, establish real skill proficiency or measure final held-out accuracy.", ""]
    for phase, agents in comparison.items():
        for agent, people in agents.items():
            for reviewer, metrics in people.items():
                lines += [f"## {phase}/{agent} versus {reviewer}", "", "Saved status counts: " + json.dumps(metrics["statuses"]),
                          "", "All-20 usable predictions: precision, recall, F1, FPR, coverage and confusion (rows human; columns AI).", block(metrics["all_20_usable_predictions"]),
                          "All-20 emitted-category sensitivity including invalid responses:", block(metrics["all_20_emitted_categories_including_invalid"])]
    lines += ["## Evidence integrity", "", "Citation validity and semantic inspection findings are reported in evidence_quality_report.md and private evidence_quality.json. Exact quotations can still be irrelevant. No semantic-error rate is claimed without human adjudication."]
    (reports / "ai_vs_human_evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    after = snapshot(root)
    if before != after:
        raise RuntimeError("Protected submissions or prior artifacts changed")
    save_json(output / "derived/integrity.json", {"protected_before": before, "protected_after": after,
              "protected_files_unchanged": True, "source_identity": source_identity, "privacy": privacy,
              "human_sha256": {name: file_identity(root / "data/annotation/phase3c" / name / "human_review.csv")["sha256"] for name in human}})
    print(json.dumps({"preflight": "passed", "category_agreement": evidence["overall_agreement"],
                      "kappa": evidence["cohens_kappa"], "disagreements": evidence["disagreements"],
                      "protected_files": len(before), "unchanged": before == after}))


if __name__ == "__main__":
    run(Path(__file__).resolve().parents[1])
