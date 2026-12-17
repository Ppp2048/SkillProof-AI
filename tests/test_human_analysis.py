"""Offline Phase III-D calculations and immutable worksheet generation."""

import copy
import csv
import json
from pathlib import Path
import tempfile
import unittest

from test_dual_review import packet, response
from test_human_package import prepared_inputs
from test_pilot import review_row
from skillproof.data.human_package import BASELINE_RUNS, verified_sources
from skillproof.evaluation.human_review import (ADJUDICATION_FIELDS, WORKSHEET_FIELDS, ai_comparison,
    human_agreement, prediction_metrics, reviewer_report, validate_submission, write_adjudication, UNAVAILABLE)
from skillproof.labeling.dual_review import save_json
from skillproof.schemas.annotation import CSV_FIELDS
from scripts.analyze_human_reviews import run


def human(item=None, reviewer="reviewer_a"):
    item = item or packet()
    row = review_row(item)
    row.update(reviewer_id=reviewer, claim_status="claimed", evidence_category="mention_only",
               evidence_quotation="Python", source_path="skills[0].name", reviewer_confidence="medium",
               reviewer_rationale="Fictional fixture judgment.")
    return row


class HumanAnalysisTests(unittest.TestCase):
    def test_nominal_claim_agreement_and_undefined_kappa(self):
        a, b = [human()], [human(reviewer="reviewer_b")]
        result = human_agreement(a, b, "claim_status", ["claimed", "not_claimed", "unclear"])
        self.assertEqual(result["overall_agreement"], 1)
        self.assertIsNone(result["cohens_kappa"])
        b[0]["claim_status"] = "unclear"
        self.assertEqual(human_agreement(a,b,"claim_status",["claimed","not_claimed","unclear"])["overall_agreement"],0)

    def test_known_confusion_and_kappa(self):
        a = [dict(human(),pair_id=str(i),evidence_category=c) for i,c in enumerate(["mention_only","mention_only","supported","supported"])]
        b = [dict(human(),pair_id=str(i),evidence_category=c) for i,c in enumerate(["mention_only","supported","mention_only","supported"])]
        result=human_agreement(a,b,"evidence_category",["mention_only","supported"])
        self.assertEqual(result["overall_agreement"],.5);self.assertEqual(result["cohens_kappa"],0)
        self.assertEqual(result["reviewer_a_counts"],{"mention_only":2,"supported":2})
        self.assertEqual(result["row_proportions"]["mention_only"]["supported"],.5)

    def test_unavailable_predictions_and_false_positive_denominators(self):
        result=prediction_metrics(["mention_only","supported","strongly_demonstrated","abstain_insufficient_evidence"],
                                  ["supported",UNAVAILABLE,"strongly_demonstrated","supported"])
        self.assertEqual(result["accuracy"],.25)
        self.assertEqual(result["unavailable"],1)
        self.assertEqual(result["per_class"]["supported"]["false_positive_rate"],2/3)
        self.assertEqual(result["per_class"]["supported"]["fn"],1)
        self.assertEqual(result["confusion_rows_human_columns_ai"]["supported"][UNAVAILABLE],1)
        self.assertEqual(result["human_abstention_ai_predictions"],{"supported":1})

    def test_absent_class_macro_convention(self):
        result=prediction_metrics(["mention_only"],["mention_only"])
        self.assertEqual(result["macro_f1_four_classes"],.25)
        self.assertEqual(result["macro_f1_active_classes"],1)
        self.assertIsNone(result["per_class"]["supported"]["recall"])
        self.assertIsNone(result["per_class"]["supported"]["precision"])

    def test_invalid_agreement_not_usable_and_missing_not_abstention(self):
        refs=[dict(human(),pair_id=str(i)) for i in range(3)]
        ai=[{"pair_id":"0","status":"invalid","annotation":{"evidence_category":"mention_only"}},
            {"pair_id":"1","status":"inference_failed","annotation":None},
            {"pair_id":"2","status":"valid","annotation":{"evidence_category":"mention_only"}}]
        result=ai_comparison(list(reversed(ai)),refs)
        self.assertEqual(result["all_20_usable_predictions"]["accuracy"],1/3)
        self.assertEqual(result["all_20_emitted_categories_including_invalid"]["accuracy"],2/3)
        self.assertEqual(result["valid_only"]["denominator"],1)
        self.assertEqual(result["all_20_usable_predictions"]["abstentions"],0)
        self.assertEqual(len(result["excluded_from_valid_only"]),2)
        with self.assertRaises(ValueError):ai_comparison(ai+[ai[0]],refs)

    def test_abstention_disagreement_and_quote_correctness(self):
        a=human();b=human(reviewer="reviewer_b")
        b.update(evidence_category="abstain_insufficient_evidence",abstention_reason="unclear_attribution")
        result=reviewer_report({"reviewer_a":[a],"reviewer_b":[b]},[packet()])
        self.assertEqual(result["evidence_category"]["disagreements"],1)
        self.assertEqual(len(result["abstention_vs_substantive"]),1)
        self.assertFalse(result["abstention_vs_substantive"][0]["positive_other"])
        self.assertEqual(result["mechanical_correctness_agreement"]["quote_valid"]["overall_agreement"],1)

    def test_worksheet_all_rows_blank_decisions_and_exact_copies(self):
        a=[dict(human(),pair_id=str(i)) for i in range(20)]
        b=[dict(human(reviewer="reviewer_b"),pair_id=str(i)) for i in range(20)]
        b[8]["evidence_category"]="supported"
        original=copy.deepcopy((a,b))
        with tempfile.TemporaryDirectory() as temporary:
            file=Path(temporary)/"worksheet.csv"
            ids=write_adjudication(file,a,b)
            self.assertEqual(ids,["8"])
            with file.open(encoding="utf-8-sig",newline="") as handle:
                reader=csv.DictReader(handle);rows=list(reader);self.assertEqual(reader.fieldnames,list(WORKSHEET_FIELDS))
            self.assertEqual(len(rows),20);self.assertEqual(rows[0]["pair_id"],"8")
            self.assertTrue(all(r[k]=="" for r in rows for k in ADJUDICATION_FIELDS))
            self.assertEqual(rows[0]["reviewer_b_evidence_category"],"supported")
            self.assertEqual((a,b),original)
            with self.assertRaises(FileExistsError):write_adjudication(file,a,b)

    def test_preflight_rejects_bad_ids_reviewers_and_quotes_without_repair(self):
        packets=[dict(packet(),pair_id="p_"+f"{i:024x}") for i in range(20)]
        rows=[human(p) for p in packets]
        validate_submission(rows,packets,"reviewer_a")
        for field,value in [("pair_id","unknown"),("reviewer_id","reviewer_b"),("evidence_quotation","fabricated"),("outcome",None)]:
            changed=copy.deepcopy(rows);changed[0][field]=value;before=copy.deepcopy(changed)
            with self.assertRaises(ValueError):validate_submission(changed,packets,"reviewer_a")
            self.assertEqual(changed,before)

    def test_full_saved_analysis_protects_inputs_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);prepared_inputs(root)
            _,packets,raw,_=verified_sources(root)
            phase3c=root/"data/annotation/phase3c";phase3c.mkdir()
            (phase3c/"source_packets.jsonl").write_bytes(raw)
            for name in ("reviewer_a","reviewer_b"):
                (phase3c/name).mkdir()
                with (phase3c/name/"human_review.csv").open("w",encoding="utf-8-sig",newline="") as handle:
                    writer=csv.DictWriter(handle,fieldnames=CSV_FIELDS);writer.writeheader();writer.writerows(human(p,name) for p in packets)
            for phase,run_id in BASELINE_RUNS.items():
                saved=root/"data/annotation"/phase/"runs"/run_id
                (saved/"run.json").write_text(json.dumps({"run_id":run_id,"status":"completed"}),encoding="utf-8")
                for name in ("agent_a","agent_b"):
                    for p in packets:
                        directory=saved/name/p["pair_id"];directory.mkdir(parents=True)
                        annotation=dict(response(),candidate_id=p["candidate_pseudonym"],target_skill=p["claimed_skill"])
                        save_json(directory/"result.json",{"pair_id":p["pair_id"],"reviewer_id":name,"status":"valid","annotation":annotation})
            before={p:p.read_bytes() for p in (root/"data").rglob("*") if p.is_file()}
            run(root)
            self.assertEqual(before,{p:p.read_bytes() for p in before})
            self.assertTrue((root/"reports/phase3d/human_agreement_report.md").is_file())
            with self.assertRaises(FileExistsError):run(root)


if __name__=="__main__":unittest.main()
