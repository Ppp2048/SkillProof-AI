"""Bounded, per-candidate retrieval from an already installed local model."""

from dataclasses import dataclass
import math
from pathlib import Path

from skillproof.schemas import Evidence


@dataclass(frozen=True)
class RetrievedEvidence:
    evidence: Evidence
    similarity: float


class EvidenceRetriever:
    def __init__(self, model_path: str, device: str = "cpu", batch_size: int = 16):
        if not model_path or not Path(model_path).is_dir():
            raise ValueError("Set embeddings.model_path to an existing local model directory")
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError("Install optional requirements-ml.txt to enable retrieval") from exc
        self.model = SentenceTransformer(str(Path(model_path).resolve()), device=device,
                                         local_files_only=True, trust_remote_code=False)
        self.batch_size = batch_size

    def retrieve(self, skill: str, evidence: list[Evidence], top_k: int = 5) -> list[RetrievedEvidence]:
        if not skill.strip() or top_k < 1:
            raise ValueError("A skill and positive top_k are required")
        if not evidence:
            return []
        vectors = self.model.encode([skill] + [item.text for item in evidence],
                                    batch_size=self.batch_size, normalize_embeddings=True,
                                    convert_to_numpy=True, show_progress_bar=False)
        scores = [float(sum(float(a) * float(b) for a, b in zip(vectors[0], row)))
                  for row in vectors[1:]]
        if any(not math.isfinite(score) for score in scores):
            raise ValueError("Embedding model returned non-finite similarities")
        order = sorted(range(len(evidence)), key=lambda i: scores[i], reverse=True)[:top_k]
        return [RetrievedEvidence(evidence[i], scores[i]) for i in order]
