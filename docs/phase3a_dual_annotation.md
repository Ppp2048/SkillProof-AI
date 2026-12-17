# Phase III A dual agent annotation engine

This local engine runs two **simulated AI reviewers** on the designated 20-item
calibration set. It does not create human ground truth, annotate the remaining
380 pilot items, or authorize training. Both personas currently use the same Gemma
model; persona separation does not establish statistical independence.

## Architecture and execution

1. `scripts/run_calibration.py` loads the existing TOML configuration.
2. `labeling/calibration.py` checks protected file identities, reads the Phase II
   manifest, freezes designated pair IDs, and joins the immutable JSONL packets by
   ID. It refuses any selection other than 20 unique known IDs.
3. `labeling/dual_review.py` creates a fresh two-message request for each reviewer:
   shared instructions and the unchanged full annotation guide, then a separate
   persona; the user message contains exactly the same source packet and target
   skill for both. The request contains no reviewer output, human annotation,
   sampling stratum, platform score or original identity mapping.
4. The existing `OllamaClient` sends independent nonstreaming requests to loopback
   only. It disables proxies and redirects. Preflight requires the configured
   model to be installed locally and records server version and model digest.
   There is no pull, download or external inference path in the runner.
5. Every raw transport attempt is saved before validation. The agent schema maps
   onto the existing Phase II human validator for quotations, source paths, enum
   values, mandatory fields, abstention and strong-category prerequisites.
6. `evaluation/agreement.py` joins both results by pair ID, computes nominal
   agreement, and flags disagreements and cases needing human semantic review.
7. Aggregate JSON/Markdown is written under `reports/phase3a_calibration/`; the
   private side-by-side HTML and full comparison JSON remain under ignored `data/`.
   Source and Phase II hashes/mtimes are checked again after the run.

Calls are sequential to suit the local 16 GB machine. A/B scheduling alternates
across pairs to reduce order/thermal confounds. There is no multi-turn conversation
or shared response history. The shared rubric is placed before persona instructions
to allow prompt-prefix caching without sharing another reviewer's answer.

The small `ReviewBackend` protocol (`model`, `model_info`, `chat_capture`) permits
future **explicitly authorized** backend comparisons. Only the local Ollama backend
is wired into the command. Mock backends are used by tests, never as calibration
results.

## Calibration designation and frozen artifacts

The actual Phase II manifest contains no calibration-ID field. The unchanged
`docs/annotation_workflow.md` explicitly designates the first 20 pair IDs in the
frozen master CSV. The one-time migration verifies that CSV's SHA-256 against the
manifest, then saves these IDs to:

```text
data/annotation/phase3a/calibration_selection.json
```

The migration records manifest, CSV and workflow hashes and its selection method.
All subsequent lookup is by these frozen IDs, not CSV row position. It never edits
the Phase II manifest or reviewer files. A missing or unrecognized designation is
an error, not permission to choose an arbitrary batch.

If a future supplied manifest explicitly contains `calibration_pair_ids`,
`calibration.pair_ids`, or member entries with `split: calibration`, the runner
honors that designation. Malformed/unknown/duplicate IDs, a non-20 count, conflicting
frozen selection or changed template/manifest hashes stop execution.

Each run uses a unique UTC timestamp plus random suffix. Existing run directories
and result files are never overwritten. No automatic resume skips unfinished
work; an intentional rerun creates another directory for the same 20 IDs. Source
files remain immutable, and earlier bad outputs are retained.

## Reviewer configurations and prompts

The two persona files are `prompts/phase3a/agent_a.md` (Evidence Auditor) and
`prompts/phase3a/agent_b.md` (Practical Skills Assessor). They change emphasis, not
the rubric's categories or thresholds. The canonical rubric is
`docs/annotation_guidelines.md`, version `phase2.1`, read directly at runtime.

Both configured reviewers initially use:

| Setting | Value |
| --- | --- |
| Model | `gemma3:4b` |
| Temperature | 0.0 |
| Seed | 42 |
| Request timeout | 240 seconds |
| Context window | 8,192 tokens |
| Maximum generated tokens | 1,024 |
| Keep alive | 10 minutes |
| Maximum attempts per reviewer/pair | 2 |
| Delay between retries | 1 second |
| Prompt version | `dual-review-v1` |

`[annotation.agent_a]` and `[annotation.agent_b]` override shared `[ollama]` settings.
The default old client interface remains `chat_json(messages, schema)`; the new
`chat_capture` method exposes raw failures for auditability. Model names are
configurable, but cloud-labelled models are rejected and the runner preflights
local installation. A different backend is not activated by configuration alone.

The run stores full configuration, exact packet/rubric/persona copies, input and
prompt hashes, implementation file hashes, Ollama version, model digest and raw
envelope timing/token metadata when returned. Fixed settings support reproducible
inputs; generated text is not guaranteed bit-identical across hardware, model
builds or Ollama versions. Same-model errors remain correlated.

## Annotation extension and evidence checks

The original human contract and assessment schema are unchanged. The new
`schemas/agent_annotation.py` maps AI fields to the human validator and adds model
provenance, separate contribution/application fields and inference disclosure.

