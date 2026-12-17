# Publication audit

This audit covers the 39,149 paths in the local `UNPUSHED_FILES.txt` inventory prepared before this curation. All 39,149 were present at classification time. The inventory is a point-in-time list, not a complete inventory of every file ever created. Counts below are mutually exclusive path-based triage, not assertions that every file in a candidate group is safe; potentially sensitive content was excluded unless explicitly reviewed. Some files span several themes and are assigned once by precedence.

| Triage group | Paths | Decision |
| --- | ---: | --- |
| A · Reusable code or test candidates | 0 | The existing public checkout already includes the reviewed application source and tests. Experimental generator code has additional local dependencies and was not repackaged without testing. |
| B · Historical reports and metrics | 118 | Publish a small set of reviewed, aggregate reports and aggregate Task B metrics; preserve positive and negative results. |
| C · Documentation candidates | 14 | Add original, curated methodology and index; do not publish drafts with private or unverifiable content. |
| D · Presentation asset candidates | 74 | Publish selected final videos, posters, editable diagram, storyboard, style guide and relevant notices. |
| E · Intermediate experiments and outputs | 1,191 | Excluded; raw experiment artifacts may contain prompts, outputs, private data or incomplete logs. |
| F · Private or provenance-sensitive material | 2,295 | Excluded pending row-level privacy and provenance review; this group is conservative and not every path is asserted to contain private data. Includes raw Invent exports. |
| G · Checkpoints, weights or model-related artifacts | 1,158 | Excluded pending exact base identity, redistribution rights and case-by-case review. Some paths are metadata rather than weights. |
| H · Dependencies, caches, QA frames and third-party tools | 34,299 | Excluded, including environments, `node_modules`, nested repositories, Python caches, QA-frame dumps and vendored tool checkouts. |
| I · Unclassified | 0 | The triage rules assigned all inventory paths to the groups above; ambiguity remains within those groups. |
| **Total** | **39,149** | No bulk staging or publication. |

## Explicit allowlist and evidence

The [release manifest](PUBLIC_RELEASE_MANIFEST.md) lists each selected file and its SHA-256. Content reviewed included the fictional visual source and quotation, the narrative reports, the Task B aggregate metrics, the storyboard, diagram, font notices and sampled animation contact sheets. The videos are conceptual fictional illustrations; the older visual's status is historical and the model scene is not a successful inference claim. Diagram source assets include locally embedded OFL fonts. The five included notice texts cover Instrument Sans and Lora (OFL), Anidoodle (Apache-2.0), Diagram Design (MIT) and Text-to-Lottie (MIT); their underlying tool repositories and dependencies are not included. These third-party notices do not grant a license to SkillProof AI. No new project license was added.

## Exclusions and unresolved issues

- The original candidate dataset, human-review records, case-level predictions, raw prompts and provider responses remain local. The second Invent export contains potentially identifiable resume-like text and has unresolved provenance. One such generated row was previously sent to Adaption during a halted audit; identity and origin were not established. No raw row is published.
- Task A and Task B adapters and all model weights remain excluded. A model name, tokenizer equality or provider-reported internal win rate does not identify the exact base weights or establish redistribution rights or matching-base improvement.
- The historical Task B metrics are aggregate-only; one reviewer supplied labels and no human abstention labels were present. The Task A dataset and benchmark are fictional/mechanical and share a finite grammar. Model-generated labels are not human ground truth. Gemma and GLM comparisons are incomplete.
- Historical research reports are preserved as aggregate documents, but their local raw-output, evaluation and dataset links may not resolve in the public repository. They are not independently reproducible from the curated subset alone.
- Prior near-duplicate film versions are retained only when they provide a different aspect ratio or distinct introduction versus methodology. Intermediate scenes, frame dumps, source bundles of third-party tools and local generated copies are excluded. The original portrait posters shared a basename; the introduction poster was copied under a distinct destination to avoid collision. The source SVG and PNG depict the same diagram intentionally as editable and rendered formats.

## Checks and size

All selected files were examined according to their role; videos were checked through their storyboards, sampled contact sheets and media metadata, not a claimed frame-by-frame or real-time viewing. The four selected MP4s have distinct hashes and are H.264; the portrait 30-second and 25-second durations were checked with ffprobe. The largest selected file is about 3.3 MB, well below GitHub's 100 MB hard file limit. The selected media is about 9.3 MB total. Pattern-based secret scans and explicit file-type/path checks cannot prove the absence of all private data; unexplained artifacts are excluded rather than treated as safe. No project files in the original workspace were removed, moved or overwritten.
