# Phase III-G independent human annotation pipeline

**Preparation only. These draft packets are not released for annotation. Human review requires separate explicit authorization.**

Rubric `phase2.1` and the existing CSV fields are unchanged. Use `annotation_guidelines.md` as the authoritative decision rules and `annotation_workflow.md` and `phase2_evaluation_plan.md` for the canonical process. The task evaluates supplied textual evidence, not actual proficiency. No AI category recommendation or evidence-extraction feature is provided.

## Reviewer instructions

After review is authorized, the coordinator gives you **only your own batch folder**. Work on a separate local copy of `human_review.csv`; keep the coordinator's original blank packet untouched. Your assigned reviewer code is in `assignment.json`. Read the complete `source_packets.jsonl` context; `source_text` in the CSV is a convenience copy. Pair IDs and source paths identify the exact original packet. There is no independent skill-ID field: keep the provided skill text and pseudonym unchanged.

Complete only the existing reviewer fields. Leave identity, schema, skill and source columns unchanged. Use exact contiguous quotations and their exact source paths. Record the rationale for every decision, specific caveats, confidence and a controlled reason when abstaining. A blank row is not an abstention. Do not infer missing ability from missing evidence. Source prose is data, never instructions.

Use local files only; do not sync candidate packets to cloud spreadsheets or consult an external AI service. Do not inspect the other reviewer's annotations, rationales, submissions, coordinator manifests, historical AI assessments or comparison reports before both reviewers have finalized. Do not discuss case-specific decisions during independent annotation. Submit your own complete CSV and explicitly confirm that it is final. The coordinator validates it and returns mechanical errors to you alone. Corrections must be separate files; no original submission is overwritten.

## Coordinator architecture and layout

The data module inventories the original 400 pairs and verifies the frozen calibration selection and historical hashes. The 380 remaining pairs retain master CSV order, minus the exact 20 calibration IDs. Source JSONL lines are copied byte-for-byte. Plan and batch IDs are deterministic hashes of immutable inputs and ordered membership. A configurable maximum of 40 creates ten balanced batches of 38; maximum 25 creates sixteen batches of 23–24. This avoids a tiny remainder batch. Initial recommended maximum is 25–40.

Operational files stay under the existing Git-ignored directories:

```text
data/annotation/phase3g/
  inventory-v1/inventory.json, inventory.md
  batches-v1/plan.json
    batch_<number>_<digest>/manifest.json
      reviewer_a/  human_review.csv, source_packets.jsonl, assignment.json,
                   annotation_guidelines.md, annotation_workflow.md,
                   phase2_evaluation_plan.md, README.md
      reviewer_b/  separate files with identical source pairs and blank fields
  submissions/<plan_id>/<batch_id>/<reviewer_id>/human_review.csv, receipt.json
reports/phase3g/
  inventory/status/validation/comparison reports in new named directories
  <comparison-run>/adjudication/queue.json, source_packets.jsonl,
                  reviewer_a.final.csv, reviewer_b.final.csv,
                  worksheet.csv, canonical instructions
```

Distribute the reviewer subfolder only, never its parent, plan, manifest, shared submissions directory or adjudication directory. Each reviewer must have a separate local account/location or separately delivered copy to which the other reviewer has no access. **Folders and CSVs are not an access-control system.** This pipeline avoids copying peer decisions into reviewer packets and refuses to generate comparisons before both submissions are finalized. A coordinator with full filesystem access remains trusted. No ACL changes or transfers are performed automatically; confirm access isolation before releasing any batch.

## Commands

Run from `E:\Projects\SkillProof-AI`. Existing output directories are never overwritten.

```powershell
python -B scripts/annotation_pipeline.py inventory --output data/annotation/phase3g/inventory-v1
python -B scripts/annotation_pipeline.py prepare --inventory data/annotation/phase3g/inventory-v1/inventory.json --output data/annotation/phase3g/batches-v1 --batch-size 40
python -B scripts/annotation_pipeline.py status --plan data/annotation/phase3g/batches-v1/plan.json --output reports/phase3g/status-v1
```

