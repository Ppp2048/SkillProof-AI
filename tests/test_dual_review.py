"""Offline dual-review contracts. No real candidate labels or Ollama required."""

import copy
import csv
from datetime import date
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.audit import file_identity
from skillproof.data.pilot import export_record, pair_candidates
from skillproof.evaluation.agreement import agreement, compare_results
from skillproof.labeling.calibration import freeze_selection, hash_file, load_calibration_packets, run_calibration, render_comparison
from skillproof.labeling.dual_review import messages_for, run_reviewer, save_json
from skillproof.llm import OllamaClient
from skillproof.llm.ollama import strict_json
from skillproof.schemas.agent_annotation import MODEL_FIELDS, validate_agent_response


def packet():
    record = json.loads((Path(__file__).parent / "fixtures/candidates.jsonl").read_text().splitlines()[0])
    pair = next(pair_candidates(record, 1, {"python": 2, "sql": 1}, 42, date(2026, 11, 30), {}))
    return export_record(record, pair, b"x" * 32)


def response():
    result = dict.fromkeys(MODEL_FIELDS, "")
    result.update(claim_status="claimed", evidence_category="mention_only", exact_evidence_quote="Python",
                  source_path="skills[0].name", confidence="medium", rationale="Claim only under this fixture judgment.",
                  evidence_basis="direct")
    return result


class FakeBackend:
    def __init__(self, **options):
        self.model = options.get("model", "gemma3:4b")
        self.calls = []

    def model_info(self):
        return {"ollama_version": "test", "model": {"name": self.model, "digest": "test-digest"}}

    def chat_capture(self, messages, schema):
        self.calls.append(copy.deepcopy(messages))
        return {"error": None, "parsed": response(), "raw_response": json.dumps(response())}


def fixture_root(root, explicit=True):
    annotation = root / "data/annotation"
    annotation.mkdir(parents=True)
    (root / "docs").mkdir()
    source = root / "data/candidates.jsonl"
    source.write_bytes((Path(__file__).parent / "fixtures/candidates.jsonl").read_bytes())
    workflow = root / "docs/annotation_workflow.md"
    workflow.write_text("use the first 20 pair IDs in the\n   master CSV as a calibration batch", encoding="utf-8")
    rubric = root / "docs/annotation_guidelines.md"
    rubric.write_text("test shared rubric", encoding="utf-8")
    for name in ("agent_a", "agent_b"):
        (root / f"{name}.md").write_text(name, encoding="utf-8")
    records = []
    for index in range(21):
        value = packet()
        value["pair_id"] = "p_" + f"{index:024x}"
        records.append(value)
    master = annotation / "phase2_pilot_template.csv"
    with master.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=["pair_id"])
        writer.writeheader()
        writer.writerows({"pair_id": row["pair_id"]} for row in records)
    packets = annotation / "phase2_pilot_template.jsonl"
    packets.write_text("\n".join(json.dumps(row) for row in reversed(records)) + "\n", encoding="utf-8")
    manifest = {"members": [{"pair_id": r["pair_id"]} for r in records],
                "source_identity_after": file_identity(source),
                "artifact_sha256": {p.name: hash_file(p) for p in (master, packets)}}
    if explicit:
        manifest["calibration_pair_ids"] = [r["pair_id"] for r in records[1:]]
    manifest_path = annotation / "phase2_sampling_manifest.json"
    save_json(manifest_path, manifest)
    settings = {"manifest_path": str(manifest_path), "selection_path": str(annotation / "phase3a/selection.json"),
                "rubric_path": str(rubric), "prompt_version": "test-v1", "max_attempts": 2, "retry_delay_seconds": 0}
    for name in ("agent_a", "agent_b"):
        settings[name] = {"reviewer_id": name, "persona_path": str(root / f"{name}.md"), "model": "gemma3:4b"}
    return {"ollama": {}, "annotation": settings}, manifest, records


