import copy
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from skillproof.cli import main, write_cleaned
from skillproof.config import load_config
from skillproof.data.cleaning import clean_profile
from skillproof.data.evidence import claimed_skills, extract_evidence
from skillproof.data.loading import iter_records, load_profiles
from skillproof.data.profiling import profile_dataset
from skillproof.embeddings import EvidenceRetriever
from skillproof.evaluation import ReviewedLabel, classification_report, ndcg_at_k
from skillproof.labeling import GemmaLabeler, RuleLabeler
from skillproof.llm import OllamaClient
from skillproof.llm.ollama import _NoRedirect
from skillproof.ranking import SkillRanker
from skillproof.schemas import Assessment, Evidence, EvidenceLabel

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/candidates.jsonl"


class DataTests(unittest.TestCase):
    def test_fixture_and_nonmutating_cleaning(self):
        profile = next(load_profiles(FIXTURE))
        profile["skills"].append({"name": " Python "})
        profile["profile"]["summary"] = "  useful text  "
        before = copy.deepcopy(profile)
        cleaned = clean_profile(profile)
        self.assertEqual(profile, before)
        self.assertEqual(cleaned["profile"]["summary"], "useful text")
        self.assertEqual(claimed_skills(cleaned), ["Python", "SQL"])

    def test_invalid_lines_and_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.jsonl"
            path.write_bytes(b'\xef\xbb\xbf{"candidate_id":"x","skills":[]}\nsecret invalid\n[]\n\xff\n\n'
                             b'{"candidate_id":"y","skills":[],"value":NaN}\n')
            rows = list(iter_records(path))
            self.assertEqual(len(rows), 6)
            self.assertFalse(rows[0].errors)
            self.assertTrue(all(row.errors for row in rows[1:]))
            self.assertEqual(len(list(iter_records(path, 2))), 2)
            with self.assertRaisesRegex(ValueError, "line 2"):
                list(load_profiles(path))
            with self.assertRaises(ValueError):
                list(iter_records(path, 0))
            self.assertNotIn("secret", str(rows[1].errors))

    def test_profiling_is_aggregate_only(self):
        report = profile_dataset(FIXTURE)
        self.assertEqual(report["valid_records"], 2)
        self.assertNotIn("fictional-001", json.dumps(report))
        self.assertNotIn("Python", json.dumps(report))

    def test_duplicate_and_validation_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.jsonl"
            row = '{"candidate_id":"same","skills":[]}\n'
            path.write_text(row + row + '{"candidate_id":"bad","skills":[{}]}\n', encoding="utf-8")
            report = profile_dataset(path)
            self.assertEqual(report["duplicate_candidate_ids"], 1)
            self.assertEqual(report["invalid_records"], 1)

    def test_clean_export_is_exclusive_and_source_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "original.jsonl"
            original = FIXTURE.read_bytes() + b'bad row\n'
            source.write_bytes(original)
            target = root / "generated/clean.jsonl"
            report = write_cleaned(source, target, root / "generated")
            self.assertEqual((report["written_records"], report["rejected_records"]), (2, 1))
            self.assertEqual(source.read_bytes(), original)
            with self.assertRaises(FileExistsError):
                write_cleaned(source, target, root / "generated")
            with self.assertRaises(ValueError):
                write_cleaned(source, source, root)
            with self.assertRaises(ValueError):
                write_cleaned(source, root / "outside.jsonl", root / "generated")

    def test_extract_source_paths_and_ignore_metadata(self):
        profile = next(load_profiles(FIXTURE))
        profile["redrob_signals"] = {"secret": "do not include"}
        evidence = extract_evidence(profile, max_chars=40)
        self.assertTrue(any(e.source_path == "career_history[0].description" for e in evidence))
        self.assertTrue(all(len(e.text) <= 40 for e in evidence))
        self.assertEqual(len({e.evidence_id for e in evidence}), len(evidence))
        self.assertNotIn("do not include", str(evidence))

    def test_config_paths_relative_to_file(self):
        config = load_config(ROOT / "config.toml")
        self.assertEqual(Path(config["data"]["source"]), ROOT / "data/candidates.jsonl")

    def test_cli_fixture(self):
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            code = main(["--config", str(ROOT / "config.toml"), "assess", "--input", str(FIXTURE), "--skill", "Python"])
            result = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(result["validation_status"], "provisional")


class AssessmentTests(unittest.TestCase):
    def setUp(self):
        self.evidence = [Evidence("e1", "projects[0].description", "Used Python to build a parser.")]

    def test_rules_never_upgrade_mentions(self):
        assessment = RuleLabeler().assess("x", "Python", self.evidence)
        self.assertEqual(assessment.label, EvidenceLabel.MENTIONED)
        self.assertEqual(assessment.validation_status, "provisional")
        self.assertEqual(RuleLabeler().assess("x", "Java", self.evidence).label, EvidenceLabel.INSUFFICIENT)
        self.assertEqual(RuleLabeler().assess("x", "Rust", [], claimed=True).label, EvidenceLabel.MENTIONED)
        self.assertEqual(RuleLabeler().assess("x", "Py", self.evidence).label, EvidenceLabel.INSUFFICIENT)

    def test_schema_requires_citations(self):
        with self.assertRaises(ValueError):
            Assessment("x", "Python", EvidenceLabel.SUPPORTED, "Concrete use", (), "fake")

    def test_gemma_validates_ids_and_output(self):
        client = Mock(model="gemma3:4b")
        client.chat_json.return_value = {"label": "Supported", "explanation": "Applied to a parser.", "evidence_ids": ["e1"]}
        result = GemmaLabeler(client).assess("x", "Python", self.evidence)
        self.assertEqual(result.evidence[0], self.evidence[0])
        self.assertEqual(result.validation_status, "provisional")
        for ids in (["invented"], ["e1", "e1"], "e1", [], [42]):
            client.chat_json.return_value["evidence_ids"] = ids
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                GemmaLabeler(client).assess("x", "Python", self.evidence)

    def test_empty_evidence_skips_model(self):
        client = Mock()
        result = GemmaLabeler(client).assess("x", "Python", [], claimed=True)
        client.chat_json.assert_not_called()
        self.assertEqual(result.label, EvidenceLabel.MENTIONED)


