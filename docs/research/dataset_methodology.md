# Fictional dataset construction and boundaries

The frozen CPI contract describes skill-to-source lookup and extraction of work, education and certification records with source pointers, exact quotes and offsets. Phase 4 generated fictional profiles and derived the expected answers mechanically, with the unchanged local schema and oracle used for validation. These are programmatic references, not human annotations or proof about real people.

The original v1 dataset comprised 960 training, 120 validation and 120 test examples. The later Adaption training extension added 240 training cases, yielding 1,200 training, 120 validation and 120 test examples (1,440 total). The extension's report records 1,440 schema and oracle passes and 11,894 citation checks; the frozen validation and test bytes remained unchanged. These are historical local checks; the data and generator are not included in this curated public release.

Splits were grouped by profile IDs and conservative structural/template families. The generator report records zero cross-split overlaps for the checked keys. All splits share a finite generating grammar and validation measures held-out structural combinations, not natural-language or population generalization. Verification of a source quotation does not prove the source's real-world truth or a candidate's proficiency.

Task B's historical reference uses a separate single-human-review set. Human labels, prompts and individual predictions remain private. Invent-generated labels and model reviews are not human reference labels; exports with unresolved provenance remain quarantined.
