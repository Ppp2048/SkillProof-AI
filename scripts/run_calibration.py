"""Run only the 20 designated Phase III-A pairs using local installed models."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.config import load_config
from skillproof.labeling.calibration import run_calibration


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.toml")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    summary = run_calibration(root, load_config(args.config), progress=lambda message: print(message, flush=True))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