class AnnotationIntegrityTests(unittest.TestCase):
    def test_valid_and_bad_quotes_and_paths(self):
        self.assertTrue(validate_agent_response(response(), packet())["valid"])
        changed = response()
        changed["exact_evidence_quote"] = "Invented skill evidence"
        check = validate_agent_response(changed, packet())
        self.assertFalse(check["valid"])
        self.assertFalse(check["citations"][0]["quote_valid"])
        self.assertTrue(check["citations"][0]["path_valid"])
        changed["source_path"] = "invented.path"
        self.assertFalse(validate_agent_response(changed, packet())["citations"][0]["path_valid"])

    def test_strict_schema_types_and_abstention(self):
        for malformed in ([], {"label": "supported"}, {**response(), "confidence": 0.9}):
            self.assertFalse(validate_agent_response(malformed, packet())["valid"])
        abstain = response()
        abstain.update(evidence_category="abstain_insufficient_evidence", exact_evidence_quote="", source_path="",
                       evidence_basis="none", abstention_reason="ambiguous_skill")
        self.assertTrue(validate_agent_response(abstain, packet())["valid"])
        abstain["abstention_reason"] = ""
        self.assertFalse(validate_agent_response(abstain, packet())["valid"])

    def test_counterevidence_citations_are_checked(self):
        result = response()
        result.update(counterevidence="A caveat", counterevidence_quote="invented", counterevidence_source_path="profile.summary")
        self.assertFalse(validate_agent_response(result, packet())["valid"])

    def test_inference_and_positive_require_explanation(self):
        result = response()
        result["evidence_basis"] = "inference"
        self.assertFalse(validate_agent_response(result, packet())["valid"])
        result["inference_explanation"] = "Explicitly inferential link, not verification."
        self.assertTrue(validate_agent_response(result, packet())["valid"])


class ReviewerIsolationTests(unittest.TestCase):
    def test_isolated_identical_inputs_and_reproducible_prompts(self):
        item = packet()
        before = copy.deepcopy(item)
        a, b = FakeBackend(), FakeBackend()
        with tempfile.TemporaryDirectory() as directory:
            args = dict(packet=item, rubric="SHARED", prompt_version="v1", max_attempts=1)
            left = run_reviewer(**args, backend=a, reviewer_id="agent_a", persona="AUDITOR", directory=Path(directory) / "a")
            right = run_reviewer(**args, backend=b, reviewer_id="agent_b", persona="ASSESSOR", directory=Path(directory) / "b")
            self.assertEqual(left["input_sha256"], right["input_sha256"])
            self.assertEqual(a.calls[0][1], b.calls[0][1])
            self.assertNotEqual(a.calls[0][0], b.calls[0][0])
            self.assertNotIn(response()["rationale"], json.dumps(b.calls))
            self.assertEqual(a.calls[0], messages_for(item, "SHARED", "AUDITOR"))
            self.assertEqual(item, before)

    def test_transport_retry_retains_attempts_and_no_response_feedback(self):
        backend = FakeBackend()
        backend.chat_capture = Mock(side_effect=[TimeoutError(), {"error": None, "parsed": response(), "raw_response": "ok"}])
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "review"
            result = run_reviewer(packet(), backend=backend, reviewer_id="agent_a", rubric="r", persona="p",
                                  prompt_version="v1", directory=target, retry_delay_seconds=0)
            self.assertEqual(result["status"], "valid")
            self.assertEqual(result["attempts"], 2)
            self.assertEqual(backend.chat_capture.call_args_list[0], backend.chat_capture.call_args_list[1])
            self.assertEqual(json.loads((target / "attempt_01.json").read_text())["error"], "TimeoutError")

    def test_invalid_evidence_not_repaired_or_retried(self):
        backend = FakeBackend()
        bad = response()
        bad["exact_evidence_quote"] = "not in source"
        backend.chat_capture = Mock(return_value={"error": None, "parsed": bad, "raw_response": "raw bad quote"})
        with tempfile.TemporaryDirectory() as directory:
            result = run_reviewer(packet(), backend=backend, reviewer_id="agent_a", rubric="r", persona="p",
                                  prompt_version="v1", directory=Path(directory) / "review")
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(result["annotation"]["exact_evidence_quote"], "not in source")
        self.assertEqual(backend.chat_capture.call_count, 1)

    def test_failure_is_not_abstention_and_output_is_exclusive(self):
        backend = FakeBackend()
        backend.chat_capture = Mock(return_value={"error": "ValueError", "parsed": None, "raw_response": "broken"})
        with tempfile.TemporaryDirectory() as directory:
            args = dict(packet=packet(), backend=backend, reviewer_id="agent_a", rubric="r", persona="p",
                        prompt_version="v1", directory=Path(directory) / "review", retry_delay_seconds=0)
            result = run_reviewer(**args)
            self.assertEqual(result["status"], "inference_failed")
            self.assertIsNone(result["annotation"])
            with self.assertRaises(FileExistsError):
                run_reviewer(**args)


