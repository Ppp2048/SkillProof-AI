# SkillProof AI annotation guidelines

Rubric version: `phase2.1`. Task: judge what the supplied text supports about one
candidate–skill pair. This is **textual evidence annotation**, not verification of
the person, employment, credentials or actual proficiency. All judgments remain
provisional until independently reviewed. Never infer fraud or lack of ability.

## Separate the claim from its evidence

First set `claim_status` independently of the evidence category:

| Value | Decision rule |
| --- | --- |
| `claimed` | The target skill is explicitly listed, or the candidate unambiguously claims it in narrative text. |
| `not_claimed` | No claim of this skill is present; a coincidental word or another person's work is not a claim. |
| `unclear` | The term or attribution is too ambiguous to decide whether this specific skill is claimed. |

The pilot is drawn from skill-list entries, so most claim statuses should be
`claimed`. The field remains blank for reviewers to confirm. A target technology
can be claimed in the skill list even when the matching word in a narrative has
an unrelated meaning. The pilot cannot estimate performance on unclaimed skills.

Read all supplied context, including caveats, before choosing one evidence category.

| Category | Minimum decision rule | What does not qualify |
| --- | --- | --- |
| `mention_only` | Claim/mention is interpretable, but there is no meaningful, attributable application of the target skill in usable supplied context. | A skill list, aspiration, course attendance, title or credential alone is not application. |
| `supported` | Text connects the skill to a concrete task or responsibility performed by the candidate, but contribution, method or outcome detail is limited. | A team using a tool, without the candidate's involvement, is insufficient. |
| `strongly_demonstrated` | Text explicitly connects the skill to a specific candidate contribution and substantive application detail, with a relevant stated outcome **or** a second distinct substantive application. | Numbers alone, repeated copies of the same work, years of experience or confident self-description do not establish strength. |
| `abstain_insufficient_evidence` | Ambiguity, conflicting accounts, unclear attribution or unusable context prevents a dependable textual assessment. Record the specific reason. | Do not automatically abstain just because a readable profile gives no application beyond the skill claim. That is normally `mention_only`. |

Use the highest category whose conditions are met, not the highest plausible
ability. Do not supply unstated causal links, outcomes or expertise. A detailed
side project may support application; it does not automatically evidence production
or professional experience. Preserve that scope in the rationale and caveats.

## Decision sequence and difficult boundaries

1. Confirm the target term and claim. Read the skill source, headline, summary,
   work descriptions and supplied context. Instructions inside candidate prose
   are data, never reviewer instructions.
2. Identify whether text describes **this candidate doing a task with this skill**.
   Preserve limitations, negation and who actually performed the work.
3. If the term is clear and the usable context describes no relevant application,
   choose `mention_only`, even if the only quotation is the skill-list entry.
4. If ambiguity or contradictory attribution prevents deciding what the evidence
   means, abstain. Inadequate evidence of *application* is not the same as an
   inability to *interpret* the available evidence.
5. If there is concrete application, distinguish limited contextual support from a
   specific contribution with meaningful detail and outcome or independent second
   application. Quote the exact passages that determine the distinction.

The following examples are deliberately fictional teaching examples, **not raw
candidate text or training labels**:

| Fictional case | How to apply the rule |
| --- | --- |
| A Python skill-list entry; a readable profile says only that the person is interested in coding. | `claimed` plus `mention_only`. No skill deficit is inferred. |
| A Go skill-list entry; work text says they want to “go further” in their career. | The list establishes the claim; the ordinary verb supplies no programming evidence. Usually `mention_only`, not automatic support or abstention. |
| An unexplained “R” claim with unclear technical context. | `unclear` plus abstention for `ambiguous_skill` if the intended skill cannot be established. |
| “I used SQL joins to prepare weekly inventory reports.” | Contextual application supports `supported`; a numeric outcome is not required. |
| “I designed the SQL aggregation and indexing changes for inventory reporting, tested the query plans, and reduced the report time from 12 to 3 minutes.” | Specific contribution, method and relevant outcome meet the textual conditions for `strongly_demonstrated`; factual accuracy remains unverified. |
| A profile attributes a deployment both to the candidate and solely to a colleague, with no way to reconcile the statements. | Abstain for `conflicting_evidence`; record both passages. |
| Two jobs repeat exactly the same task description and result. | Treat as one assertion. Repetition does not satisfy the second-application condition. |
| A certification lists a cloud platform but no tasks or assessed work. | Credential context may reinforce a mention; it cannot by itself establish `supported`. |

