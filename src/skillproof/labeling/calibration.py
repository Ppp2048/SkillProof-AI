"""Freeze designated IDs, run exactly 20 pairs, preserve Phase II and raw output."""

import csv
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import uuid

from skillproof.data.audit import file_identity
from skillproof.evaluation.agreement import compare_results
from skillproof.evaluation.reliability import reliability_metrics
from skillproof.llm import OllamaClient
from skillproof.schemas.annotation import validate_template
from .dual_review import run_reviewer, save_json, sha256_bytes


def hash_file(path):
    return sha256_bytes(Path(path).read_bytes())


def designated_ids(manifest):
    """Honor explicit IDs first; never fall back from a malformed designation."""
    if "calibration_pair_ids" in manifest:
        return manifest["calibration_pair_ids"]
    if "calibration" in manifest:
        return manifest["calibration"]["pair_ids"]
    marked = [m["pair_id"] for m in manifest["members"] if m.get("split") == "calibration"]
    return marked or None


def validate_ids(ids, members):
    if (not isinstance(ids, list) or len(ids) != 20 or any(not isinstance(i, str) for i in ids)
            or len(set(ids)) != 20 or not set(ids).issubset(members)):
        raise ValueError("Calibration requires exactly 20 unique, known pair IDs")


def freeze_selection(manifest_path, selection_path, workflow_path):
    manifest_path, selection_path = Path(manifest_path), Path(selection_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    members = {m["pair_id"] for m in manifest["members"]}
    manifest_hash = hash_file(manifest_path)
    explicit = designated_ids(manifest)
    if selection_path.exists():
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        if selection["manifest_sha256"] != manifest_hash:
            raise ValueError("Frozen selection belongs to a different manifest")
        validate_ids(selection["pair_ids"], members)
        if explicit is not None and selection["pair_ids"] != explicit:
            raise ValueError("Frozen selection conflicts with manifest designation")
        return selection
    if explicit is not None:
        ids, method = explicit, "explicit_manifest_calibration_ids"
    else:
        workflow = Path(workflow_path).read_text(encoding="utf-8")
        if "use the first 20 pair IDs in the\n   master CSV as a calibration batch" not in workflow:
            raise ValueError("No explicit manifest designation or recognized Phase II workflow; obtain designated IDs")
        master = manifest_path.parent / "phase2_pilot_template.csv"
        if hash_file(master) != manifest["artifact_sha256"][master.name]:
            raise ValueError("Master CSV differs from frozen Phase II artifact")
        with master.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if len({row["pair_id"] for row in rows}) != len(rows):
            raise ValueError("Master CSV contains duplicate IDs")
        ids = [row["pair_id"] for row in rows[:20]]
        method = "one_time_migration_of_explicit_Phase_II_workflow_designation"
    validate_ids(ids, members)
    selection = {"pair_ids": ids, "manifest_sha256": manifest_hash, "method": method,
                 "workflow_sha256": hash_file(workflow_path),
                 "master_csv_sha256": manifest["artifact_sha256"].get("phase2_pilot_template.csv"),
                 "note": "Stable IDs frozen without editing Phase II; subsequent execution never selects by row order."}
    selection_path.parent.mkdir(parents=True, exist_ok=True)
    save_json(selection_path, selection)
    return selection


def load_calibration_packets(manifest_path, selection):
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if hash_file(manifest_path) != selection["manifest_sha256"]:
        raise ValueError("Manifest changed after selection")
    validate_ids(selection["pair_ids"], {m["pair_id"] for m in manifest["members"]})
    source = manifest_path.parent / "phase2_pilot_template.jsonl"
    if hash_file(source) != manifest["artifact_sha256"][source.name]:
        raise ValueError("Source packets differ from Phase II template")
    packets = {}
    with source.open(encoding="utf-8") as handle:
        for line in handle:
            packet = json.loads(line)
            if packet["pair_id"] in packets:
                raise ValueError("Duplicate packet ID")
            validate_template(packet)
            packets[packet["pair_id"]] = packet
    if not set(selection["pair_ids"]).issubset(packets):
        raise ValueError("A designated source packet is missing")
    return [packets[pair_id] for pair_id in selection["pair_ids"]]


def protected_identities(root, manifest_path):
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    paths = [manifest_path, root / "docs/annotation_guidelines.md", root / "docs/annotation_workflow.md"]
    paths.extend(manifest_path.parent / p for p in manifest["artifact_sha256"])
    result = {str(p): file_identity(p) for p in paths}
    result[str(root / "data/candidates.jsonl")] = file_identity(root / "data/candidates.jsonl")
    if result[str(root / "data/candidates.jsonl")] != manifest["source_identity_after"]:
        raise ValueError("Original dataset identity differs from Phase II")
    return result


def verify_baseline(root, selection, packets, baseline_run_id):
    """Phase III-B can only reuse the completed Phase III-A selection and packets."""
    if not isinstance(baseline_run_id, str) or not baseline_run_id or any(
        c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in baseline_run_id
    ):
        raise ValueError("Invalid baseline run identifier")
    baseline = root / "data/annotation/phase3a/runs" / baseline_run_id
    saved_selection = json.loads((baseline / "selection.json").read_text(encoding="utf-8"))
    saved_packets = json.loads((baseline / "packets.json").read_text(encoding="utf-8"))
    if selection != saved_selection or packets != saved_packets:
        raise ValueError("Phase III-B must reuse the exact baseline selection and source packets")
    if json.loads((baseline / "run.json").read_text(encoding="utf-8"))["status"] != "completed":
        raise ValueError("Baseline run must have completed")
    return {str(p): file_identity(p) for folder in ("data/annotation/phase3a", "reports/phase3a_calibration")
            for p in (root / folder).rglob("*") if p.is_file()}


def render_comparison(path, comparison):
    def cell(value):
        return html.escape(str(value))

    sections = ["<!doctype html><meta charset='utf-8'><title>Local AI reviewer comparison</title>",
                "<style>body{font:16px system-ui;margin:2rem;max-width:1300px}table{width:100%;table-layout:fixed;border-collapse:collapse}td,th{border:1px solid #aaa;padding:10px;vertical-align:top;overflow-wrap:anywhere;white-space:pre-wrap}th:first-child{width:18%}.flags{background:#fff0d1;padding:12px}section{margin:3rem 0}</style>",
                "<h1>AI reviewer calibration</h1><p>Local candidate material. Keep private. Human corrections must be saved separately.</p>",
                "<p>" + cell(comparison["warning"]) + "</p>"]
    for case in comparison["cases"]:
        sections.extend(["<section><h2>" + cell(case["pair_id"]) + "</h2>",
                         "<p class='flags'>" + cell(", ".join(case["flags"]) or "No mechanical disagreement; semantic correctness remains unverified") + "</p>",
                         "<table><tr><th>Field</th><th>Agent A</th><th>Agent B</th></tr>"])
        for field in ("status", "validation", "annotation"):
            if field == "annotation":
                keys = sorted(set((case["agent_a"].get(field) or {})) | set((case["agent_b"].get(field) or {})))
                for key in keys:
                    sections.append("<tr><th>" + cell(key) + "</th>" + "".join(
                        "<td>" + cell((case[agent].get(field) or {}).get(key, "")) + "</td>" for agent in ("agent_a", "agent_b")) + "</tr>")
            else:
                sections.append("<tr><th>" + cell(field) + "</th>" + "".join(
                    "<td>" + cell(json.dumps(case[agent].get(field), ensure_ascii=False, indent=2)) + "</td>" for agent in ("agent_a", "agent_b")) + "</tr>")
        sections.append("</table></section>")
    with Path(path).open("x", encoding="utf-8") as handle:
        handle.write("\n".join(sections))


def run_calibration(root, config, *, backend_factory=OllamaClient, progress=None, run_id=None):
    root = Path(root).resolve()
    settings = config["annotation"]
    protocol = settings.get("protocol", "v1")
    if protocol not in {"v1", "citation-v2"}:
        raise ValueError("Unknown reviewer protocol")
    manifest_path = Path(settings["manifest_path"])
    before = protected_identities(root, manifest_path)
    if protocol == "citation-v2" and not Path(settings["selection_path"]).is_file():
        raise ValueError("Phase III-B requires the already frozen Phase III-A selection")
    selection = freeze_selection(manifest_path, settings["selection_path"], root / "docs/annotation_workflow.md")
    packets = load_calibration_packets(manifest_path, selection)
    if protocol == "citation-v2":
        before.update(verify_baseline(root, selection, packets, settings["baseline_run_id"]))
    phase = "phase3b" if protocol == "citation-v2" else "phase3a"
    run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8]
    if not run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in run_id):
        raise ValueError("Invalid run identifier")
    run_dir = root / f"data/annotation/{phase}/runs" / run_id
    report_dir = root / f"reports/{phase}_calibration" / run_id
    if run_dir.exists() or report_dir.exists():
        raise FileExistsError("Run directories already exist; refusing overwrite")
    run_dir.mkdir(parents=True)
    report_dir.mkdir(parents=True)
    (run_dir / "comparisons").mkdir()
    rubric = Path(settings["rubric_path"]).read_text(encoding="utf-8")
    save_json(run_dir / "selection.json", selection)
    save_json(run_dir / "packets.json", packets)
    save_json(run_dir / "config.json", config)
    (run_dir / "rubric.md").write_text(rubric, encoding="utf-8")
    backends, personas, model_info, preflight_errors = {}, {}, {}, {}
    for name in ("agent_a", "agent_b"):
        options = dict(config["ollama"])
        options.update({k: v for k, v in settings[name].items() if k not in {"reviewer_id", "persona_path"}})
        if settings[name]["reviewer_id"] != name:
            raise ValueError("Reviewer IDs must be agent_a and agent_b")
        personas[name] = Path(settings[name]["persona_path"]).read_text(encoding="utf-8")
        (run_dir / (name + "_persona.md")).write_text(personas[name], encoding="utf-8")
        backends[name] = backend_factory(**options)
        try:
            model_info[name] = backends[name].model_info()
        except Exception as exc:
            preflight_errors[name] = type(exc).__name__ + ": " + str(exc)
    provenance = {"run_id": run_id, "status": "running", "model_info": model_info,
                  "preflight_errors": preflight_errors, "source_identities_before": before,
                  "rubric_sha256": hash_file(settings["rubric_path"]), "prompt_version": settings["prompt_version"],
                  "selection_sha256": hash_file(settings["selection_path"]),
                  "implementation_sha256": {str(p.relative_to(root)): hash_file(p) for folder in
                                              ("src/skillproof/labeling", "src/skillproof/schemas", "src/skillproof/llm", "src/skillproof/evaluation")
                                              for p in (root / folder).glob("*.py")}}
    save_json(run_dir / "preflight.json", provenance)
    results = {"agent_a": [], "agent_b": []}
    for index, packet in enumerate(packets):
        # Alternate scheduling to reduce order/thermal confounds; no dialogue state.
        order = ("agent_a", "agent_b") if index % 2 == 0 else ("agent_b", "agent_a")
        for name in order:
            if preflight_errors:
                result = {"pair_id": packet["pair_id"], "reviewer_id": name, "status": "not_run_preflight_failed",
                          "annotation": None, "validation": None, "attempts": 0}
                directory = run_dir / name / packet["pair_id"]
                directory.mkdir(parents=True)
                save_json(directory / "result.json", result)
            else:
                if progress:
                    progress(f"Pair {index + 1}/20: {name}")
                result = run_reviewer(packet, backend=backends[name], reviewer_id=name, rubric=rubric,
                                      persona=personas[name], prompt_version=settings["prompt_version"],
                                      directory=run_dir / name / packet["pair_id"],
                                      protocol=protocol,
                                      max_attempts=settings["max_attempts"], retry_delay_seconds=settings["retry_delay_seconds"])
            results[name].append(result)
    comparison = compare_results(results["agent_a"], results["agent_b"], selection["pair_ids"])
    save_json(run_dir / "comparisons/comparison.json", comparison)
    render_comparison(run_dir / "comparisons/comparison.html", comparison)
    after = {path: file_identity(path) for path in before}
    provenance.update(status="blocked_preflight" if preflight_errors else "completed",
                      source_identities_after=after, protected_files_unchanged=before == after,
                      annotation_counts={name: len(rows) for name, rows in results.items()})
    save_json(run_dir / "run.json", provenance)
    summary = {key: value for key, value in comparison.items() if key != "cases"}
    summary.update(run_id=run_id, status=provenance["status"], protected_files_unchanged=before == after,
                   model_info=model_info, preflight_errors=preflight_errors,
                   comparison_file=str(run_dir / "comparisons/comparison.html"))
    if protocol == "citation-v2":
        summary["reliability"] = reliability_metrics(run_dir)
        summary["baseline_run_id"] = settings["baseline_run_id"]
    save_json(report_dir / "metrics.json", summary)
    with (report_dir / "report.md").open("x", encoding="utf-8") as handle:
        handle.write(f"# {phase} calibration report\n\n" + comparison["warning"] + "\n\n")
        handle.write(f"Run: `{run_id}`. Status: **{summary['status']}**. Exactly 20 designated pairs.\n\n")
        handle.write("Original dataset and Phase II protected files unchanged: **" + str(before == after) + "**.\n\n")
        handle.write("[Local side-by-side comparison](" + (run_dir / "comparisons/comparison.html").as_posix() + ")\n\n")
        handle.write("Detailed candidate text is kept in the ignored annotation directory. No consensus ground truth was generated.\n\n")
        handle.write("```json\n" + json.dumps(summary, indent=2, ensure_ascii=False) + "\n```\n")
    if before != after:
        raise RuntimeError("Protected input identity changed; inspect run provenance before using any result")
    return summary
