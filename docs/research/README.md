# Research evidence and limitations

These are curated aggregate historical reports. Candidate records, raw provider responses, private human-review data, checkpoints and quarantined exports are not published. Linked references in archived reports to local receipts or generated artifacts are historical and may not resolve in this public checkout; the figures are retained as reported, not independently reproducible from the public subset.

- [Task A: fixed 120-case hosted evaluation](task_a_hosted_evaluation.md) — fictional profiles and a mechanical frozen oracle; 84/120 full passes.
- [Task B: 57-case uniform hosted evaluation](task_b_hosted_evaluation.md) and [aggregate metrics and confusion matrices](task_b_aggregate_metrics.json) — one human reviewer, imbalanced classes and no human abstention labels. The source records and predictions are not released.
- [Deterministic fictional dataset v1 report](deterministic_dataset_v1.md) and [dataset construction notes](dataset_methodology.md) — mechanically derived labels and structural split limits.
- [Task A recovery](task_a_recovery.md) — incomplete Gemma/GLM comparisons and format failures.
- [Task B quarantine](task_b_quarantine.md) — unresolved provenance, partial model review and no benchmark using that export.

Task A and Task B measure different things and must not be combined. An Adaption Task A LoRA training run reported 94% adapted and 6% base win rates internally. Its exact training base revision and supported inference route remain unresolved; these are not independently verified held-out improvement. No licensed model weights are included here.