class CalibrationSelectionTests(unittest.TestCase):
    def test_explicit_ids_win_and_packet_order_is_irrelevant(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, manifest, records = fixture_root(root)
            options = config["annotation"]
            frozen = freeze_selection(options["manifest_path"], options["selection_path"], root / "docs/annotation_workflow.md")
            self.assertEqual(frozen["pair_ids"], manifest["calibration_pair_ids"])
            self.assertNotEqual(frozen["pair_ids"][0], records[0]["pair_id"])
            packets = load_calibration_packets(options["manifest_path"], frozen)
            self.assertEqual([r["pair_id"] for r in packets], frozen["pair_ids"])

    def test_documented_designation_migrated_once_without_mutating_phase2(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, _, records = fixture_root(root, explicit=False)
            options = config["annotation"]
            before = Path(options["manifest_path"]).read_bytes()
            frozen = freeze_selection(options["manifest_path"], options["selection_path"], root / "docs/annotation_workflow.md")
            self.assertEqual(frozen["pair_ids"], [r["pair_id"] for r in records[:20]])
            self.assertEqual(Path(options["manifest_path"]).read_bytes(), before)
            self.assertEqual(frozen, freeze_selection(options["manifest_path"], options["selection_path"], root / "docs/annotation_workflow.md"))

    def test_rejects_unknown_duplicate_and_oversized_designations(self):
        for change in (lambda ids: ids + ["extra"], lambda ids: ["unknown"] + ids[1:], lambda ids: [ids[0]] * 20, lambda ids: []):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, manifest, _ = fixture_root(root)
                manifest["calibration_pair_ids"] = change(manifest["calibration_pair_ids"])
                Path(config["annotation"]["manifest_path"]).write_text(json.dumps(manifest))
                with self.assertRaises(ValueError):
                    freeze_selection(config["annotation"]["manifest_path"], config["annotation"]["selection_path"], root / "docs/annotation_workflow.md")

    def test_no_designation_no_arbitrary_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, _, _ = fixture_root(root, explicit=False)
            (root / "docs/annotation_workflow.md").write_text("No selection specified")
            with self.assertRaises(ValueError):
                freeze_selection(config["annotation"]["manifest_path"], config["annotation"]["selection_path"], root / "docs/annotation_workflow.md")

    def test_end_to_end_20_pair_guard_and_protected_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, _, _ = fixture_root(root)
            before = {p: file_identity(p) for p in (root / "data/annotation").glob("*") if p.is_file()}
            result = run_calibration(root, config, backend_factory=FakeBackend, run_id="test_run")
            self.assertEqual(result["assigned_pairs"], 20)
            self.assertEqual(result["valid_paired_agreement"]["pairs"], 20)
            self.assertTrue(result["protected_files_unchanged"])
            self.assertEqual(before, {p: file_identity(p) for p in before})
            with self.assertRaises(FileExistsError):
                run_calibration(root, config, backend_factory=FakeBackend, run_id="test_run")

    def test_changed_packet_and_manifest_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, _, _ = fixture_root(root)
            options = config["annotation"]
            frozen = freeze_selection(options["manifest_path"], options["selection_path"], root / "docs/annotation_workflow.md")
            source = root / "data/annotation/phase2_pilot_template.jsonl"
            source.write_text(source.read_text() + "\n")
            with self.assertRaises(ValueError):
                load_calibration_packets(options["manifest_path"], frozen)
            manifest = Path(options["manifest_path"])
            manifest.write_text(manifest.read_text() + "\n")
            with self.assertRaises(ValueError):
                freeze_selection(manifest, options["selection_path"], root / "docs/annotation_workflow.md")

    def test_preflight_failure_emits_blocked_report_without_calls(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, _, _ = fixture_root(root)
            backend = FakeBackend()
            backend.model_info = Mock(side_effect=ConnectionError("local service unavailable"))
            backend.chat_capture = Mock()
            summary = run_calibration(root, config, backend_factory=lambda **kwargs: backend, run_id="blocked")
            self.assertEqual(summary["status"], "blocked_preflight")
            self.assertEqual(summary["valid_paired_agreement"]["pairs"], 0)
            backend.chat_capture.assert_not_called()


class AgreementTests(unittest.TestCase):
    def test_known_kappa_and_absent_categories(self):
        result = agreement([("mention_only", "mention_only"), ("mention_only", "supported"),
                            ("supported", "mention_only"), ("supported", "supported")])
        self.assertEqual(result["overall_agreement"], 0.5)
        self.assertEqual(result["cohens_kappa"], 0.0)
        self.assertIsNone(result["per_category_positive_agreement"]["strongly_demonstrated"])
        self.assertIsNone(agreement([])["cohens_kappa"])
        self.assertIsNone(agreement([("mention_only", "mention_only")])["cohens_kappa"])

    def test_invalid_consensus_not_counted_as_valid_agreement(self):
        def result(name):
            return {"pair_id": "p", "reviewer_id": name, "status": "invalid", "annotation": response(),
                    "validation": {"flags": ["invalid_assessment"], "citations": [{"quote_valid": False, "path_valid": True}]}}
        comparison = compare_results([result("agent_a")], [result("agent_b")], ["p"])
        self.assertEqual(comparison["valid_paired_agreement"]["pairs"], 0)
        self.assertEqual(comparison["emitted_category_agreement_including_invalid"]["pairs"], 1)
        self.assertIn("agreement_with_invalid_assessment", comparison["cases"][0]["flags"])
        self.assertEqual(comparison["reviewers"]["agent_a"]["quote_validity"], 0)

    def test_comparison_html_escapes_untrusted_output(self):
        left = {"pair_id": "p", "reviewer_id": "agent_a", "status": "valid", "annotation": response(), "validation": {"flags": [], "citations": []}}
        left["annotation"]["rationale"] = "<script>alert(1)</script>"
        right = {**left, "reviewer_id": "agent_b"}
        comparison = compare_results([left], [right], ["p"])
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "comparison.html"
            render_comparison(target, comparison)
            rendered = target.read_text(encoding="utf-8")
            self.assertNotIn("<script>", rendered)
            self.assertIn("&lt;script&gt;", rendered)


class TransportCaptureTests(unittest.TestCase):
    def test_strict_json_rejects_duplicate_keys_and_overflow(self):
        for value in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":1e999}'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                strict_json(value)

    def test_malformed_and_truncated_raw_output_preserved(self):
        for raw in (b"not JSON", b'{"done":true,"message":{"content":"not JSON"}}',
                    b'{"done":true,"done_reason":"length","message":{"content":"{}"}}'):
            client = OllamaClient()
            client.opener = Mock()
            client.opener.open.return_value.__enter__ = Mock(return_value=io.BytesIO(raw))
            client.opener.open.return_value.__exit__ = Mock(return_value=False)
            capture = client.chat_capture([], {})
            self.assertIsNotNone(capture["error"])
            self.assertEqual(capture["raw_response"], raw.decode())

    def test_configurable_local_settings_and_no_cloud(self):
        client = OllamaClient(model="another-local:small", temperature=0.2, seed=12, num_ctx=8192)
        self.assertEqual(client.options["seed"], 12)
        self.assertEqual(client.options["temperature"], 0.2)
        with self.assertRaises(ValueError):
            OllamaClient(model="cloud-model:latest")


if __name__ == "__main__":
    unittest.main()
