# Phase III-B: citation selection and reliability experiment

This extends the Phase III-A engine without changing the Phase II rubric, human
schema, sampling artifacts or original dataset. It is limited to the same 20
development pairs. Both simulated reviewers still use Gemma 3 4B; persona separation
does **not** establish statistical independence, correctness or human reliability.

## Execution

```powershell
python -m unittest discover -s tests -v
python scripts/run_calibration.py --config config.phase3b.toml
```

Run only when explicitly authorized. The command creates a new run every time;
it does not resume, overwrite or silently rerun invalid assessments. No additional
models or packages are required. The existing default `config.toml` remains V1;
`config.phase3b.toml` selects protocol `citation-v2`, prompt `dual-review-v2`, and
the precise baseline run `20261130T100553Z_f44613b5`.

Both personas have separate versioned files in `prompts/phase3b/`. Shared inference
settings are unchanged from the baseline: installed `gemma3:4b`, temperature 0,
seed 42, timeout 240 seconds, 8,192 context tokens, 1,024 output tokens, keep-alive
10 minutes, and at most two attempts. No token-budget increase was needed to start
this experiment: the baseline truncations involved repetitive prose rather than
an oversized prompt. Check observed token counts in each run's reliability metrics.

## Data and call flow

1. Reuse the frozen Phase III-A selection. Refuse a missing selection, different
   IDs/order, different source packets, or an incomplete baseline run. Join source
   packets by stable ID and verify Phase II artifact hashes as before.
2. Hash the original source, Phase II protected artifacts, and every existing file
   in `data/annotation/phase3a/` and `reports/phase3a_calibration/`. Record bytes,
   hash and modification time before and after. Existing output paths fail closed.
3. Build a deterministic catalog of **whole original source fields**, assigning
   `s000`, `s001`, etc. in packet order. Each entry retains path, role and exact
   Unicode text. Both reviewers receive identical user messages; only personas
   differ. No scores, original identity mappings or previous reviews enter a prompt.
4. In one isolated call per reviewer, first select `primary_id`, `secondary_id` and
   `counterevidence_id`, then assess target meaning, target action, relevance and
   attribution. The response schema constrains IDs to the supplied catalog or empty.
   A single call avoids doubling local CPU inference cost; field ordering and
   instructions guide selection first, but do not prove the model's internal process.
5. Persist exact HTTP request JSON bytes before transmission and response bytes
   before decoding or parsing. Capture malformed JSON, duplicate keys, incomplete
   responses, token truncation, timeouts and retry history. Transport failure is
   never converted into an abstention. A timeout without a returned body has no
   fabricated response archive.
6. Validate the compact selection contract. Unknown IDs/fields/types are invalid,
   with no fuzzy matching, fallback citation or normalization. Resolve valid IDs
   by direct lookup into the source catalog and retain the original generated
   response separately. Pass the expanded annotation through the unchanged existing
   validator. Positive categories also require self-check values
   `target_application` and `candidate`; inconsistent checks are invalid.
7. Save expanded annotations, raw selection, validation and provenance. Compute
   agreement only after both isolated assessments are saved. Compare by ID, preserve
   disagreements, and produce private escaped side-by-side HTML. No consensus label
   or preferred reviewer is selected.

## Compact response and compatibility

`labeling/citation_review.py` owns the V2 protocol. It generates 15 required string
fields, replacing free-text quotations/paths and redundant generated explanations:

| Generated field | Expanded annotation or check |
| --- | --- |
| `primary_id` | Exact whole-field `exact_evidence_quote` and `source_path`. |
| `secondary_id` | Exact whole-field secondary quote/path or both empty. |
| `counterevidence_id` | Exact whole-field counterevidence quote/path or both empty. |
| `target_skill_meaning` | Required reviewer interpretation, preserved in generated response. |
| `target_action` | Documented alias to both `candidate_contribution` and `task_or_application`. |
| `skill_relevance` | `target_application`, `mention_or_exposure`, `adjacent_only`, or `ambiguous`. |
| `candidate_attribution` | `candidate`, `other`, `unclear`, or `not_applicable`. |
| `claim_status`, `evidence_category`, `outcome`, `abstention_reason`, `confidence`, `evidence_basis` | Copied unchanged into existing fields. |
| `caveats` | Copied unchanged; also used as counterevidence prose only when a counterevidence ID is supplied. |
| `rationale` | Copied unchanged; also used as inference explanation when evidence basis is inference. |

