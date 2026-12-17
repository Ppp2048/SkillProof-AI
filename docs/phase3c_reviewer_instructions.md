# SkillProof-AI: independent human review of 20 pairs

Assess what the supplied text supports about each candidate's claimed skill.
This is textual evidence review, not verification of actual ability. Use the
unchanged canonical [annotation guidelines](../../../docs/annotation_guidelines.md)
(phase2.1) and [annotation workflow](../../../docs/annotation_workflow.md).
The coordinator supplies these same documents to both reviewers. When reading this
file in `docs/`, use the adjacent `annotation_guidelines.md` and
`annotation_workflow.md`; the links above are for the distributed package README.

## Work independently

Receive only your own `human_review.csv`, this README, the shared read-only
`source_packets.jsonl`, and the two canonical documents. **Do not see the other
reviewer's annotations or any AI assessments, AI comparisons or suggested labels
before submitting your work.** Do not discuss individual decisions before both
submissions are frozen. Tell the coordinator before starting if you have already
seen assessments for these items. Keep that disclosure outside your review CSV.

Use local tools only. Do not upload any material to cloud spreadsheets, AI services,
email or other external systems. The coordinator must distribute only the assigned
files through the approved local process, not the whole repository or parent folder.
Do not request or open pseudonym mappings, keys, sampling manifests or AI artifacts.

## Fill your CSV

Import as UTF-8 comma-delimited text with all columns treated as text. The file has
a UTF-8 BOM and quoted multiline cells. Wrap long text and keep the header visible.
Use a local CSV-compatible editor. Do not convert identifiers or source strings.

Read the complete source context for each of the 20 rows. Keep `schema_version`,
`pair_id`, `candidate_pseudonym`, `claimed_skill`, and `source_text` unchanged.
The JSONL contains the authoritative original text and source paths. It is read-only:
do not normalize spelling, punctuation, whitespace or line breaks in that source.
CSV formula-escaping follows the existing project convention.

All 15 reviewer fields start blank, including `reviewer_id`. Enter your assigned
code (`reviewer_a` or `reviewer_b`) yourself. Fill the review fields according to
the canonical guide's field table. Use its exact category and reason values.
Claim status is distinct from evidence strength. Quote exact contiguous text and
its corresponding source path. Keep missing information, uncertainty and attribution
limits visible. A readable claim without application and an uninterpretable claim
have different rubric treatments. Missing evidence never proves missing skill.
Do not invent quotations, outcomes, counterevidence or ability judgments.

Do not add/remove rows or columns, reorder the file, or enter labels in the JSONL.
Save your own CSV locally. The two CSVs are separate files; edit only your assigned
one. CSV has no enforced dropdowns, protected cells or reviewer access controls.

## Submit

When finished, return your own `human_review.csv` to the coordinator through the
approved local handoff, with reviewer code and completion date in a separate note.
Do not send it to the other reviewer. Retain your original submission unchanged.
The coordinator freezes each submission separately before any comparison.

For later mechanical validation, the coordinator must supply the 20-pair template
explicitly, rather than the validator's default 400-pair template:

```powershell
python scripts/validate_annotations.py data/annotation/phase3c/reviewer_a/human_review.csv --template data/annotation/phase3c/source_packets.jsonl
python scripts/validate_annotations.py data/annotation/phase3c/reviewer_b/human_review.csv --template data/annotation/phase3c/source_packets.jsonl
```

These commands are for completed submissions; `--allow-blank` is only the package
preparation check. If the validator conflicts with a defensible rubric judgment,
send the issue separately to the coordinator rather than changing evidence just
to pass validation. Mechanical validation does not adjudicate meaning.

This package contains only the frozen 20 calibration pairs. The canonical workflow's
later remaining-pair and adjudication steps do not authorize work beyond these files.
Package preparation does not itself perform annotation, adjudication or evaluation.
