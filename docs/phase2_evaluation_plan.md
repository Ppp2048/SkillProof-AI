# Phase II evaluation plan

This plan evaluates consistency in interpreting supplied text. It does not establish
real-world proficiency, verify employment, or validate platform scores. No measured
annotation agreement or model performance is available until the human pilot is
completed. No training or model evaluation runs are part of Phase II.

## Freeze the comparison units

Use `pair_id` to align reviewer A and B and retain `candidate_pseudonym` for related
pairs. Freeze the master source packet, rubric version and reviewer files with
checksums. Report the 20-item calibration batch separately from the other 380 pairs.
If the rubric changes after review starts, re-annotate affected items under the
final version rather than mixing versions. Keep all exclusions and missing reviews
visible, with reasons. Duplicate paragraphs are not independent observations.

Claim status is a separate nominal decision from evidence category. Report both.
This pilot samples listed claims, so `not_claimed` sensitivity cannot be estimated.
The four evidence categories are nominal for the main agreement analysis:
abstention is not the bottom of an ordinal ability scale.

## Agreement and confusion

| Measure | Definition and reporting |
| --- | --- |
| Completion | Reviewed pairs / assigned pairs for each reviewer; number of matched completed pairs and exclusions. Blank annotation is not abstention. |
| Raw agreement | Equal categories / matched completed pairs. Also report claim-status agreement separately. |
| Cohen's kappa | `kappa = (p_o - p_e) / (1 - p_e)` for two independent reviewers; `p_e` comes from the product of reviewer marginal category proportions. If `p_e = 1`, report undefined, not perfect agreement. |
| Confusion matrix | Four-by-four counts, rows A and columns B, plus reviewer marginal distributions and row percentages with denominators. Neither reviewer is ground truth. |
| Per-class agreement | For class `c`, symmetric positive agreement `2*n_cc / (n_cA + n_cB)`. If neither reviewer uses the class, report not estimable, not zero or one. Show the counts alongside rates. |
| Adjacent boundary disagreement | Explicit counts for mention-only versus abstention and supported versus strongly-demonstrated. These drive rubric simplification. |

Kappa is sensitive to class imbalance and marginal disagreement; high raw agreement
can coexist with low kappa. Report both with class counts, not a single success
number. Do not apply weighted kappa to all four classes as though abstention were
ordered. Small or absent classes prevent defensible class-level conclusions.

For uncertainty, resample clusters rather than individual rows where possible:
start with candidates, and assess sensitivity to shared narrative-template groups.
If a template-connected component dominates the sample, ordinary cluster bootstrap
intervals are not reliable evidence of generalization. Report descriptive counts
and that limitation rather than narrow pseudo-precise intervals.

## Citation correctness and abstention

Mechanical checks use the immutable JSONL master. Report exact quotation validity
as valid nonblank quotation/path pairs divided by submitted quotation/path pairs;
also report how many non-abstained rows omit a required primary citation. Path
correctness requires that the path exists in the same candidate packet. Report
primary, secondary and counterevidence citation counts separately.

Human review must additionally judge whether the quotation concerns the target
skill, attributes the task to the candidate, and supports the stated category and
rationale. An exact substring can still be irrelevant, selectively quoted or
misleading. Review all strong-category and disagreement cases plus a seeded subset
of agreements; report that subset's selection method and denominator separately.

Report each reviewer's abstention rate over completed rows, reason distribution,
agreement on abstaining and non-abstained agreement. Do not improve performance by
silently discarding hard cases. Later model evaluation should report coverage
(fraction receiving a substantive judgment) together with error among accepted
judgments and error on the full adjudicated set. Confidence is reviewer uncertainty,
not a probability that the candidate has the skill.

## Stratum and template analysis

The coordinator joins the private manifest only **after** independent labels are
frozen. Report agreement and confusion for:

- Go with and without a literal narrative match; inspect whether ordinary-language
  words are mistaken for technology use. Other ambiguous terms require their own
  reviewed cases before claiming broad ambiguous-skill performance.
- Literal versus nonliteral skill matches, rare skills, common skills, learning
  cues versus no learning cue, repeated narratives, anomaly-screened profiles and
  certification presence. These strata overlap and are heuristic screens, not labels.
- Work-description and summary-template groups, highlighting repeated disagreements
  on the same wording. Report unique text-group counts alongside profile counts.

Coverage quotas deliberately enrich difficult and rare examples. They are not a
probability sample with known inclusion probabilities. Do not extrapolate pilot
class prevalence or accuracy to all 960,302 pairs; do not invent sampling weights.

For future held-out evaluation, construct a bipartite graph of pairs/candidates and
all their normalized work and number-masked summary templates. Keep connected
components together when splitting. A single shared template can connect many
otherwise distinct candidates. If components make a usable split impossible,
state that this corpus cannot support an independent template-generalization
benchmark; acquire authorized independent evidence or restrict the claim to
within-corpus rubric performance. Candidate-only random splits are unacceptable
evidence of unseen-template improvement.

The pilot is development material. It is not automatically a final holdout after
its rubric, prompts or aliases have been tuned. Freeze a separately justified test
set before Phase III optimization. No train/test allocation is produced now.

## Proposed decision gates for the next phase

These are planning thresholds, not established scientific guarantees or achieved
results. Confirm them with the project owner before using them as acceptance gates.

1. Complete two independent reviews and resolve all mechanical schema/citation
   errors. Every adjudicated reference must retain source provenance and rationale.
2. Aim for at least 80% raw category agreement and kappa of at least 0.60 on the
   non-calibration pilot; interpret with marginals, uncertainty and boundary errors.
   A high aggregate score cannot excuse a systematically confused category.
3. If either key category boundary remains unclear, revise/merge categories and
   repeat review before producing training targets. With fewer than 20 uses of a
   category by either reviewer, treat its reliability as insufficiently characterized,
   rather than manufacturing examples to meet a count.
4. Review all proposed strongly-demonstrated decisions and material contradictions.
   Preserve unresolved abstentions; do not force a non-abstained consensus.
5. Before external customization or publication, confirm permitted uses and a
   credible evaluation split, and obtain explicit Phase III approval.

Once authorized later, compare the frozen rule and Gemma baselines with any adapted
model on identical inputs and independently adjudicated references. Report macro
and per-class precision/recall/F1, confusion, citation correctness, abstention/coverage,
latency and failure rate, plus paired uncertainty where dependence permits.
Ranking NDCG requires a separate independently judged query–candidate relevance
task. Neither this rubric nor TalentEngine's reported NDCG@10 of 1.0 establishes
that ground truth.
