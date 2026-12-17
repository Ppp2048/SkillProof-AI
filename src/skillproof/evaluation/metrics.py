"""Metrics are meaningful only with independent judgments and leakage-free splits."""

from dataclasses import dataclass
import math

from skillproof.schemas import Assessment, EvidenceLabel


@dataclass(frozen=True)
class ReviewedLabel:
    candidate_id: str
    skill: str
    label: EvidenceLabel
    reviewer_id: str
    review_reference: str

    def __post_init__(self):
        if not isinstance(self.label, EvidenceLabel) or not all(
            isinstance(v, str) and v.strip() for v in
            (self.candidate_id, self.skill, self.reviewer_id, self.review_reference)
        ):
            raise ValueError("Reviewed labels require an identity, valid label and independent review provenance")


def classification_report(predictions: list[Assessment], references: list[ReviewedLabel]) -> dict:
    if not references or any(not isinstance(ref, ReviewedLabel) for ref in references):
        raise ValueError("Independent ReviewedLabel references are required")

    def indexed(rows):
        mapping = {(r.candidate_id, r.skill.strip().casefold()): r.label for r in rows}
        if len(mapping) != len(rows):
            raise ValueError("Duplicate candidate/skill evaluation keys")
        return mapping

    pred, gold = indexed(predictions), indexed(references)
    if pred.keys() != gold.keys():
        raise ValueError("Predictions and references must cover exactly the same candidate/skill pairs")
    labels = list(EvidenceLabel)
    confusion = {actual.value: {guess.value: 0 for guess in labels} for actual in labels}
    for key, actual in gold.items():
        confusion[actual.value][pred[key].value] += 1
    per_label = {}
    for label in labels:
        tp = confusion[label.value][label.value]
        support = sum(confusion[label.value].values())
        predicted = sum(row[label.value] for row in confusion.values())
        precision = tp / predicted if predicted else 0.0
        recall = tp / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_label[label.value] = dict(precision=precision, recall=recall, f1=f1, support=support)
    return {"count": len(gold), "accuracy": sum(pred[k] == v for k, v in gold.items()) / len(gold),
            "macro_f1": sum(v["f1"] for v in per_label.values()) / len(labels),
            "per_label": per_label, "confusion_matrix": confusion,
            "reference_kind": "independent_review"}


def ndcg_at_k(relevance, scores, k=10, *, independently_validated=False) -> float:
    """One query group, exponential gains; ties use input order; zero ideal gain -> 0."""
    if independently_validated is not True:
        raise ValueError("NDCG reporting requires independent relevance judgments")
    if type(k) is not int or k < 1 or not relevance or len(relevance) != len(scores):
        raise ValueError("Provide matching nonempty relevance/scores and positive k")
    if any(type(v) is not int or not 0 <= v <= 30 for v in relevance):
        raise ValueError("Relevance grades must be integers in 0..30")
    if any(not math.isfinite(float(score)) for score in scores):
        raise ValueError("Scores must be finite")

    def dcg(order):
        return sum((2 ** relevance[i] - 1) / math.log2(rank + 2) for rank, i in enumerate(order[:k]))

    ideal = dcg(sorted(range(len(relevance)), key=lambda i: relevance[i], reverse=True))
    actual = dcg(sorted(range(len(scores)), key=lambda i: scores[i], reverse=True))
    return actual / ideal if ideal else 0.0
