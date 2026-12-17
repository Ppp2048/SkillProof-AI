"""Write a separate cleaned JSONL; existing files are never overwritten."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skillproof.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["clean", *sys.argv[1:]]))