| AI field | Mapping or meaning |
| --- | --- |
| `pair_id` | Frozen pilot pair ID, attached by the runner. |
| `candidate_id` | **Pseudonymous** candidate ID, not an original identifier. |
| `target_skill` | Existing `claimed_skill`, not a model-generated replacement. |
| `claim_status`, `evidence_category` | Exact Phase II enums. |
| `exact_evidence_quote`, `source_path` | Primary exact quote and existing packet path. |
| `secondary_evidence_quote`, `secondary_source_path` | Optional second citation. |
| `candidate_contribution`, `task_or_application`, `outcome` | Separate explanatory fields; absent outcomes remain empty. |
| `caveats`, `counterevidence` | Explanatory prose preserving limitations/contradictions. |
| `counterevidence_quote`, `counterevidence_source_path` | Optional exact counterevidence citation. |
| `abstention_reason`, `confidence`, `rationale` | Existing controlled reasons, low/medium/high confidence and explanation. |
| `evidence_basis`, `inference_explanation` | Direct assertion, disclosed inference or none; inference requires explanation. |
| `reviewer_id`, `model_id`, `prompt_version` | Trusted runtime metadata attached independently of generated text. |

All declared quotations must be exact contiguous substrings at their own source
paths, including secondary and counterevidence quotes. Supported/strong categories
require a narrative citation and stated contribution/application. A strong category
requires an outcome or a second distinct narrative source under the existing
validator. Abstention requires a controlled reason; an inference failure is **not**
converted into an abstention or a label.

Invalid quotes, invented paths, unsupported schema values and missing prerequisites
are flagged as invalid. They are never normalized, paraphrased, repaired, silently
deleted or replaced with another quotation. Semantically inappropriate but exact
quotes can still pass mechanical checks: human review remains mandatory. An exact
skill-name absence in a positive quote triggers an alias/relevance review flag,
not automatic invalidation or a claim that the skill is absent.

## Failures, raw preservation and comparison

Timeouts, HTTP errors, malformed JSON, duplicate JSON keys, nonfinite constants and
truncated/incomplete generation are captured. Transport/malformed-response failures
may retry with the **same original messages** and fixed settings, up to the limit.
No failed answer or corrective prompt is fed back. A parsed response with invalid
evidence/schema is recorded once and not retried. This prevents hidden selection
of whichever answer happens to pass. Raw response bytes are preserved as base64
alongside decoded text and the parsed envelope; backend exceptions without a
response are explicitly recorded as such.

Local output layout:

```text
data/annotation/phase3a/
  calibration_selection.json
  runs/<run_id>/
    selection.json, packets.json, config.json, rubric.md
    agent_a_persona.md, agent_b_persona.md
    preflight.json, run.json
    agent_a/<pair_id>/request.json, attempt_01.json, [attempt_02.json], result.json
    agent_b/<pair_id>/request.json, attempt_01.json, [attempt_02.json], result.json
    comparisons/comparison.json, comparison.html
reports/phase3a_calibration/<run_id>/metrics.json, report.md
```

The human-readable HTML displays both assessments side by side, with HTML-escaped
text so candidate/model content cannot become executable page markup. It flags
different categories, quotes, paths, rationales, caveats and counterevidence;
abstention-versus-positive cases; strong/low-confidence decisions; invalid agreement;
and positive agreement whose semantic support remains unverified. Differences in
wording are not automatically disagreements in meaning.

The engine reports overall agreement, per-class symmetric positive agreement,
confusion matrix, Cohen's kappa, reviewer confidence/abstention distributions and
quotation/path validity with explicit denominators. It reports both:

- Emitted-category agreement including mechanically invalid assessments, visibly
  labelled so apparent consensus is not hidden.
- Primary agreement restricted to pairs for which **both** assessments pass
  mechanical validation. Missing/failed/invalid pairs remain counted separately.

An absent category's per-class agreement is null, not perfect agreement. Kappa is
null for no paired observations or expected agreement of one. Failures are never
counted as abstentions. Kappa measures agreement, not correctness; class imbalance,
template reuse, twenty development items and shared-model error correlation all
limit interpretation. No majority vote or consensus reference label is produced.

All positive decisions are flagged for human entailment review, including agreed
ones. Unsupported reasoning and irrelevant exact quotes cannot be reliably detected
by substring checks. Their status is explicitly **unreviewed**, not certified
supported. Keep later human corrections in a new local file keyed by run ID,
pair ID and reviewer ID; include original result hash, adjudicator, date, correction
and rationale. Do not overwrite raw results or the still-blinded human CSVs.

## Run and test

```powershell
python -m unittest discover -s tests -v
python scripts/run_calibration.py
```

No Ollama is needed for tests. Actual calibration requires the existing Ollama
service and installed local model. A sandbox may deny even localhost sockets; the
actual task used an approved local-only command outside that restriction. There
is no automatic network escalation in the application.

If preflight fails, the runner emits a blocked report with explicit not-run results
and no invented annotations. Inspect the report before rerunning. Existing output
is never resumed or overwritten. The runner exposes no option to expand beyond
20 pairs. The remaining 380 pairs, model adaptation, external uploads, training
and Git commits/pushes require separate explicit authorization.