The adapter always produces the existing 18 model-facing fields plus trusted
runtime identity/version metadata. These explicit aliases reduce output redundancy;
they do not create an unstated action, outcome or explanation. No repair is made to
invalid generated values. A valid ID is a selection instruction, not a fabricated
quotation being corrected. Exact whole-field quotation may be less focused than a
short span; human reviewers must still judge the decisive content and caveats.

An abstention reason must be empty for every non-abstention. An abstention must
provide a canonical reason. Interpretable claims lacking application remain
mention_only; genuinely ambiguous or conflicting attribution can justify abstention.
No class quota is applied. Concrete learning projects can count as application;
generic interest or course attendance cannot. Absence of a literal name is not an
automatic rejection, while neighboring technology is not automatic support.

## Outputs and interpretation

```text
data/annotation/phase3b/runs/<unique_run>/
  selection.json, packets.json, config.json, rubric.md
  agent_a_persona.md, agent_b_persona.md, preflight.json, run.json
  agent_a/<pair_id>/request.json
  agent_a/<pair_id>/attempt_01.request.bin, attempt_01.response.bin
  agent_a/<pair_id>/attempt_01.json, result.json
  agent_b/<pair_id>/...             # same independent structure
  comparisons/comparison.json, comparison.html
reports/phase3b_calibration/<unique_run>/metrics.json, report.md
reports/phase3b_reliability_diagnosis.md
reports/phase3b_calibration_comparison.md
```

Raw requests include the schema and full local candidate context and are sensitive.
All candidate-level artifacts stay under ignored `data/`; reports are also ignored.
General repository docs and tests contain no actual candidate quotations. Human
corrections must be separate records keyed by run, pair and reviewer, never edits
to raw responses or the existing Phase II blinded human files.

`evaluation/reliability.py` counts assessment status, overlapping validation errors,
conditional violations, citation failures by slot, abstention reasons, transport
errors, truncation, prompt/output token distributions and request time. Existing
agreement metrics retain their original denominators: jointly valid pairs versus
all paired emitted categories, including invalid responses. Per-category agreement
is symmetric `2*n_cc/(n_cA+n_cB)`, undefined when neither uses the category.

`scripts/compare_calibration_runs.py <baseline-run-directory> <new-run-directory>`
creates the aggregate Markdown/JSON comparison and a private `self_checks.html`
alongside the new comparison. It refuses to overwrite reports. It also checks
identical reviewer user messages/schemas and compares agreement on the common
subset jointly valid in both experiments. Explicit placeholder/self-check screens
are inspection cues, not estimated semantic error rates. Candidate-level output is
kept in the private HTML, never the aggregate report.

Exact source selection makes quote integrity substantially easier **by design**;
it cannot certify semantic relevance, attribution, outcomes or correctness. The
relevance/attribution checks are model self-reports, not an independent semantic
validator. All positive evidence remains flagged for human entailment review. The
existing nonempty-string checks can admit meaningless text such as a literal
`none` in an action/outcome field; the comparison screens expose obvious action
placeholders without changing saved annotations or counting them as human judgments.
These weaknesses must not be hidden by a high mechanical validity rate. The
human validator's second-application rule is stricter than the prose rubric when
two applications occupy the same field; it remains unchanged for this experiment.

Fixed seed/settings and frozen input hashes support reproducibility but do not
guarantee bit-identical generation across Ollama builds or hardware. This rerun
uses the same development examples that informed prompt changes, so improved
agreement is neither held-out performance nor human inter-reviewer reliability.
Review disagreements, all strong labels, contradictory/low-confidence cases and
agreements independently before considering any larger experiment. No training,
remaining-380 annotation, upload, commit or push is part of this phase.

## Completed experiment

The `dual-review-v2` run `20261130T130205Z_d4a958e7` completed all 40 assessments
on the same 20 pairs: 27 mechanically valid, 13 invalid, no failed inference or
truncation, and all 40 primary quotations/paths exact. Jointly valid agreement was
6/10 (60%, kappa 0.2727), down from 5/7 in the baseline. All 40 self-checks asserted
target application and candidate attribution, so those fields did not provide the
intended discrimination. No secondary/counterevidence citations or abstentions were
emitted. Mechanical improvement does not establish semantic improvement; the system
is not ready for the larger experiment. See the ignored local comparison report
for case findings and required human review. All 73 offline tests passed. Stop after
Phase III-B; no further annotation or training is authorized by this result.
