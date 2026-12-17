"""Deterministic, bounded-pool pilot selection; no model or generated labels."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
import csv
import hashlib
import heapq
import hmac
import json
from pathlib import Path
import re
import secrets
import tempfile

from .audit import ACTION, file_identity, normalized, template
from .loading import load_profiles
from skillproof.schemas.annotation import (CSV_FIELDS, IDENTITY_FIELDS, REVIEW_FIELDS,
                                           SCHEMA_VERSION, csv_safe, source_text, validate_template)


ALGORITHM_VERSION = "phase2-pilot-v1"
LEARNING = re.compile(r"self[- ](?:learner|directed)|online courses?|side projects?|learning|limited", re.I)
BASE_TARGETS = {"go_literal": 15, "go_no_literal": 15, "rare_skill": 40,
                "literal_narrative": 120, "no_literal_narrative": 120, "common_skill": 100,
                "learning_cue": 100, "no_learning_cue": 50, "work_action_cue": 100,
                "repeated_work": 80, "no_repeated_work": 80, "anomaly": 60,
                "certifications_present": 80, "certifications_absent": 120}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def pseudonym(key, namespace, value):
    if len(key) < 32:
        raise ValueError("Pseudonym key must contain at least 32 bytes")
    payload = json.dumps([namespace, value], ensure_ascii=False, separators=(",", ":")).encode()
    return namespace + "_" + hmac.new(key, payload, hashlib.sha256).hexdigest()[:24]


@dataclass(frozen=True)
class Pair:
    priority: int
    row_number: int
    candidate_id: str
    skill: str
    skill_index: int
    tags: tuple[str, ...]
    signature: str


def anomaly_flags(record, as_of):
    """Administrative sampling screens, deliberately hidden from reviewers."""
    flags = []
    profile = record.get("profile", {})
    years = profile.get("years_of_experience")
    jobs = record.get("career_history", [])
    durations = [j.get("duration_months", 0) for j in jobs if isinstance(j, dict)]
    if isinstance(years, (int, float)):
        if abs(sum(durations) - years * 12) > 12:
            flags.append("experience_duration_discrepancy")
        if any(isinstance(s, dict) and s.get("duration_months", 0) > years * 12 + 12 for s in record["skills"]):
            flags.append("skill_duration_exceeds_experience")
    signals = record.get("redrob_signals", {})
    if isinstance(signals, dict):
        salary = signals.get("expected_salary_range_inr_lpa", {})
        if isinstance(salary, dict) and salary.get("min", 0) > salary.get("max", float("inf")):
            flags.append("reversed_salary_range")
        try:
            if date.fromisoformat(signals["last_active_date"]) < date.fromisoformat(signals["signup_date"]):
                flags.append("activity_before_signup")
        except (KeyError, ValueError, TypeError):
            pass
    for job in jobs:
        if not isinstance(job, dict) or not job.get("is_current"):
            continue
        try:
            start = date.fromisoformat(job["start_date"])
            elapsed = (as_of.year - start.year) * 12 + as_of.month - start.month
            if job.get("duration_months", 0) > elapsed + 1:
                flags.append("current_duration_exceeds_elapsed")
        except (ValueError, KeyError, TypeError):
            pass
    return tuple(sorted(set(flags)))


def pair_candidates(record, row_number, frequencies, seed, as_of, patterns):
    summary = record.get("profile", {}).get("summary", "")
    descriptions = [j if isinstance(j, str) else j.get("description", "") for j in record.get("career_history", [])]
    work = tuple(sorted({digest(normalized(text)) for text in descriptions if text.strip()}))
    summary_hash = digest(template(summary))
    packet = digest([summary_hash, work])  # Ignores job order and repeated copies.
    text = "\n".join([summary, *descriptions])
    base = ["summary:" + summary_hash, *("work:" + value for value in work)]
    base.append("learning_cue" if LEARNING.search(text) else "no_learning_cue")
    if any(ACTION.search(t) for t in descriptions):
        base.append("work_action_cue")
    base.append("repeated_work" if len(work) < len(descriptions) else "no_repeated_work")
    base.append("certifications_present" if record.get("certifications") else "certifications_absent")
    flags = anomaly_flags(record, as_of)
    if flags:
        base.extend(["anomaly", *("anomaly:" + flag for flag in flags)])
    seen = set()
    for index, value in enumerate(record["skills"]):
        name = value["name"] if isinstance(value, dict) else value
        skill = normalized(name)
        if skill in seen:
            continue
        seen.add(skill)
        if skill not in frequencies:
            raise ValueError("Claimed skill is absent from the supplied audit frequencies")
        if skill not in patterns:
            patterns[skill] = re.compile(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", re.I)
        pattern = patterns[skill]
        match = bool(pattern.search(text))
        tags = [*base, "literal_narrative" if match else "no_literal_narrative"]
        if any(pattern.search(t) for t in descriptions):
            tags.append("literal_work")
        if frequencies[skill] < 10:
            tags.extend(["rare_skill", "rare:" + skill])
        elif frequencies[skill] >= 10000:
            tags.append("common_skill")
        else:
            tags.append("intermediate_frequency_skill")
        if skill == "go":
            tags.append("go_literal" if match else "go_no_literal")
        priority = int(digest([seed, record["candidate_id"], skill]), 16)
        yield Pair(priority, row_number, record["candidate_id"], skill, index,
                   tuple(sorted(tags)), digest([skill, packet]))


class Pools:
    """Bottom-k deterministic priorities by coverage/stratum; no raw text retained."""
    def __init__(self):
        self.heaps = {}
        self.population = Counter()

    def add(self, pair):
        for tag in (*pair.tags, "all"):
            self.population[tag] += 1
            if tag.startswith("anomaly:") or tag in {"literal_work", "intermediate_frequency_skill"}:
                continue
            capacity = 24 if tag.startswith(("work:", "summary:", "rare:")) else 512 if tag == "all" else 128
            heap = self.heaps.setdefault(tag, [])
            item = (-pair.priority, -pair.row_number, -pair.skill_index, pair)
            if len(heap) < capacity:
                heapq.heappush(heap, item)
            elif item[:3] > heap[0][:3]:
                heapq.heapreplace(heap, item)

    def candidates(self, tag):
        return sorted((item[3] for item in self.heaps.get(tag, [])), key=lambda p: (p.priority, p.row_number, p.skill_index))


def select_pairs(pools, size):
    if size < 1:
        raise ValueError("Sample size must be positive")
    selected, reasons = [], {}
    selected_keys, signatures = set(), set()
    per_candidate, covered = Counter(), Counter()

    def add(pair, reason):
        key = (pair.candidate_id, pair.skill)
        if (key in selected_keys or pair.signature in signatures or per_candidate[pair.candidate_id] >= 2
                or len(selected) >= size):
            return False
        selected.append(pair)
        selected_keys.add(key)
        signatures.add(pair.signature)
        per_candidate[pair.candidate_id] += 1
        covered.update(pair.tags)
        reasons[key] = reason
        return True

    coverage = sorted((tag for tag in pools.heaps if tag.startswith(("rare:", "work:", "summary:"))),
                      key=lambda tag: (pools.population[tag], tag))
    for tag in coverage:
        if covered[tag]:
            continue
        for pair in pools.candidates(tag):
            if add(pair, "coverage:" + tag):
                break
    targets = {tag: max(1, round(target * size / 400)) for tag, target in BASE_TARGETS.items()
               if pools.population[tag]}
    for tag, target in targets.items():
        for pair in pools.candidates(tag):
            if covered[tag] >= target or len(selected) >= size:
                break
            add(pair, "quota:" + tag)
    # Prefer currently underrepresented skills, then the fixed seeded priority.
    remaining = {(p.candidate_id, p.skill): p for tag in pools.heaps for p in pools.candidates(tag)}
    skill_counts = Counter(p.skill for p in selected)
    while len(selected) < size and remaining:
        pair = min(remaining.values(), key=lambda p: (skill_counts[p.skill], p.priority, p.row_number, p.skill_index))
        del remaining[(pair.candidate_id, pair.skill)]
        if add(pair, "fill:skill_diversity_and_seeded_priority"):
            skill_counts[pair.skill] += 1
    if len(selected) != size:
        raise ValueError("Insufficient distinct eligible pairs for requested size; reduce size or review pool limits")
    shortfalls = {tag: target - covered[tag] for tag, target in targets.items() if covered[tag] < target}
    uncovered = [tag for tag in coverage if not covered[tag]]
    return selected, reasons, targets, shortfalls, uncovered


def annotation_sources(record, skill_index):
    """Whitelist source fields. No employer/name/location, scores or proficiency."""
    sources = []

    def add(path, text, role):
        if text is not None and str(text).strip():
            sources.append({"path": path, "text": str(text), "role": role})

    skill = record["skills"][skill_index]
    skill_path = f"skills[{skill_index}].name" if isinstance(skill, dict) else f"skills[{skill_index}]"
    add(skill_path, skill["name"] if isinstance(skill, dict) else skill, "claim")
    for key in ("headline", "summary"):
        add("profile." + key, record.get("profile", {}).get(key), "context" if key == "headline" else "narrative")
    for i, job in enumerate(record.get("career_history", [])):
        if isinstance(job, str):
            add(f"career_history[{i}]", job, "narrative")
        else:
            for field in ("description", "title", "start_date", "end_date", "duration_months"):
                add(f"career_history[{i}].{field}", job.get(field), "narrative" if field == "description" else "context")
    for i, cert in enumerate(record.get("certifications", [])):
        if isinstance(cert, dict):
            for field in ("name", "issuer", "year"):
                add(f"certifications[{i}].{field}", cert.get(field), "context")
    # Education demographics, institutions and tiers are unnecessary for this pilot.
    return sources


def export_record(record, pair, key):
    target = record["skills"][pair.skill_index]
    result = {"schema_version": SCHEMA_VERSION,
              "pair_id": pseudonym(key, "p", [pair.candidate_id, pair.skill]),
              "candidate_pseudonym": pseudonym(key, "c", pair.candidate_id),
              "claimed_skill": target["name"] if isinstance(target, dict) else target,
              "sources": annotation_sources(record, pair.skill_index),
              **dict.fromkeys(REVIEW_FIELDS, "")}
    validate_template(result)
    return result


def write_csv(path, records):
    with Path(path).open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for record in records:
            row = {field: record[field] for field in (*IDENTITY_FIELDS, *REVIEW_FIELDS)}
            row["source_text"] = source_text(record["sources"])
            writer.writerow({key: csv_safe(value) for key, value in row.items()})


def generate_pilot(source, audit_path, output_dir, *, size=400, seed=42,
                   as_of=date(2026, 11, 30), key_path=None, progress=None):
    source, output = Path(source).resolve(), Path(output_dir).resolve()
    data_root = source.parent
    if output == data_root or not output.is_relative_to(data_root) or output.exists():
        raise ValueError("Pilot output must be a new directory under the input data directory")
    key_path = Path(key_path).resolve() if key_path else data_root / "annotation_private/phase2_pseudonym.key"
    if key_path == source or not key_path.is_relative_to(data_root) or key_path.is_relative_to(output):
        raise ValueError("Key must be a separate local data file outside the export directory")
    audit = json.loads(Path(audit_path).read_text(encoding="utf-8"))
    before = file_identity(source)
    if before != audit["source_identity_after"]:
        raise ValueError("Source identity differs from Phase I audit; investigate before sampling")
    frequencies = {skill: value["profiles"] for skill, value in audit["skills"].items()}
    pools, patterns = Pools(), {}
    profiles = pairs = 0
    for row_number, record in enumerate(load_profiles(source), 1):
        profiles += 1
        for pair in pair_candidates(record, row_number, frequencies, seed, as_of, patterns):
            pairs += 1
            pools.add(pair)
        if progress and profiles % 10000 == 0:
            progress(profiles)
    if profiles != audit["counts"]["valid_records"] or pairs != audit["counts"]["candidate_skill_pairs"]:
        raise ValueError("Sampling frame does not match Phase I counts")
    selected, reasons, targets, shortfalls, uncovered = select_pairs(pools, size)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if not key_path.exists():
        with key_path.open("xb") as handle:
            handle.write(secrets.token_bytes(32))
    key = key_path.read_bytes()
    if len(key) < 32:
        raise ValueError("Stored pseudonym key is too short")
    needed = {}
    for pair in selected:
        needed.setdefault(pair.row_number, []).append(pair)
    records, mapping, membership = [], [], []
    for row_number, record in enumerate(load_profiles(source), 1):
        for pair in needed.get(row_number, []):
            exported = export_record(record, pair, key)
            records.append(exported)
            mapping.append({"pair_id": exported["pair_id"], "candidate_pseudonym": exported["candidate_pseudonym"],
                            "original_candidate_id": pair.candidate_id, "source_line": row_number,
                            "skill_index": pair.skill_index})
            membership.append({"pair_id": exported["pair_id"], "candidate_pseudonym": exported["candidate_pseudonym"],
                               "skill": pair.skill, "strata": list(pair.tags),
                               "selection_rationale": reasons[(pair.candidate_id, pair.skill)],
                               "evidence_packet_skill_fingerprint": pair.signature})
    after = file_identity(source)
    if before != after:
        raise RuntimeError("Source changed during sampling; exports were not written")
    if len(records) != size or len({r["pair_id"] for r in records}) != size:
        raise RuntimeError("Pair export count or pseudonym uniqueness check failed")
    if len({r["candidate_pseudonym"] for r in records}) != len({p.candidate_id for p in selected}):
        raise RuntimeError("Candidate pseudonym collision")
    records.sort(key=lambda r: digest([seed, "review_order", r["pair_id"]]))
    selected_counts = Counter(tag for pair in selected for tag in pair.tags)
    coverage = {prefix: {"population": sum(tag.startswith(prefix) for tag in pools.population),
                         "selected": sum(tag.startswith(prefix) for tag in selected_counts)}
                for prefix in ("work:", "summary:", "rare:")}
    manifest = {"algorithm_version": ALGORITHM_VERSION, "schema_version": SCHEMA_VERSION,
                "seed": seed, "as_of": as_of.isoformat(), "source_identity_before": before,
                "source_identity_after": after, "source_unchanged": True,
                "population_profiles": profiles, "population_candidate_skill_pairs": pairs,
                "sample_pairs": size, "sample_candidates": len({p.candidate_id for p in selected}),
                "sample_skills": len({p.skill for p in selected}), "coverage": coverage,
                "quota_targets": targets, "quota_shortfalls": shortfalls, "uncovered_groups": uncovered,
                "selected_stratum_counts": dict(sorted(selected_counts.items())),
                "population_pair_stratum_counts": dict(sorted(pools.population.items())),
                "selected_skill_counts": dict(sorted(Counter(p.skill for p in selected).items())),
                "selection_reason_counts": dict(Counter(value.split(":", 1)[0] for value in reasons.values())),
                "max_pairs_per_candidate": 2, "reviewer_fields_prefilled": False,
                "selection_is_probability_sample": False, "members": sorted(membership, key=lambda m: m["pair_id"])}
    with tempfile.TemporaryDirectory(prefix="phase2-stage-", dir=data_root) as temporary:
        stage = Path(temporary) / "export"
        stage.mkdir()
        write_csv(stage / "phase2_pilot_template.csv", records)
        with (stage / "phase2_pilot_template.jsonl").open("x", encoding="utf-8", newline="\n") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        for reviewer in ("reviewer_a", "reviewer_b"):
            (stage / reviewer).mkdir()
            ordered = sorted(records, key=lambda r: digest([seed, reviewer, r["pair_id"]]))
            write_csv(stage / reviewer / "phase2_review.csv", ordered)
        (stage / "private").mkdir()
        (stage / "private/phase2_id_mapping.json").write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
        manifest["artifact_sha256"] = {path.relative_to(stage).as_posix(): file_identity(path)["sha256"]
                                       for path in sorted(stage.rglob("*")) if path.is_file()}
        (stage / "phase2_sampling_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        output.parent.mkdir(parents=True, exist_ok=True)
        stage.rename(output)
    return manifest
