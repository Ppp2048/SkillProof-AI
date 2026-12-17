"""Explicit future ranking interface; no automatic training or label-to-grade map."""

import math
from pathlib import Path


def _validate_features(features):
    if len(features) == 0 or len(features[0]) == 0:
        raise ValueError("Feature matrix must not be empty")
    width = len(features[0])
    if any(len(row) != width or any(not math.isfinite(float(v)) for v in row) for row in features):
        raise ValueError("Features must be rectangular and finite")


class SkillRanker:
    def __init__(self, random_state=42, n_jobs=2, n_estimators=100):
        self.params = dict(random_state=random_state, n_jobs=n_jobs, n_estimators=n_estimators)
        self.model = None
        self.feature_count = None

    def fit(self, features, relevance, group_sizes, *, independently_validated=False):
        """Rows must be contiguous per query/job; grades need independent judgments."""
        if independently_validated is not True:
            raise ValueError("Ranking training requires independently validated relevance judgments")
        _validate_features(features)
        if len(relevance) != len(features) or any(type(v) is not int or not 0 <= v <= 30 for v in relevance):
            raise ValueError("One integer relevance grade (0..30) is required per row")
        if (not group_sizes or any(type(n) is not int or n < 1 for n in group_sizes)
                or sum(group_sizes) != len(features)):
            raise ValueError("Positive contiguous query group sizes must sum to the number of rows")
        from lightgbm import LGBMRanker
        model = LGBMRanker(objective="lambdarank", verbosity=-1, **self.params)
        model.fit(features, relevance, group=group_sizes)
        self.model = model
        self.feature_count = len(features[0])
        return self

    def load(self, model_path):
        path = Path(model_path)
        if not path.is_file():
            raise ValueError("A local LightGBM model file is required")
        from lightgbm import Booster
        self.model = Booster(model_file=str(path))
        self.feature_count = self.model.num_feature()
        return self

    def predict(self, features) -> list[float]:
        if self.model is None:
            raise RuntimeError("Load a local ranker or explicitly fit one before prediction")
        _validate_features(features)
        if len(features[0]) != self.feature_count:
            raise ValueError("Feature width differs from the ranking model")
        return [float(value) for value in self.model.predict(features)]
