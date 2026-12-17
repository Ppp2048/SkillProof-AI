<div align="center">

# ✳ SkillProof AI
### See the evidence behind the skill.

Experimental talent intelligence for source-linked profile extraction and evidence assessment.

![Python](https://img.shields.io/badge/Python-3.11%2B-315e4c) ![Demo](https://img.shields.io/badge/demo-local%20%26%20fictional-8ba66b) ![Status](https://img.shields.io/badge/status-research%20prototype-d9bd79)

[Quick start](#installation) · [Try the demo](#usage) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Limitations](#limitations)
</div>

## Overview

Keyword matching can find a skill in a resume, but a mention alone does not establish how it was applied. SkillProof AI explores source-linked extraction and evidence assessment, keeping uncertainty visible.

The local reviewer demo uses fictional, pre-authored examples and performs no model inference. It rejects edited examples rather than presenting unverified results. The hosted-model interface is separate and experimental.

[Overview](#overview) · [Problem](#problem) · [Features](#features) · [Architecture](#architecture) · [Task A](#task-a--resume-intelligence) · [Task B](#task-b--evidence-assessment) · [Model and training](#model-and-training) · [Evaluation](#evaluation) · [Installation](#installation) · [Usage](#usage) · [API](#api) · [Project structure](#project-structure) · [Limitations](#limitations) · [Privacy](#privacy) · [Roadmap](#roadmap) · [Contributors and credits](#contributors-and-credits)

## Problem

Resumes mix self-reported claims with descriptions of work. Evidence can be incomplete, contradictory or unrelated to a particular skill. A responsible assessment should show what the source actually says, distinguish a mention from attributable application, and make uncertainty visible.

## Features

| Capability | What the local demo shows |
| --- | --- |
| **Task A · Resume intelligence** | Skills, work, education and certification records with exact quotations, source pointer and offsets. |
| **Task B · Evidence assessment** | Four fictional examples illustrate assessment categories and supporting source text. |
| **Source verification** | Every quotation is checked against its referenced input span. |
| **Safe failure** | Changed or unknown inputs are rejected, not silently scored. |

## Architecture

```mermaid
flowchart LR
    A[Fictional profile text] --> B[Task A: fixture extraction]
    B --> C[Verify quote, pointer and offsets]
    C --> D[Structured source-linked records]
    E[Fictional skill and evidence] --> F[Task B: fixture assessment]
    F --> G[Verify evidence span]
    G --> H[Category and explanation]
    I[Experimental hosted interface] -. separate research path .-> J[Model inference]
    J -. caller must verify source .-> C
```

The dotted path is experimental and is **not used by the local demo**. The hosted interface requires a caller-provided verifier for Task A. The local demo uses Python's standard library and binds only to `127.0.0.1`.

## Task A · Resume intelligence

The demo accepts its unchanged fictional profile and returns four sections. Each result includes an exact quotation, JSON pointer `/text`, and half-open character offsets `[start, end)` into the supplied text. Every span is checked. Unstated fields are not inferred. Edited profiles produce an error; arbitrary resume extraction requires a separately configured model and source verifier.

For example, “Built Python reports for a small inventory team.” is returned as a work record with its exact source span. A named skill is an extracted claim, not proof of proficiency.

## Task B · Evidence assessment

| Category | Interpretation | Fictional example |
| --- | --- | --- |
| `mention_only` | A skill is named without a meaningful attributable application. | “Skills: SQL.” |
| `supported` | A specific application is described. | “Built Python reports for an inventory team.” |
| `strongly_demonstrated` | A specific contribution has detail and a relevant outcome or distinct application. | A reporting pipeline with a stated 30% time reduction. |
| `abstain_insufficient_evidence` | The evidence is insufficient for a reliable assessment. | No information about Kubernetes. |

These are pre-authored demo fixtures, not real-world labels. Abstention concerns the available evidence; it is not a finding that someone lacks a skill. The demo is not a hiring recommendation.

## Model and training

An Adaption AutoScientist Task A experiment used **Qwen3.5-4B**, SFT with LoRA, 1,200 fictional training examples, three epochs, rank 16 and learning rate 0.00005. Adaption reported a 94% adapted-model win rate and 6% base-model win rate in its training evaluation. These provider-reported figures are **not independently verified held-out improvement**. The downloaded adapter's exact base revision and supported serving route remain unresolved.

## Evaluation

| Separate task | Historical hosted model | Reference result |
| --- | --- | --- |
| Task A | Qwen 3.8 27B | **84/120** exact contract passes, **70%** |
| Task B | Qwen 3.8 27B | **57 cases**, **87.72%** accuracy, **82.35%** observed-class macro-F1, **61.76%** four-class macro-F1, **84.40%** balanced accuracy, **0.72894** Cohen’s kappa |

Task A uses fictional validation data. Task B uses a small, imbalanced, single-reviewer reference with **no human abstention examples**. The two task results must not be combined. Gemma and GLM comparisons were incomplete. Quarantined Invent exports are not approved training datasets. No independent adapter-versus-matching-base improvement has been established.

## Installation

Python 3.11 or newer is required. Core demo and tests use the standard library.

```powershell
git clone https://github.com/Ppp2048/SkillProof-AI.git
cd SkillProof-AI
$env:PYTHONPATH = (Join-Path $PWD 'src')
```

On macOS or Linux use `export PYTHONPATH=src` instead. No API key, model download, separate frontend build or external service is needed for the demo. Experimental hosted inference is separate and requires the Adaption SDK and a key supplied through the environment; do not send real candidate data.

## Usage

Start the local backend, which also serves the frontend:

```powershell
python -m skillproof.demo_server
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Select a task, run an example and inspect its quotation and offsets. Press `Ctrl+C` to stop the server.

```powershell
python -m unittest discover -s tests -v
```

## API

The local demo exposes `GET /api/examples`, `POST /api/extract` with `{"text": "..."}`, and `POST /api/assess` with `{"example": "...", "skill": "...", "evidence": "..."}`. POST routes return HTTP 400 for changed or unsupported fixtures. They do not call a model. Offsets refer to Unicode code points in the original Python string.

## Project structure

```text
src/skillproof/       Core data, assessment and experimental inference modules
src/skillproof/web/   Local reviewer demo interface
tests/                Automated tests and fictional fixtures
docs/                 Research and annotation documentation
scripts/              Local data and evaluation utilities
```

Local research, candidate data, review records, checkpoints and quarantined provider exports are deliberately excluded from public release.

## Limitations

The demo is not a general-purpose parser, an employment decision system, or a validated measure of an individual’s competence. The research data is synthetic and structurally limited; the Task B reference is small and single-reviewed. Exact citation matching does not establish whether a statement is true. Models can produce invalid JSON, fabricated citations, unsupported conclusions and errors in missing-data handling.

## Privacy

The public demo examples are fictional and processed locally. Do not upload real candidate data, private reviews, API keys, unresolved synthetic exports or checkpoints to public repositories or external services. A historical provider-generated export included potentially identifiable resume-like content and remains quarantined pending provenance review.

## Roadmap

- **Completed:** local source-linked fixture walkthrough; historical hosted validation experiments.
- **Experimental:** Adaption SFT/LoRA and hosted inference interfaces.
- **Planned:** resolve adapter base identity and serving; run matched-base held-out evaluation; improve evidence verification and independent review; establish privacy and fairness procedures before real-world use.

## Contributors and credits

SkillProof AI is developed by the project contributors. Model training and hosted inference experiments used Adaption and Qwen models; provider metrics and model licenses must be verified for downstream release.

## Research and presentation

Read the [curated research index](docs/research/README.md) for dataset methodology, historical hosted evaluations, negative results and the unresolved provenance quarantine. The [presentation assets](docs/media/README.md) are conceptual fictional illustrations; they are not a recording of successful inference. See the [publication audit](PUBLICATION_AUDIT.md) and [release manifest](PUBLIC_RELEASE_MANIFEST.md) for scope and exclusions.
