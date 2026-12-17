# Uniform Task B validation

**Complete.** 57/57 valid independent predictions from `qwen3.8-27b`.

| Protocol | Completion | Accuracy | Observed macro-F1 | Balanced accuracy |
| --- | ---: | ---: | ---: | ---: |
| Uniform Qwen | 57/57 | 87.72% | 82.35% | 84.40% |
| Earlier mixed Qwen | 57/57 | 85.96% | 74.76% | 78.84% |

Four-class macro-F1: 61.76%; kappa: 0.7289402173913042; strict JSON: 100.00%; non-abstention coverage: 94.74%. Full per-class metrics and confusion matrix are in `final_metrics.json`.

One human reviewer supplied the reference, which has no abstention labels. Class imbalance and shared narrative templates limit generalization. The Task B LoRA was not evaluated. The historical test subset was not accessed in this run.

Provider usage: {"prompt_tokens": 47728, "completion_tokens": 32004, "total_tokens": 79732}. Units for any reported cost and actual debit are not independently established; failed request usage may be unavailable.

The uniform run supports retaining Qwen 3.8 27B as the selected hosted baseline for this validation set: its observed-class macro-F1 is 82.35%, compared with 74.76% for the earlier mixed protocol. This is a descriptive comparison on the same small reference, not proof of a statistically significant improvement. All 57 requests succeeded on their first attempt. The provider returned token counts but no cost field in these responses; actual cost and credit debit are unverified.
