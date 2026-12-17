"""Offline regression tests with explicitly fictional packets, never training data."""

import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_dual_review import packet, response, fixture_root, FakeBackend
from skillproof.labeling.citation_review import FIELDS, catalog, expand_response, messages_for, response_schema
from skillproof.labeling.dual_review import run_reviewer
from skillproof.labeling.calibration import run_calibration
from skillproof.llm import OllamaClient
from skillproof.llm.ollama import strict_json
from skillproof.schemas.agent_annotation import validate_agent_response
from skillproof.evaluation.reliability import reliability_metrics
from scripts.compare_calibration_runs import compare_saved_runs, render_report, self_check_flags, write_private_checks


def selected(category="mention_only"):
    result = dict.fromkeys(FIELDS, "")
    sources = catalog(packet())
    result.update(primary_id=next(s["id"] for s in sources if s["role"] == "claim"),
                  target_skill_meaning="Python programming", skill_relevance="mention_or_exposure",
                  candidate_attribution="not_applicable", claim_status="claimed", evidence_category=category,
                  confidence="medium", evidence_basis="direct", rationale="Only a claim in this fictional judgment.")
    if category in {"supported", "strongly_demonstrated"}:
        result.update(primary_id=next(s["id"] for s in sources if s["path"] == "career_history[0].description"),
                      target_action="Built a Python validation tool", skill_relevance="target_application",
                      candidate_attribution="candidate", rationale="The candidate describes building the tool.")
    if category == "strongly_demonstrated":
        result["outcome"] = "Reduced manual checks by 30%"
    if category == "abstain_insufficient_evidence":
        result.update(abstention_reason="unclear_attribution", skill_relevance="ambiguous",
                      candidate_attribution="unclear", rationale="Attribution cannot be interpreted in this test.")
    return result


class SelectionContractTests(unittest.TestCase):
    def test_every_category_preserves_human_contract(self):
        for category in ("mention_only", "supported", "strongly_demonstrated", "abstain_insufficient_evidence"):
            with self.subTest(category=category):
                expanded, validation = expand_response(selected(category), packet())
                self.assertTrue(validation["valid"], validation)
                self.assertTrue(validate_agent_response(expanded, packet())["valid"])

    def test_non_abstention_reasons_not_silently_cleared(self):
        for category in ("mention_only", "supported", "strongly_demonstrated"):
            result = selected(category)
            result["abstention_reason"] = "scope_not_assessable"
            expanded, validation = expand_response(result, packet())
            self.assertFalse(validation["valid"])
            self.assertEqual(expanded["abstention_reason"], result["abstention_reason"])

    def test_abstention_reason_required_and_no_citation_allowed(self):
        result = selected("abstain_insufficient_evidence")
        result["primary_id"] = ""
        self.assertTrue(expand_response(result, packet())[1]["valid"])
        result["abstention_reason"] = ""
        self.assertFalse(expand_response(result, packet())[1]["valid"])

    def test_exact_unicode_source_without_normalization(self):
        item = packet()
        item["sources"][0]["text"] = "  Python’s\r\nexact — quotation.  "
        result = selected()
        result["primary_id"] = "s000"
        expanded, validation = expand_response(result, item)
        self.assertTrue(validation["valid"])
        self.assertEqual(expanded["exact_evidence_quote"], item["sources"][0]["text"])

    def test_unknown_ids_and_missing_fields_rejected(self):
        for key in ("primary_id", "secondary_id", "counterevidence_id"):
            result = selected(); result[key] = "invented.path"
            self.assertIsNone(expand_response(result, packet())[0])
        result = selected(); del result["outcome"]
        self.assertFalse(expand_response(result, packet())[1]["valid"])

    def test_existing_quote_validator_stays_strict(self):
        for changes in ({"source_path": "missing.path"}, {"source_path": ""},
                        {"exact_evidence_quote": " Python"}, {"secondary_source_path": "profile.summary"},
                        {"counterevidence_quote": "fictional"}):
            value = response(); value.update(changes)
            self.assertFalse(validate_agent_response(value, packet())["valid"])

    def test_strong_requires_outcome_or_distinct_application(self):
        result = selected("strongly_demonstrated"); result["outcome"] = ""
        self.assertFalse(expand_response(result, packet())[1]["valid"])
        result["secondary_id"] = result["primary_id"]
        self.assertFalse(expand_response(result, packet())[1]["valid"])

    def test_duplicate_narratives_do_not_establish_second_application(self):
        item = packet(); source = copy.deepcopy(next(s for s in item["sources"] if s["path"] == "career_history[0].description"))
        source["path"] = "career_history[1].description"; item["sources"].append(source)
        result = selected("strongly_demonstrated"); result["outcome"] = ""
        result["secondary_id"] = catalog(item)[-1]["id"]
        self.assertFalse(expand_response(result, item)[1]["valid"])

    def test_adjacent_skill_and_unclear_attribution_cannot_pass_positive(self):
        for key, value in (("skill_relevance", "adjacent_only"), ("skill_relevance", "mention_or_exposure"),
                           ("candidate_attribution", "other"), ("candidate_attribution", "unclear")):
            result = selected("supported"); result[key] = value
            self.assertFalse(expand_response(result, packet())[1]["valid"])

    def test_self_declared_relevance_is_not_semantic_verification(self):
        _, validation = expand_response(selected("supported"), packet())
        self.assertTrue(validation["semantic_review_required"])
        self.assertFalse(validation["self_checks_verified_by_human"])

    def test_no_required_literal_skill_match(self):
        item = packet()
        for source in item["sources"]:
            if source["role"] == "narrative": source["text"] = "I wrote list comprehensions to validate rows."
        result = selected("supported"); result["evidence_basis"] = "inference"
        self.assertTrue(expand_response(result, item)[1]["valid"])

    def test_reproducible_and_isolated_messages(self):
        item = packet(); original = copy.deepcopy(item)
        a = messages_for(item, "shared", "auditor"); b = messages_for(item, "shared", "practical")
        self.assertEqual(a[1], b[1]); self.assertNotEqual(a[0], b[0])
        self.assertEqual(a, messages_for(item, "shared", "auditor"))
        self.assertEqual(response_schema(item), response_schema(item)); self.assertEqual(item, original)


