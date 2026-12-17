# Fixed 120-case hosted extraction evaluation

**Execution status:** complete for all planned cases. **Quality result:** 84/120 exact oracle passes (70.00%). This is a synthetic profile-extraction diagnostic, not a skill-proficiency evaluation.

## Accounting and configuration

The fixed denominator reconciles to 120 unique candidate examples: 3 Phase 8B attempts, 1 Phase 8F attempt, 2 Phase 8G attempts, 12 Phase 8I attempts and 102 Phase 8J attempts. The final 114 were each sent once; none of the six historical attempts was replayed. There are zero unattempted examples. The saved selection, receipt and journal IDs reconcile, all 114 intents have persisted receipts, all provider envelopes are readable, and the validation-prompt hashes match. Four Phase 8J final-answer files are absent because those responses returned no final answer; their provider envelopes and usage are retained.

The service configuration was `qwen3.8-27b`, Adaption Chat Completions, low reasoning, 8,192 max completion tokens, temperature 0, native JSON mode, no tools, no retries, 180-second timeout and `store=false`. Phase 8I exercised the planned citation-boundary cases. Phase 8J completed the remaining 102.

## Overall metrics

All request-level rates use all 120 planned examples; citation-required metrics use 984 expected citation slots. Emitted-citation metrics use 897 emitted citation objects. Failure categories overlap and must not be summed to derive failed rows.

| Metric | Result |
| --- | ---: |
| Attempted | 120/120 (100%) |
| Normal provider completion | 112/120 (93.33%) |
| Valid JSON | 111/120 (92.50%) |
| Schema valid | 109/120 (90.83%) |
| Exact oracle / full contract pass | 84/120 (70.00%) |
| Unattempted | 0/120 |
| Timeout / transport errors in new run | 0 / 0 |
| Required exact citations | 845/984 (85.87%) |
| Required quote correctness | 866/984 (88.01%) |
| Required pointer correctness | 889/984 (90.35%) |
| Required offset correctness | 869/984 (88.31%) |
| Emitted exact source spans | 845/897 (94.20%) |
| Emitted quotes occurring in cited source | 866/897 (96.54%) |
| Emitted pointers resolving | 895/897 (99.78%) |
| Emitted offsets in bounds | 882/897 (98.33%) |

There are 36 examples that did not pass the full contract. The main row-level failure-category counts (overlapping) are: oracle 27, quotation 21, unsupported/changed value 13, citation offset 13, request completion 8, JSON parsing 5, missing response 4, schema 2, citation pointer 1, contract structure/identity 1, missing/null/blank state 1 and required completeness 1. The complete per-example records are in [`execution_report.json`](execution_report.json).

Eight rows failed the evaluator's normal-completion requirement: three preserved Phase 8B failures and five Phase 8J responses ending at the token limit. Four of the Phase 8J token-limit responses used all 8,192 completion tokens for reasoning and returned no final answer; the fifth had a partial final response. They were not retried. All requests and their usage remain auditable in the phase-specific journals and receipts.

The evaluator mechanically flagged 17 changed/unsupported value claims among 926 emitted claims (1.84%), affecting 13/111 parseable rows (11.71%). This diagnostic is not exhaustive semantic hallucination detection. The synthetic oracle is programmatic, not human ground truth. No proficiency, claim-status or real-candidate assessment was performed. The hosted model was Qwen3.8-27B, not the Phase 6 adapter.

## Cost, tests and integrity

The uncached published-rate estimate for the 114 new requests is **0.56882931 Adaption credits**, below the authorized 2-credit estimated ceiling. Across all 120 rows, reported usage is 327,435 input and 469,058 output tokens, corresponding to an uncached list-rate estimate of **0.59909247 credits**. The account balance and actual credit debit were unavailable; these are estimates, not billing receipts, and no USD conversion is claimed. Current published Qwen3.8 prices are [0.039 input / 1.25 output credits per million tokens](https://docs.adaptionlabs.ai/inference-stacks/models/).

Offline regression tests passed: 14 focused Phase 8 tests and 112 frozen evaluator/probe tests, **126 total**. The system Python lacked `pytest` and the Adaption SDK; reruns in the existing project virtual environment passed. The frozen evaluator runner blocks network access. Independent revalidation found no mismatched prompt hashes, duplicate IDs, unmatched journal entries, bad raw-answer hashes, unreadable provider envelopes or changed protected inputs. The runner's Phase 8I/J integrity manifests record zero protected changes and zero unexpected additions.

The run is operationally complete, while output quality is not perfect. Preserve failed and incomplete outputs; do not retry or treat 84/120 as human-validated performance.