class IntegrationContractTests(unittest.TestCase):
    def test_ollama_rejects_external_urls_and_models(self):
        for url in ("https://example.com", "http://192.168.1.2:11434", "http://localhost@evil.test", "http://localhost/path"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                OllamaClient(url)
        with self.assertRaises(ValueError):
            OllamaClient(model="other:cloud")
        with self.assertRaises(RuntimeError):
            _NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com")

    def test_ollama_request_and_malformed_response(self):
        client = OllamaClient("http://localhost:11434")
        client.opener = Mock()
        content = json.dumps({"done": True, "message": {"content": '{"label":"Mentioned"}'}}).encode()
        client.opener.open.return_value.__enter__ = Mock(return_value=io.BytesIO(content))
        client.opener.open.return_value.__exit__ = Mock(return_value=False)
        self.assertEqual(client.chat_json([], {})["label"], "Mentioned")
        request = client.opener.open.call_args.args[0]
        self.assertTrue(request.full_url.startswith("http://127.0.0.1:"))
        payload = json.loads(request.data)
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["model"], "gemma3:4b")
        client.opener.open.return_value.__enter__ = Mock(return_value=io.BytesIO(b'not json'))
        with self.assertRaises(RuntimeError):
            client.chat_json([], {})

    def test_local_embedding_contract_and_retrieval_order(self):
        constructor = Mock()
        constructor.return_value.encode.return_value = [[1.0, 0.0], [0.0, 1.0], [1.0, 0.0]]
        module = types.SimpleNamespace(SentenceTransformer=constructor)
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"sentence_transformers": module}):
            retriever = EvidenceRetriever(directory)
            evidence = [Evidence("a", "projects[0]", "Other"), Evidence("b", "projects[1]", "Python")]
            hits = retriever.retrieve("Python", evidence, top_k=1)
            self.assertEqual(hits[0].evidence.evidence_id, "b")
            self.assertTrue(constructor.call_args.kwargs["local_files_only"])
            self.assertFalse(constructor.call_args.kwargs["trust_remote_code"])
        with self.assertRaises(ValueError):
            EvidenceRetriever("")

    def test_ranking_groups_and_training_guard(self):
        ranker = SkillRanker()
        with self.assertRaises(ValueError):
            ranker.fit([[1], [2]], [0, 1], [2])
        with self.assertRaises(ValueError):
            ranker.fit([[1], [2]], [0, 1], [1], independently_validated=True)
        constructor = Mock()
        constructor.return_value.predict.return_value = [0.2, 0.8]
        with patch.dict(sys.modules, {"lightgbm": types.SimpleNamespace(LGBMRanker=constructor)}):
            ranker.fit([[1], [2]], [0, 1], [2], independently_validated=True)
            self.assertEqual(ranker.predict([[1], [2]]), [0.2, 0.8])
            self.assertEqual(constructor.return_value.fit.call_args.kwargs["group"], [2])
        with self.assertRaises(ValueError):
            ranker.predict([[1, 2]])


class EvaluationTests(unittest.TestCase):
    def test_known_classification_result_and_pair_alignment(self):
        prediction = RuleLabeler().assess("x", "Python", [], claimed=True)
        reference = ReviewedLabel("x", "Python", EvidenceLabel.MENTIONED, "fictional-reviewer", "test-fixture")
        report = classification_report([prediction], [reference])
        self.assertEqual(report["accuracy"], 1.0)
        self.assertEqual(report["macro_f1"], 0.25)  # Fixed four-label macro, absent labels score zero.
        with self.assertRaises(ValueError):
            classification_report([prediction], [prediction])
        with self.assertRaises(ValueError):
            classification_report([], [reference])
        with self.assertRaises(ValueError):
            classification_report([prediction, prediction], [reference, reference])

    def test_ndcg_known_ordering_and_guard(self):
        with self.assertRaises(ValueError):
            ndcg_at_k([3, 1], [0.9, 0.1])
        self.assertEqual(ndcg_at_k([3, 1], [0.9, 0.1], independently_validated=True), 1.0)
        self.assertLess(ndcg_at_k([3, 1], [0.1, 0.9], independently_validated=True), 1.0)
        self.assertEqual(ndcg_at_k([0, 0], [1, 2], independently_validated=True), 0.0)
        with self.assertRaises(ValueError):
            ndcg_at_k([1], [math.nan], independently_validated=True)


if __name__ == "__main__":
    unittest.main()