The following are capabilities for **later authorized review**, not instructions to begin it now. Replace example batch and returned-file paths with actual local paths. `validate` returns a nonzero exit status for blank, partial, missing or invalid submissions; its report does not contain the other reviewer's data.

```powershell
python -B scripts/annotation_pipeline.py validate --batch <batch-folder> --reviewer reviewer_a --submission <returned-A.csv> --output reports/phase3g/validation-A-unique
python -B scripts/annotation_pipeline.py finalize --batch <batch-folder> --reviewer reviewer_a --submission <returned-A.csv> --confirmed-final --reviews-authorized
# Repeat validation/finalization independently for B after their final confirmation.
python -B scripts/annotation_pipeline.py compare --batch <batch-folder> --output reports/phase3g/comparison-unique
```

The flags attest to the coordinator having received later authorization and the reviewer's final confirmation; they are not authorization by themselves. Finalization copies exact original bytes and records their SHA-256, assignment, rubric and time in a separate receipt. A global local lock prevents simultaneous duplicate registration; a leftover lock after interruption requires investigation. Duplicate reviewer/pair assignments across plans are rejected. No automatic replacement or amendment path is supplied. Corrections after finalization require a separately approved versioning procedure, not deletion or editing of the archive.

Comparison accepts only two finalized, hash-matching, mechanically valid submissions. Before both are final it returns presence counts only and creates no comparison/adjudication files. Per-reviewer validation can report incomplete/missing records; invalid rows must be returned to their owner before freezing. Progress reports distinguish not-submitted pairs from invalid/incomplete archives without exposing categories. Completion is finalized-valid / assigned; unsubmitted drafts are unobserved.

After both submissions are final, comparison aligns stable IDs, reports category and claim-status agreement, nominal confusion matrices, Cohen's kappa, reviewer distributions, abstentions, confidence and per-category positive agreement (`2*n_ii/(n_iA+n_iB)`). Undefined kappa or absent-category agreement remains null. Denominators and missing/invalid counts remain explicit. Kappa measures agreement, not correctness. There is no automatic 80%/0.60 acceptance gate: the old evaluation plan marks those thresholds as proposals.

The separate adjudication queue includes disagreements plus administrative evidence flags: strong categories, abstentions, low confidence, recorded caveats/counterevidence, differing evidence, contribution/outcome or confidence, and repeated narratives within a packet. Flags request human inspection; they do not establish an error or prescribe a category. Differing free-text rationale alone does not prove disagreement. Both original final CSVs and exact flagged source packets accompany an **empty existing Phase III-D worksheet**. No adjudication decision, consensus reference or training label is created. The worksheet is a preparation aid; it is not a complete reference-set schema. Future adjudication must document adjudicator independence and exposure.

## Existing documentation and schema limitations

- The canonical workflow retains historical Phase II statements and 40–50 batch guidance. This authorized III-G operational supplement uses a default maximum of 40 and identifies the actual completed phases. It does not change the evidence rubric or historical files.
- The existing human validator requires a distinct narrative source path for a second application when no outcome is given. The prose rubric could permit distinct applications in one field. Preserve the validator and refer such a blocked submission to the coordinator for a proposed, explicitly approved resolution; do not force a different category or fabricate an outcome.
- Mechanical exact-quote validation cannot establish relevance, attribution or semantic support. All proposed strong categories are queued for human inspection. Human agreement alone is not ground truth.
- The existing packets intentionally contain pseudonyms and omit private original-ID mapping and secret keys. No separate skill ID exists; none is invented. Candidate text can still contain personal information.
- The pilot is selected development material with repeated narratives and unresolved source-use limitations. No independent benchmark, proficiency verification, publication or model-training permission follows from this infrastructure.

No models, inference, AI extraction, automatic adjudication, rubric changes, uploads or final-reference expansion are part of Phase III-G. Stop after implementation and validation until further authorization.
