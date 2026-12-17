"""TOML configuration; paths are relative to the configuration file."""

from pathlib import Path
import tomllib


def load_config(path: str | Path = "config.toml") -> dict:
    path = Path(path).resolve()
    with path.open("rb") as handle:
        config = tomllib.load(handle)
    for section, field in (("data", "source"), ("data", "generated_dir"),
                           ("embeddings", "model_path")):
        value = config[section][field]
        if value:
            config[section][field] = str((path.parent / value).resolve())
    if "annotation" in config:
        annotation = config["annotation"]
        for field in ("rubric_path", "manifest_path", "selection_path"):
            annotation[field] = str((path.parent / annotation[field]).resolve())
        for reviewer in ("agent_a", "agent_b"):
            annotation[reviewer]["persona_path"] = str((path.parent / annotation[reviewer]["persona_path"]).resolve())
    return config
