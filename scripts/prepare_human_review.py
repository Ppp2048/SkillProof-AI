"""Build Phase III-C blank human packets only; no inference or new sampling."""

from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.data.human_package import prepare_package


def main():
    root = Path(__file__).resolve().parents[1]
    result = prepare_package(root, root / "docs/phase3c_reviewer_instructions.md")
    print(json.dumps({"status": result["status"], "validation": result["validation"],
                      "protected_files_unchanged": result["protected_files_unchanged"],
                      "protected_file_count": result["protected_file_count"], "privacy": result["privacy"]}, indent=2))


if __name__ == "__main__":
    main()
