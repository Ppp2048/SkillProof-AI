"""Shared, JSON-serializable assessment contract. No numeric label ordering."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum


class EvidenceLabel(str, Enum):
    MENTIONED = "Mentioned"
    SUPPORTED = "Supported"
    STRONG = "Strongly demonstrated"
    INSUFFICIENT = "Insufficient evidence"


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    source_path: str
    text: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in
                   (self.evidence_id, self.source_path, self.text)):
            raise ValueError("Evidence requires an ID, source path and text")


@dataclass(frozen=True)
class Assessment:
    candidate_id: str
    skill: str
    label: EvidenceLabel
    explanation: str
    evidence: tuple[Evidence, ...]
    generator: str
    schema_version: str = field(default="1.0", init=False)
    validation_status: str = field(default="provisional", init=False)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self):
        for value in (self.candidate_id, self.skill, self.explanation, self.generator):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Assessment text fields must be nonempty strings")
        if not isinstance(self.label, EvidenceLabel):
            raise ValueError("Unknown evidence label")
        if not isinstance(self.evidence, tuple) or any(not isinstance(e, Evidence) for e in self.evidence):
            raise ValueError("Evidence must be a tuple of Evidence records")
        if len({e.evidence_id for e in self.evidence}) != len(self.evidence):
            raise ValueError("Duplicate evidence IDs")
        if self.label in (EvidenceLabel.SUPPORTED, EvidenceLabel.STRONG) and not self.evidence:
            raise ValueError("Supported labels require cited evidence")

    def to_dict(self) -> dict:
        result = asdict(self)
        result["label"] = self.label.value
        return result


MODEL_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": [label.value for label in EvidenceLabel]},
        "explanation": {"type": "string", "minLength": 1},
        "evidence_ids": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
    },
    "required": ["label", "explanation", "evidence_ids"],
    "additionalProperties": False,
}
