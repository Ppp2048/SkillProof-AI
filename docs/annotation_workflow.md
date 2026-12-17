# Phase II human annotation workflow

Phase II prepares an unlabelled local pilot. Human annotations, adjudication and
baseline/model evaluation have **not** been completed. Phase III requires explicit
approval. Use [the rubric](annotation_guidelines.md) and
[evaluation plan](phase2_evaluation_plan.md) together.

## Local packet layout

| File | Audience and use |
| --- | --- |
| `data/annotation/phase2_pilot_template.jsonl` | Frozen authoritative source packet and blank annotation schema. Coordinator keeps the original untouched. |
| `data/annotation/phase2_pilot_template.csv` | Blank master CSV with the same pairs and source context. |
| `data/annotation/reviewer_a/phase2_review.csv` | Reviewer A's independent copy. |
| `data/annotation/reviewer_b/phase2_review.csv` | Reviewer B's independent copy, in a different deterministic row order. |
| `data/annotation/phase2_sampling_manifest.json` | Coordinator only: strata, fingerprints, selection rationale, source identity and artifact hashes. No model targets. Hide from reviewers to avoid priming. |
| `data/annotation/private/phase2_id_mapping.json` | Coordinator only: original IDs and source line numbers. Never distribute to reviewers or commit. |
| `data/annotation_private/phase2_pseudonym.key` | Local secret used for stable HMAC pseudonyms. Preserve for reproducibility; never share or commit. |

CSV uses UTF-8 with BOM and standard quoted multiline cells. Import it into a local
spreadsheet as comma-delimited UTF-8 text; wrap `source_text`, quote and rationale
columns and freeze the header. Keep identifiers and text columns as text. CSV
cannot enforce dropdowns, formatting or access permissions. The validator checks
allowed values and exact citations; the JSONL master preserves exact Unicode text.
Formula-like cell contents are escaped when exported. JSONL source text is unchanged.

Reviewers edit only the blank reviewer columns. They can hide the long source
column temporarily while writing, but must read the full packet. Do not edit the
ID, skill or source columns. Do not use cloud spreadsheet auto-sync, external
language-model assistants, or public screenshots for this pilot. Access control
is operational: separate folders do not prevent a person with full filesystem
access from reading another reviewer’s file.

## Review and adjudication sequence

1. The coordinator assigns reviewer codes and provides each reviewer only their
   own packet plus this workflow and the rubric. Do not send the manifest, key,
   mapping or the other reviewer’s file. Nothing has been sent automatically.
2. After authorization to begin human review, use the first 20 pair IDs in the
   master CSV as a calibration batch. Both reviewers independently annotate those
   same pairs, locating them by `pair_id` despite different row orders. Discuss
   decision-rule disagreements after both submit. Record rubric revisions; these
   calibration items are development material, not a held-out benchmark.
3. Freeze the revised rubric. Independently annotate the remaining pairs without
   discussing individual decisions. Work in batches of 40–50. Do not backfill
   absent classes or accept a model suggestion as reference truth. Re-review the
   calibration batch if needed, but report its metrics separately.
4. Validate each completed file before freezing. The coordinator records completion
   date, reviewer code, rubric version and SHA-256 under the ignored annotation
   directory. Preserve original reviews; never overwrite them with consensus.
5. Compare by `pair_id`, not row order. A third adjudicator or designated coordinator
   reviews category, claim-status, citation, confidence and scope disagreements.
   If the two reviewers must adjudicate jointly, document that limitation.
6. Store decisions in a **new** local `data/annotation/adjudication/decisions.jsonl`
   after human review. For each pair, preserve both original decisions and record
   adjudicator ID, rubric version, final category/status, exact citations, rationale,
   unresolved issues and decision date. Do not create guessed decisions now.
7. Unresolved cases remain abstentions or are excluded from a clearly identified
   supervised subset with reason counts. Never silently drop them from metrics.
   Report pre-adjudication agreement separately from final adjudicated references.

Estimate the review schedule from measured time on the calibration batch. There
are 400 pairs and two independent reviews per pair; do not promise a completion
date before reviewer availability and the challenge deadline are confirmed.

## Validation commands

From `E:\Projects\SkillProof-AI`:

```powershell
# Initial readiness check: wholly blank rows are allowed.
python scripts/validate_annotations.py data/annotation/reviewer_a/phase2_review.csv --allow-blank
python scripts/validate_annotations.py data/annotation/reviewer_b/phase2_review.csv --allow-blank

# Once a whole reviewer file is complete, omit --allow-blank.
python scripts/validate_annotations.py data/annotation/reviewer_a/phase2_review.csv
```

The validator checks immutable metadata/context, unique known pair IDs, complete
pair coverage, allowed values, required rationale/task fields, quotation/path
pairing, and exact quotation substrings at the claimed source. It cannot determine
whether an exact quotation logically supports the label or whether the candidate
actually performed the task. Humans must check those questions. `--allow-blank`
permits entirely unstarted rows, not incomplete attempted rows.

## Reproduce the sampling

```powershell
python scripts/prepare_pilot.py --seed 42 --size 400 --as-of 2026-11-30
```

The default directory already exists after preparation, so this command will
refuse to overwrite it. To compare a rerun, use a new directory under `data/` and
the same local key:

```powershell
python scripts/prepare_pilot.py --output-dir data/annotation_rerun --seed 42 --size 400 --key-path data/annotation_private/phase2_pseudonym.key
```

Selection depends on source bytes, seed, sampling algorithm, audit frequencies and
as-of date. Pseudonymous IDs and reviewer ordering additionally depend on the key.
The first run creates a random local key; a new key changes pseudonyms, not the
selected pairs. Do not replace the key to obtain a purportedly identical export.
The script rejects a source hash, size or modification timestamp different from
the Phase I audit. Changed source metadata requires investigation, not editing the
old audit to bypass the guard.

The sampler uses seeded hash priorities, bounded candidate pools and overlapping
coverage targets, not a simple random draw. It prioritizes work variants, summary
templates and rare skills, then fills designated strata and underrepresented skills.
It caps each candidate at two pairs and disallows the same target skill paired
with the same number-masked summary and set of normalized work descriptions twice.
It preserves repeated passages within a packet so the reviewer can notice them.
The [pilot preparation report](../reports/phase2_pilot_preparation.md) documents actual
coverage, target shortfalls and the limits of representativeness.

The generated files are excluded by `.gitignore`. There is no local `.git`
directory in this workspace; ignore rules were checked in an isolated temporary
Git repository. When Git is initialized later, inspect staged paths and never force
add candidate files. Reports and documentation contain aggregates and fictional
teaching examples only; do not paste pilot excerpts into commits or submissions.
