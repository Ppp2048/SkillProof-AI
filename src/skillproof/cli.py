"""Small local commands; all file outputs are exclusive, never overwritten."""

import argparse
import json
from pathlib import Path
import sys

from .config import load_config
from .data.cleaning import clean_profile
from .data.evidence import claimed_skills, extract_evidence
from .data.loading import iter_records, load_profiles
from .data.profiling import profile_dataset
from .labeling import GemmaLabeler, RuleLabeler


def write_cleaned(source, output, generated_dir, limit=None) -> dict:
    source, output, root = Path(source).resolve(), Path(output).resolve(), Path(generated_dir).resolve()
    if source == output or not output.is_relative_to(root) or output == root:
        raise ValueError("Cleaned output must be a new file inside data.generated_dir, separate from input")
    output.parent.mkdir(parents=True, exist_ok=True)
    written = rejected = 0
    # Exclusive mode protects original data, existing exports and symlink targets.
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        try:
            for row in iter_records(source, limit):
                if row.errors:
                    rejected += 1
                    continue
                json.dump(clean_profile(row.profile), handle, ensure_ascii=False, allow_nan=False)
                handle.write("\n")
                written += 1
        except BaseException:
            handle.close()
            output.unlink()
            raise
    return {"written_records": written, "rejected_records": rejected, "output": str(output)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local SkillProof-AI foundation")
    parser.add_argument("--config", default="config.toml")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "clean", "assess"):
        sub = commands.add_parser(name)
        sub.add_argument("--input", type=Path, help="Override configured JSONL input")
        sub.add_argument("--limit", type=int, help="Maximum physical input lines")
        if name == "clean":
            sub.add_argument("--output", type=Path, required=True)
        if name == "assess":
            sub.add_argument("--skill", required=True)
            sub.add_argument("--method", choices=("rules", "gemma"), default="rules")
            sub.add_argument("--retrieve", action="store_true", help="Use an existing local Sentence Transformer")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        source = args.input or Path(config["data"]["source"])
        if args.command == "inspect":
            result = profile_dataset(source, args.limit)
        elif args.command == "clean":
            result = write_cleaned(source, args.output, config["data"]["generated_dir"], args.limit)
        else:
            if args.limit is not None and args.limit != 1:
                raise ValueError("assess handles one profile per invocation; --limit must be 1")
            profile = next(load_profiles(source, limit=1), None)
            if profile is None:
                raise ValueError("Input has no profile")
            profile = clean_profile(profile)
            evidence = extract_evidence(profile)
            embedding_config = config["embeddings"]
            if args.retrieve:
                from .embeddings import EvidenceRetriever
                retriever = EvidenceRetriever(embedding_config["model_path"], embedding_config["device"],
                                              embedding_config["batch_size"])
                evidence = [hit.evidence for hit in retriever.retrieve(args.skill, evidence, embedding_config["top_k"])]
            else:
                # Bounded demonstration, not a claim of exhaustive evidence coverage.
                evidence = evidence[:embedding_config["top_k"]]
            labeler = RuleLabeler()
            if args.method == "gemma":
                from .llm import OllamaClient
                labeler = GemmaLabeler(OllamaClient(**config["ollama"]))
            result = labeler.assess(profile["candidate_id"], args.skill, evidence,
                                    claimed=args.skill.strip().casefold() in
                                    {s.casefold() for s in claimed_skills(profile)}).to_dict()
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (ValueError, OSError, RuntimeError, KeyError, ImportError) as exc:
        # Errors intentionally omit profile contents and model-generated response bodies.
        print(f"Error: {exc}", file=sys.stderr)
        return 1
