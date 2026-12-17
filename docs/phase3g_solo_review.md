# Phase III-G solo, label-only review

This is a separate, local workflow for one human reviewer to label the same 380
Phase III-G candidate–skill cases. It does not change the frozen Phase III-G
review packets, saved machine assessments, or rubric. The task is to judge the
textual evidence under rubric `phase2.1`; it is not external verification of a
person or a measure of actual proficiency.

## Reviewer instructions

Open `outputs/phase3g_solo_review_20261209/skillproof_phase3g_solo_human_review.xlsx`
in desktop Excel. Read all evidence shown for each case and choose exactly one
value from the `human_label` dropdown. Do not add notes or change the case ID,
skill, or evidence. The two adjacent review fields are formula-driven completion
status and local timestamp; they are not inputs. If wrapped text is clipped,
select the cell and use the formula bar or expand the row to read the full cell.

The four choices keep the existing `phase2.1` definitions in
[`annotation_guidelines.md`](annotation_guidelines.md):

- `mention_only`: the claim is interpretable, but the supplied context gives no
  meaningful, attributable application.
- `supported`: the text connects the skill to a concrete task or responsibility,
  with limited contribution, method, or outcome detail.
- `strongly_demonstrated`: the text connects a specific contribution to
  substantive application detail and a relevant outcome or a second distinct
  substantive application.
- `abstain_insufficient_evidence`: ambiguity, conflicting accounts, unclear
  attribution, or unusable context prevents a dependable textual assessment.

Do not treat a readable profile with no application beyond the claim as automatic
abstention; the rubric normally calls that `mention_only`. Do not infer that a
candidate lacks the skill. The `candidate_evidence` cell includes the complete
context provided in the original packet, with source-path and role tags.

Machine assessments are not present in the workbook. Do not inspect or request
them before all 380 human labels have been saved. This is one person's
label-only exercise: it does not measure independent inter-rater reliability,
does not constitute adjudication between reviewers, and does not make the human
labels ground truth.

## Automatic status, timestamps, and comparison

The workbook formulas show `Pending`/`Complete` and capture the first local Excel
calculation time when a label is selected. The workbook uses iterative
calculation (100 iterations, maximum change 0.001) to retain that first
timestamp. Keep formulas intact and use desktop Excel so they recalculate and
save. The status helper checks all row IDs and label values independently.

Before review starts, open PowerShell at the project root and run:

```powershell
python -B scripts/phase3g_solo_review.py watch --interval-seconds 15
```

Keep that window open while the workbook is being reviewed. It polls the saved
workbook locally. It does not read any machine assessment until it finds exactly
380 unique expected IDs, unchanged skill/evidence cells, valid labels for every
case, and intact completion/timestamp formulas. Then it reads the two existing
Phase III-G v2 assessment files and writes new, timestamped Markdown and JSON
comparison reports under:

```text
outputs/phase3g_solo_review_20261209/comparisons/
```

If the watcher was not running, start it after saving the completed workbook; it
will perform the same checks and comparison. `status` can be used at any time to
check progress without reading machine outputs:

```powershell
python -B scripts/phase3g_solo_review.py status
```

Invalid labels, duplicate or missing IDs, changed evidence, or deleted formulas
block comparison; no case is silently skipped or assigned a replacement label.
Reports compare each machine reviewer separately and describe agreement only.
They do not convert machine or human consensus into reference truth.

## Data handling

Keep the workbook and report output local. Share only the workbook with the
reviewer. Do not email, upload, sync, or place it in a cloud spreadsheet. The
project's existing `.gitignore` excludes `/outputs/` and `*.xlsx`.