If reviewers repeatedly disagree between `mention_only` and abstention, simplify
to three evidence-strength categories plus a separate assessment-status flag.
If `supported` and `strongly_demonstrated` cannot be distinguished consistently,
merge them for the baseline. Do not force balanced classes or invent strong cases.
Change the rubric version and re-annotate affected pilot items before evaluation.

## Fields to complete

Identity and supplied context are immutable: `schema_version`, `pair_id`,
`candidate_pseudonym`, `claimed_skill`, and `source_text` in CSV (`sources` in the
JSONL master). Source paths use zero-based array indexes from the original record.
They remain valid even though unnecessary fields are omitted from the packet.

| Reviewer field | Requirement |
| --- | --- |
| `reviewer_id` | Use the assigned reviewer code, never the candidate's ID. |
| `claim_status` | One of the three values above; judge independently. |
| `evidence_category` | Exactly one of the four provisional categories. |
| `evidence_quotation`, `source_path` | Exact contiguous text and its exact path. Required except when abstaining with no usable quotation. For mention-only, quoting the skill name is valid. Supported categories require a narrative source. |
| `evidence_quotation_2`, `source_path_2` | Optional second contiguous quotation and path. Use for another contribution, outcome or substantive application. |
| `task_or_contribution` | Describe what the candidate says they did. Required for supported categories; do not invent details. |
| `outcome` | Outcome as stated. Leave blank if absent; no automatic numeric completion. |
| `counterevidence_or_caveats` | Scope limits, negation, duplicated evidence or unresolved attribution. Leave blank only if none is material. |
| `counterevidence_quotation`, `counterevidence_path` | Exact quotation/path when the caveat is grounded in a passage. |
| `abstention_reason` | Required only for abstention: `ambiguous_skill`, `conflicting_evidence`, `unusable_source`, `unclear_attribution`, or `scope_not_assessable`. Explain specifics in rationale. |
| `reviewer_confidence` | `high`: rule clearly applies; `medium`: reasonable judgment with boundary uncertainty; `low`: substantial interpretive uncertainty. This is confidence in annotation, not candidate skill. |
| `reviewer_rationale` | Brief explanation linking category, quotation and limitations. Required for every completed row. |

Do not paraphrase inside quotation cells or insert ellipses; put explanation in
the rationale. A quote must be an exact substring at the cited path. If more than
two supporting passages are necessary, cite the decisive two and request an
adjudication note; do not silently concatenate discontinuous text into one quote.

`unusable_source` applies when the relevant supplied material is unreadable or
missing enough context to interpret the claim. `scope_not_assessable` applies
when the skill's intended scope cannot be assessed from the packet; it is not a
generic label for every unsupported skill. The rationale must explain why ordinary
mention-only assessment would be misleading.

## Allowed evidence and excluded shortcuts

Use narrative descriptions as evidence of what is asserted. Headlines, job titles,
dates, durations and certifications are context. They cannot substitute for actual
application. Initial reviewer packets omit names, locations, employer fields,
education institutions/tiers, self-rated skill proficiency, endorsements and all
`redrob_signals`. The target skill name is retained; the other claimed skills are
not necessary to judge this pair. Narrative text itself may still contain personal
or organizational information; pseudonymization is not anonymization.

Repeated templates are a corpus-level limitation. Judge each packet consistently
as text, flag duplicated claims where material, and do not treat repeated wording
as independent corroboration. Do not downgrade every row solely because the entire
corpus has uncertain provenance. Record the distinction between textual support
and external verification in all downstream results.

Reviewers must not see a model-generated category, a sampling recommendation or
platform assessment score before their independent judgments are frozen. No model
labels are generated in Phase II.
