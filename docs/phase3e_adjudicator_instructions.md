# Phase III-E: human adjudication handoff

Complete two separate tasks: 2 disagreements in `disagreement_cases.csv` and
8 flagged agreements in `evidence_review_cases.csv`. These CSVs are the complete
fillable templates; no third overlapping decision sheet is needed. All decision
fields start blank. No final label has been selected or recommended.

Use the unchanged [canonical rubric](../reference/annotation_guidelines.md),
[workflow](../reference/annotation_workflow.md) and
[evaluation plan](../reference/phase2_evaluation_plan.md) in this package.
In the repository's `docs/` copy of these instructions, those documents are adjacent.
The rubric's category table, decision sequence, fields and excluded shortcuts apply.
The workflow's later 380-pair steps are outside this handoff's authorization.

## Inspect the evidence independently

Read the entire supplied narrative, not just the quotations. Both original human
annotations are retained under `reviewer_a_` and `reviewer_b_`, including confidence,
contribution, outcome, caveats and abstention reason. `source_text` displays the
full context; the read-only `../source_packets.jsonl` preserves exact original
packet bytes and field paths. Locate its records by `pair_id`.

The `phase3d_flags` and `phase3d_recorded_reason` columns reproduce the recorded
human-review inspection questions from Phase III-D. Those questions were generated
by AI-assisted diagnostic inspection; they are neither adjudications nor preferred
answers. They are included solely to identify the issues the human must inspect.
No AI reviewer assessments, predicted labels or AI-versus-human results are included.
Do not access those materials, ask an AI assistant to decide, or optimize for an AI
label. Make your own evidence-based decision rather than simply choosing a reviewer.

Agreement and exact quotation validity do not establish semantic correctness.
Missing evidence is not evidence of missing ability. Preserve contradictions and
attribution limits. An unresolved case is acceptable; do not force consensus.
This is a development/calibration set, not an independent final test set or proof
of actual proficiency.

## Edit only the blank decision columns

Import CSV locally as UTF-8 comma-delimited text, with every column treated as text.
Keep multiline cells and all existing columns, row order and IDs unchanged. Existing
CSV formula escaping is retained; authoritative quote text is in JSONL. Do not
normalize or paraphrase quotation text. CSV cannot enforce permissions or dropdowns.

For both tasks enter `adjudicator_id`, `final_evidence_category`, exact final citation
pairs where applicable, `confidence` (`low`, `medium`, `high`), and `unresolved`
(`true` or `false`). Confidence concerns the annotation, not candidate ability.
Enter your own rationale. Secondary and counterevidence citations are optional
when inapplicable; every nonempty quote needs its path and vice versa.

For the 2 disagreements, also complete `final_claim_status` using `claimed`,
`not_claimed` or `unclear`, and `adjudication_rationale`.

For the 8 flagged agreements, keep `original_agreed_category` unchanged and complete
`evidence_quality_decision` and `review_rationale`. Decision vocabulary:

- `upheld`: original category and evidence are defensible. Record the retained
  category and the evidence you independently checked.
- `revised`: original category should change. Record your selected category,
  exact evidence and explicit reason for the revision.
- `unresolved`: available evidence does not permit a defensible decision.

Use the rubric's four exact category values: `mention_only`, `supported`,
`strongly_demonstrated`, `abstain_insufficient_evidence`. Final citations must be
exact contiguous substrings at their stated source paths. Explain contribution,
outcome scope and material caveats in the rationale; do not invent them.
If a decided category is abstention, state the canonical abstention reason in
the rationale. Abstention as a rubric judgment is distinct from an adjudication
left unresolved.

For an unresolved adjudication set `unresolved=true`, explain `unresolved_reason`
and the applicable rationale, and leave any undecidable final category/status blank.
In the agreement-review task also select `evidence_quality_decision=unresolved`.
Preserve useful exact citations. For a resolved decision use `unresolved=false`
and leave `unresolved_reason` blank. No field is automatically set to upheld.

## Return completed copies locally

Retain the distributed templates. Save completed copies to these paths relative
to the Phase III-E package root:

- `submissions/disagreement_cases.completed.csv`
- `submissions/evidence_review_cases.completed.csv`

Also supply a local `submissions/adjudicator_details.txt` note with your adjudicator
code, completion date, whether you were reviewer A/B or participated jointly,
relationship to the reviewers, and any previous exposure to AI assessments or
case discussions. Independence is currently unknown; it must not be assumed.
If you are not independent, disclose that limitation rather than omitting it.

Return the files to the project coordinator through the authorized local handoff.
Do not use cloud spreadsheets, external AI, uploads or public screenshots.
The coordinator should distribute only `adjudication/`, `reference/` and
`source_packets.jsonl`, not the repository, provenance manifest, private mapping,
secret key or previous AI reports. No material has been sent automatically.

Stop after submitting the human decisions. Validation and reference-set creation
require the completed files and explicit authorization to continue. Do not edit
Phase II, III-C or III-D artifacts or annotate other pairs.