class ArchiveAndRetryTests(unittest.TestCase):
    def test_self_check_screen_is_explicit_and_not_accuracy(self):
        value = selected(); value.update(target_action="mention_only", skill_relevance="target_application",
                                         target_skill_meaning="identify what the target skill actually means")
        self.assertEqual(len(self_check_flags({"generated_response": value})), 3)
        self.assertEqual(self_check_flags({"annotation": response()}), [])

    def test_reliability_counts_failures_separately_from_abstentions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "agent_a/p_test"; target.mkdir(parents=True)
            (target / "result.json").write_text(json.dumps({"status": "invalid", "annotation": {
                "evidence_category": "supported", "abstention_reason": "scope_not_assessable"},
                "validation": {"errors": ["Abstention reason must be blank for other categories"],
                               "citations": [{"kind": "primary", "quote_valid": False, "path_valid": True}]}}))
            (target / "attempt_01.json").write_text(json.dumps({"error": "ValueError", "envelope": {
                "done_reason": "length", "eval_count": 1024, "prompt_eval_count": 4000}, "elapsed_seconds": 12}))
            metrics = reliability_metrics(root)
            self.assertEqual(metrics["conditional_field_violations"], 1)
            self.assertEqual(metrics["abstention_reason_counts"], {})
            self.assertEqual(metrics["truncated_attempts"], 1)
            self.assertEqual(metrics["citations_by_kind"]["primary"]["invalid_quotes"], 1)
            self.assertEqual(metrics["citations_by_kind"]["primary"]["invalid_paths"], 0)

    def test_raw_saved_before_parser_even_for_duplicate_and_truncated_json(self):
        for raw in (b'broken', b'{"done":true,"done":false}',
                    b'{"done":true,"done_reason":"length","message":{"content":"{}"}}',
                    b'{"done":true,"message":{"content":"{\\"x\\":1,\\"x\\":2}"}}'):
            client = OllamaClient(); client.opener = Mock()
            client.opener.open.return_value.__enter__ = Mock(return_value=io.BytesIO(raw))
            client.opener.open.return_value.__exit__ = Mock(return_value=False)
            archived, requests = [], []
            def parse(text):
                self.assertEqual(archived, [raw]); return strict_json(text)
            with patch("skillproof.llm.ollama.strict_json", side_effect=parse):
                capture = client.chat_capture([], {}, raw_sink=archived.append, request_sink=requests.append)
            self.assertIsNotNone(capture["error"])
            self.assertEqual(json.loads(requests[0])["options"]["seed"], 42)

    def test_technical_retry_identical_and_invalid_not_retried(self):
        for invalid in (False, True):
            backend = FakeBackend(); calls = []
            result = selected()
            if invalid: result["abstention_reason"] = "unusable_source"
            def capture(messages, schema, *, raw_sink, request_sink):
                calls.append(copy.deepcopy(messages)); request_sink(json.dumps(messages).encode())
                if not invalid and len(calls) == 1: raise TimeoutError()
                raw_sink(json.dumps(result).encode())
                return {"error": None, "parsed": result, "raw_response": json.dumps(result)}
            backend.chat_capture = capture
            with tempfile.TemporaryDirectory() as temporary:
                target = Path(temporary) / "review"
                saved = run_reviewer(packet(), backend=backend, reviewer_id="agent_a", rubric="r", persona="p",
                                     prompt_version="dual-review-v2", directory=target, retry_delay_seconds=0, protocol="citation-v2")
                self.assertEqual(saved["status"], "invalid" if invalid else "valid")
                self.assertEqual(len(calls), 1 if invalid else 2)
                self.assertEqual(saved["generated_response"], result)
                self.assertTrue((target / f"attempt_{len(calls):02d}.response.bin").exists())
                if not invalid: self.assertEqual(calls[0], calls[1])

    def test_exact_baseline_reuse_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); config, _, _ = fixture_root(root)
            run_calibration(root, config, backend_factory=FakeBackend, run_id="baseline")
            previous = {p: p.read_bytes() for folder in (root / "data/annotation/phase3a", root / "reports/phase3a_calibration")
                        for p in folder.rglob("*") if p.is_file()}
            config["annotation"].update(protocol="citation-v2", baseline_run_id="baseline", prompt_version="v2")
            backend = FakeBackend()
            def capture(messages, schema, *, raw_sink, request_sink):
                value = selected(); request_sink(b"test"); raw_sink(json.dumps(value).encode())
                return {"error": None, "parsed": value, "raw_response": json.dumps(value)}
            backend.chat_capture = capture
            summary = run_calibration(root, config, backend_factory=lambda **kw: backend, run_id="new")
            self.assertEqual(summary["assigned_pairs"], 20)
            self.assertEqual(summary["reliability"]["assessment_statuses"], {"valid": 40})
            self.assertEqual(previous, {p: p.read_bytes() for p in previous})
            comparison = compare_saved_runs(root / "data/annotation/phase3a/runs/baseline", root / "data/annotation/phase3b/runs/new")
            self.assertTrue(comparison["exact_same_20_ids_and_packets"])
            self.assertEqual(comparison["phase3b"]["common_jointly_valid_pair_agreement"]["pairs"], 20)
            self.assertIn("not evidence that the model understands", render_report(comparison))
            write_private_checks(root / "data/annotation/phase3b/runs/new")
            self.assertTrue((root / "data/annotation/phase3b/runs/new/comparisons/self_checks.html").is_file())
            with self.assertRaises(FileExistsError): run_calibration(root, config, backend_factory=FakeBackend, run_id="new")
            frozen = Path(config["annotation"]["selection_path"])
            value = json.loads(frozen.read_text()); value["pair_ids"].reverse(); frozen.write_text(json.dumps(value))
            with self.assertRaises(ValueError): run_calibration(root, config, backend_factory=FakeBackend, run_id="changed")


if __name__ == "__main__":
    unittest.main()
