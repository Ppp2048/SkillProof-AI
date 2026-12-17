"""Prepare the human-only Phase III-E handoff; never adjudicate or infer."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.adjudication_handoff import prepare


if __name__ == "__main__":
    result = prepare(Path(__file__).resolve().parents[1])
    print(json.dumps({k: result[k] for k in ("status", "validation", "protected_file_count", "privacy")}, indent=2))
