"""Read-only, streaming dataset audit. Outputs aggregates, never skill labels.

Large duplicate indexes live in a temporary SQLite database. Only one candidate
and aggregate field/skill counters are held in memory. No model/API is used.
"""

from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import tempfile
import time

from .loading import iter_records


PLACEHOLDERS = {"n/a", "na", "none", "null", "unknown", "not available", "not specified", "-"}
NUMBER = re.compile(r"(?<!\w)\d+(?:\.\d+)?")
ACTION = re.compile(r"\b(built|implemented|designed|developed|deployed|led|owned|created|delivered|optimized|managed)\b", re.I)
QUANTITY = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|gb\b|tb\b|ms\b|seconds?\b|hours?\b|users?\b|customers?\b|pipelines?\b|models?\b|systems?\b)", re.I)
URL = re.compile(r"https?://[^\s<>]+", re.I)


def normalized(text):
    return " ".join(text.casefold().split())


def template(text):
    """A limited near-duplicate screen: identical except case/space/numbers."""
    return NUMBER.sub("<n>", normalized(text))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).digest()


def file_identity(path):
    stat = Path(path).stat()
    with Path(path).open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns, "sha256": digest}


class NumericStats:
    def __init__(self):
        self.count = 0
        self.total = 0.0
        self.minimum = None
        self.maximum = None
        self.negative_count = 0
        self.minus_one_count = 0
        self.zero_count = 0

    def add(self, value):
        if not math.isfinite(value):
            return
        self.count += 1
        self.total += value
        self.minimum = value if self.minimum is None else min(value, self.minimum)
        self.maximum = value if self.maximum is None else max(value, self.maximum)
        self.negative_count += int(value < 0)
        self.minus_one_count += int(value == -1)
        self.zero_count += int(value == 0)

    def result(self):
        return dict(count=self.count, min=self.minimum, max=self.maximum,
                    mean=self.total / self.count if self.count else None,
                    negative_count=self.negative_count, minus_one_count=self.minus_one_count,
                    zero_count=self.zero_count)


class FieldInventory:
    def __init__(self):
        self.nodes = {}

    def visit_record(self, record):
        paths_seen = set()

        def visit(value, path, parent, relation):
            if path not in self.nodes:
                self.nodes[path] = dict(parent=parent, relation=relation, occurrences=0,
                                        records_present=0, types=Counter(), null=0, blank_string=0,
                                        empty_array=0, empty_object=0, placeholder_string=0,
                                        number=NumericStats(), string_length=NumericStats(),
                                        array_length=NumericStats())
            node = self.nodes[path]
            node["occurrences"] += 1
            node["types"][type(value).__name__] += 1
            paths_seen.add(path)
            if value is None:
                node["null"] += 1
            elif isinstance(value, str):
                node["string_length"].add(len(value))
                node["blank_string"] += int(not value.strip())
                node["placeholder_string"] += int(normalized(value) in PLACEHOLDERS)
            elif isinstance(value, bool):
                pass
            elif isinstance(value, (int, float)):
                node["number"].add(value)
            elif isinstance(value, list):
                node["empty_array"] += int(not value)
                node["array_length"].add(len(value))
                for item in value:
                    visit(item, path + "[]", path, "array_item")
            elif isinstance(value, dict):
                node["empty_object"] += int(not value)
                for key, item in value.items():
                    # These keys are skill names, not separate schema fields.
                    name = "{skill}" if path == "redrob_signals.skill_assessment_scores" else key
                    child = name if path == "$" else path + "." + name
                    visit(item, child, path, "map_value" if name == "{skill}" else "field")

        visit(record, "$", None, "root")
        for path in paths_seen:
            self.nodes[path]["records_present"] += 1

    def result(self, records):
        result = {}
        for path, node in sorted(self.nodes.items()):
            entry = {key: value.result() if isinstance(value, NumericStats) else dict(value)
                     if isinstance(value, Counter) else value for key, value in node.items()}
            entry["records_absent"] = records - node["records_present"]
            if node["relation"] == "field":
                parent_count = self.nodes[node["parent"]]["types"]["dict"]
                entry["parent_objects"] = parent_count
                entry["missing_from_parent_objects"] = parent_count - node["occurrences"]
            result[path] = entry
        return result


class DuplicateIndex:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            PRAGMA cache_size=-8192;
            PRAGMA temp_store=FILE;
            CREATE TABLE groups(scope TEXT, digest BLOB, n INTEGER, text TEXT,
                                PRIMARY KEY(scope,digest)) WITHOUT ROWID;
            CREATE TABLE members(scope TEXT, digest BLOB, row_number INTEGER,
                                 PRIMARY KEY(scope,digest,row_number)) WITHOUT ROWID;
            CREATE TABLE contexts(digest BLOB, field TEXT, value BLOB,
                                  PRIMARY KEY(digest,field,value)) WITHOUT ROWID;
        """)

    def add(self, scope, value, row_number, text=None):
        digest = fingerprint(value)
        self.db.execute("INSERT INTO groups VALUES(?,?,1,?) ON CONFLICT(scope,digest) DO UPDATE SET n=n+1",
                        (scope, digest, text))
        self.db.execute("INSERT OR IGNORE INTO members VALUES(?,?,?)", (scope, digest, row_number))
        return digest

    def context(self, digest, field, value):
        self.db.execute("INSERT OR IGNORE INTO contexts VALUES(?,?,?)", (digest, field, fingerprint(value)))

    def result(self):
        result = {}
        scopes = [row[0] for row in self.db.execute("SELECT DISTINCT scope FROM groups")]
        for scope in scopes:
            row = self.db.execute("""SELECT SUM(n), COUNT(*), SUM(n-1),
                SUM(CASE WHEN n>1 THEN 1 ELSE 0 END), SUM(CASE WHEN n>1 THEN n ELSE 0 END), MAX(n)
                FROM groups WHERE scope=?""", (scope,)).fetchone()
            cross = self.db.execute("""SELECT COUNT(*), COALESCE(SUM(records),0) FROM
                (SELECT COUNT(*) AS records FROM members WHERE scope=? GROUP BY digest HAVING COUNT(*)>1)""",
                                    (scope,)).fetchone()
            affected = self.db.execute("""SELECT COUNT(DISTINCT row_number) FROM members WHERE scope=? AND digest IN
                (SELECT digest FROM members WHERE scope=? GROUP BY digest HAVING COUNT(*)>1)""",
                                       (scope, scope)).fetchone()[0]
            result[scope] = dict(zip(("units", "distinct_groups", "excess_units", "repeated_groups",
                                      "units_in_repeated_groups", "largest_group_units"), row))
            result[scope].update(cross_profile_repeated_groups=cross[0],
                                 profiles_in_cross_profile_repeated_groups=affected)
            result[scope]["top_group_unit_counts"] = [r[0] for r in self.db.execute(
                "SELECT n FROM groups WHERE scope=? ORDER BY n DESC LIMIT 10", (scope,))]
        result["career_reuse_context"] = {}
        for field in ("title", "company"):
            result["career_reuse_context"][f"description_groups_with_multiple_{field}_values"] = self.db.execute(
                "SELECT COUNT(*) FROM (SELECT digest FROM contexts WHERE field=? GROUP BY digest HAVING COUNT(*)>1)",
                (field,)).fetchone()[0]
        return result

    def near_career(self, maximum_unique=1000, threshold=0.85):
        count = self.db.execute("SELECT COUNT(*) FROM groups WHERE scope='career_description'").fetchone()[0]
        result = {"method": "All pairs of distinct normalized career descriptions; word 3-shingle Jaccard",
                  "threshold": threshold, "unique_descriptions": count, "maximum_unique": maximum_unique}
        if count > maximum_unique:
            return dict(result, completed=False, reason="Unique-text cap exceeded; numeric-template screen still completed")
        rows = list(self.db.execute("SELECT digest,text FROM groups WHERE scope='career_description'"))
        shingles = []
        for _, text in rows:
            words = text.split()
            shingles.append(set(zip(words, words[1:], words[2:])) if len(words) >= 3 else {tuple(words)})
        matched = set()
        pairs = 0
        for i, a in enumerate(shingles):
            for j in range(i + 1, len(shingles)):
                b = shingles[j]
                if min(len(a), len(b)) < threshold * max(len(a), len(b)):
                    continue
                if len(a & b) / len(a | b) >= threshold:
                    pairs += 1
                    matched.update((rows[i][0], rows[j][0]))
        self.db.execute("CREATE TEMP TABLE near_matches(digest BLOB PRIMARY KEY)")
        self.db.executemany("INSERT INTO near_matches VALUES(?)", ((digest,) for digest in matched))
        affected = self.db.execute("""SELECT COUNT(DISTINCT row_number) FROM members
            JOIN near_matches USING(digest) WHERE scope='career_description'""").fetchone()[0]
        return dict(result, completed=True, matched_distinct_text_pairs=pairs,
                    matched_distinct_texts=len(matched), profiles_with_matched_text=affected)


def _month_delta(start, end):
    return (end.year - start.year) * 12 + end.month - start.month


def _date(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def audit_dataset(source, *, as_of: date, progress=None, scratch_dir=None):
    """Full audit with before/after SHA-256; no persistent per-profile outputs."""
    started = time.perf_counter()
    before = file_identity(source)
    inventory = FieldInventory()
    counts, flags, errors = Counter(), Counter(), Counter()
    distributions = defaultdict(Counter)
    stats = defaultdict(NumericStats)
    skill_frequency, skill_entries = Counter(), Counter()
    skill_evidence = defaultdict(Counter)
    skill_variants = defaultdict(Counter)
    patterns = {}
    with tempfile.TemporaryDirectory(prefix="skillproof-audit-", dir=scratch_dir) as directory:
        index = DuplicateIndex(Path(directory) / "index.sqlite")
        try:
            for row in iter_records(source):
                counts["physical_lines"] += 1
                if row.profile is not None:
                    inventory.visit_record(row.profile)
                    counts["object_records"] += 1
                if row.errors:
                    counts["invalid_records"] += 1
                    errors.update(row.errors)
                    continue
                record = row.profile
                counts["valid_records"] += 1
                row_flags = set()
                index.add("candidate_id", record["candidate_id"].strip(), row.line_number)
                payload = dict(record)
                payload.pop("candidate_id", None)
                payload["profile"] = dict(payload.get("profile", {}))
                payload["profile"].pop("anonymized_name", None)
                index.add("record_without_id_and_anonymized_name", payload, row.line_number)
                profile = record.get("profile", {})
                summary = profile.get("summary", "")
                headline = profile.get("headline", "")
                career = record.get("career_history", [])
                education = record.get("education", [])
                certifications = record.get("certifications", [])
                for section in ("profile", "career_history", "education", "projects", "achievements", "certifications", "languages"):
                    counts[f"profiles_with_{section}_field"] += int(section in record)
                    counts[f"profiles_with_nonempty_{section}"] += int(bool(record.get(section)))
                    if isinstance(record.get(section), list):
                        distributions[f"{section}_entries_per_profile"][len(record[section])] += 1
                counts["profiles_with_summary"] += int(bool(summary.strip()))
                counts["profiles_with_headline"] += int(bool(headline.strip()))
                if summary.strip():
                    index.add("summary", normalized(summary), row.line_number)
                    index.add("summary_numeric_template", template(summary), row.line_number)
                descriptions = []
                careers_dates = []
                current_jobs = []
                duration_total = 0
                for job in career:
                    counts["career_entries"] += 1
                    if isinstance(job, str):
                        description = job
                        job = {}
                    else:
                        description = job.get("description", "")
                    if description.strip():
                        counts["career_entries_with_description"] += 1
                        descriptions.append(description)
                        text = normalized(description)
                        digest = index.add("career_description", text, row.line_number, text=text)
                        index.add("career_description_numeric_template", template(description), row.line_number)
                        for key in ("title", "company"):
                            if isinstance(job.get(key), str) and job[key].strip():
                                index.context(digest, key, normalized(job[key]))
                        stats["career_description_characters"].add(len(description))
                        counts["career_descriptions_with_action_word"] += int(bool(ACTION.search(description)))
                        counts["career_descriptions_with_quantity_pattern"] += int(bool(QUANTITY.search(description)))
                    start, end = _date(job.get("start_date")), _date(job.get("end_date"))
                    for key in ("start_date", "end_date"):
                        if job.get(key) is not None and _date(job[key]) is None:
                            counts[f"career_entries_invalid_{key}"] += 1
                            row_flags.add("invalid_career_date")
                    if start and start > as_of:
                        row_flags.add("career_start_after_audit_date")
                    if start and end:
                        careers_dates.append((start, end))
                        if end < start:
                            row_flags.add("career_end_before_start")
                    duration = job.get("duration_months")
                    if isinstance(duration, (int, float)) and not isinstance(duration, bool):
                        duration_total += duration
                        if duration < 0:
                            row_flags.add("negative_career_duration")
                        if start and end and abs(duration - _month_delta(start, end)) > 1:
                            counts["ended_jobs_duration_discrepancy_gt_1_month"] += 1
                            row_flags.add("ended_job_duration_discrepancy_gt_1_month")
                        if start and job.get("is_current") is True:
                            month = start.year * 12 + start.month - 1 + int(duration)
                            distributions["current_job_implied_snapshot_month"][f"{month // 12:04d}-{month % 12 + 1:02d}"] += 1
                            if duration > _month_delta(start, as_of) + 1:
                                row_flags.add("current_job_duration_exceeds_elapsed_by_gt_1_month")
                    if job.get("is_current") is True:
                        current_jobs.append(job)
                        if end:
                            row_flags.add("current_job_has_end_date")
                        if start:
                            careers_dates.append((start, as_of))
                    elif job.get("end_date") is None:
                        row_flags.add("noncurrent_job_missing_end_date")
                counts["profiles_with_career_description"] += int(bool(descriptions))
                distributions["current_jobs_per_profile"][len(current_jobs)] += 1
                if len(current_jobs) > 1:
                    row_flags.add("multiple_current_jobs")
                unique_descriptions = {normalized(text) for text in descriptions}
                if len(unique_descriptions) != len(descriptions):
                    row_flags.add("repeated_description_within_profile")
                for key, profile_key in (("title", "current_title"), ("company", "current_company"), ("industry", "current_industry")):
                    if len(current_jobs) == 1 and isinstance(profile.get(profile_key), str) and isinstance(current_jobs[0].get(key), str):
                        if normalized(profile[profile_key]) != normalized(current_jobs[0][key]):
                            row_flags.add(f"profile_current_{key}_differs_from_current_job")
                if any(max(a[0], b[0]) < min(a[1], b[1]) for i, a in enumerate(careers_dates) for b in careers_dates[i+1:]):
                    row_flags.add("overlapping_career_intervals")
                years = profile.get("years_of_experience")
                if isinstance(years, (int, float)):
                    stats["years_of_experience"].add(years)
                    if years < 0:
                        row_flags.add("negative_years_of_experience")
                    if abs(years * 12 - duration_total) > 12:
                        row_flags.add("reported_experience_vs_summed_durations_diff_gt_12_months")
                narratives = [summary, *descriptions]
                extra_narratives = []
                for section in ("projects", "achievements"):
                    for item in record.get(section, []):
                        if isinstance(item, str):
                            extra_narratives.append(item)
                        else:
                            extra_narratives.extend(item.get(key, "") for key in ("description", "summary", "outcome"))
                narratives.extend(extra_narratives)
                narrative_text = "\n".join(text for text in narratives if text.strip())
                if narrative_text:
                    index.add("ordered_narratives", [normalized(text) for text in narratives if text.strip()], row.line_number)
                    index.add("ordered_narratives_numeric_template", [template(text) for text in narratives if text.strip()], row.line_number)
                serialized = json.dumps(record, ensure_ascii=False)
                counts["profiles_with_http_url_anywhere"] += int(bool(URL.search(serialized)))
                counts["profiles_with_http_url_in_narratives"] += int(bool(URL.search(narrative_text)))
                for text in narratives:
                    stats["narrative_characters"].add(len(text))
                skills = []
                for item in record["skills"]:
                    name = item.get("name") if isinstance(item, dict) else item
                    canonical = normalized(name)
                    skills.append(canonical)
                    skill_entries[canonical] += 1
                    skill_variants[canonical][name] += 1
                    if isinstance(item, dict):
                        distributions["claimed_proficiency"][str(item.get("proficiency"))] += 1
                        duration = item.get("duration_months")
                        if isinstance(duration, (int, float)):
                            if duration < 0:
                                row_flags.add("negative_skill_duration")
                            if isinstance(years, (int, float)) and duration > years * 12 + 12:
                                counts["skill_entries_duration_gt_experience_plus_12_months"] += 1
                                row_flags.add("skill_duration_gt_experience_plus_12_months")
                        endorsements = item.get("endorsements")
                        if isinstance(endorsements, (int, float)) and endorsements < 0:
                            row_flags.add("negative_endorsements")
                unique_skills = set(skills)
                counts["skill_entries"] += len(skills)
                counts["candidate_skill_pairs"] += len(unique_skills)
                distributions["unique_skills_per_profile"][len(unique_skills)] += 1
                skill_frequency.update(unique_skills)
                if len(skills) != len(unique_skills):
                    row_flags.add("duplicate_skill_names_within_profile")
                match_counts = Counter()
                for skill in unique_skills:
                    pattern = patterns.setdefault(skill, re.compile(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", re.I))
                    work_matches = [text for text in descriptions if pattern.search(text)]
                    sources = {"career": bool(work_matches), "summary": bool(pattern.search(summary)),
                               "headline": bool(pattern.search(headline)),
                               "project_or_achievement": any(pattern.search(text) for text in extra_narratives)}
                    sources["any_narrative"] = sources["career"] or sources["summary"] or sources["project_or_achievement"]
                    sources["any_narrative_or_headline"] = sources["any_narrative"] or sources["headline"]
                    sources["career_action_same_description"] = any(ACTION.search(text) for text in work_matches)
                    sources["career_quantity_same_description"] = any(QUANTITY.search(text) for text in work_matches)
                    for source_name, matched in sources.items():
                        if matched:
                            counts[f"skill_pairs_literal_match_{source_name}"] += 1
                            skill_evidence[skill][source_name] += 1
                            match_counts[source_name] += 1
                if unique_skills and match_counts["career"] == 0:
                    counts["profiles_no_claimed_skill_literal_match_in_career"] += 1
                if unique_skills and match_counts["any_narrative"] == 0:
                    counts["profiles_no_claimed_skill_literal_match_in_any_narrative"] += 1
                if unique_skills and match_counts["any_narrative"] == len(unique_skills):
                    counts["profiles_all_claimed_skills_literal_match_in_any_narrative"] += 1
                for section, entries in (("education", education), ("certifications", certifications)):
                    if not isinstance(entries, list):
                        row_flags.add(f"invalid_{section}_container")
                        continue
                    for item in entries:
                        counts[f"{section}_entries"] += 1
                        if not isinstance(item, dict):
                            row_flags.add(f"nonobject_{section}_entry")
                            continue
                        if section == "education":
                            start, end = item.get("start_year"), item.get("end_year")
                            if isinstance(start, int) and isinstance(end, int) and end < start:
                                row_flags.add("education_end_before_start")
                            if isinstance(end, int) and end > as_of.year:
                                row_flags.add("education_end_after_audit_year")
                            distributions["education_degree"][str(item.get("degree"))] += 1
                            distributions["education_field_of_study"][str(item.get("field_of_study"))] += 1
                signals = record.get("redrob_signals", {})
                if isinstance(signals, dict):
                    scores = signals.get("skill_assessment_scores", {})
                    if isinstance(scores, dict):
                        counts["profiles_with_nonempty_skill_assessment_scores"] += int(bool(scores))
                        for skill, value in scores.items():
                            counts["skill_assessment_score_entries"] += 1
                            counts["skill_assessment_score_keys_not_claimed"] += int(normalized(skill) not in unique_skills)
                            if isinstance(value, (int, float)):
                                stats["skill_assessment_score"].add(value)
                    signup, active = _date(signals.get("signup_date")), _date(signals.get("last_active_date"))
                    if signup and active and active < signup:
                        row_flags.add("last_active_before_signup")
                    if active:
                        distributions["last_active_month"][active.strftime("%Y-%m")] += 1
                    if (signup and signup > as_of) or (active and active > as_of):
                        row_flags.add("platform_date_after_audit_date")
                    salary = signals.get("expected_salary_range_inr_lpa", {})
                    if isinstance(salary, dict) and all(isinstance(salary.get(key), (int, float)) for key in ("min", "max")):
                        if salary["min"] > salary["max"]:
                            row_flags.add("salary_min_exceeds_max")
                flags.update(row_flags)
                counts["profiles_with_any_audit_flag"] += int(bool(row_flags))
                if counts["physical_lines"] % 10000 == 0:
                    index.db.commit()
                    if progress:
                        progress(counts["physical_lines"])
            index.db.commit()
            duplicate_results = index.result()
            near_results = index.near_career()
        finally:
            index.db.close()
    after = file_identity(source)
    if before != after:
        raise RuntimeError("Source identity changed during the audit; do not use this report")
    return {"audit_version": "1.1", "as_of": as_of.isoformat(), "source_identity_before": before,
            "source_identity_after": after, "source_unchanged": True,
            "elapsed_seconds": round(time.perf_counter() - started, 3),
            "counts": dict(counts), "validation_errors": dict(errors), "profile_flags": dict(flags),
            "fields": inventory.result(counts["object_records"]),
            "distributions": {key: dict(value) for key, value in distributions.items()},
            "numeric_statistics": {key: value.result() for key, value in stats.items()},
            "skills": {skill: {"profiles": count, "entries": skill_entries[skill],
                                "spellings": dict(skill_variants[skill]),
                                "literal_matches": dict(skill_evidence[skill])}
                       for skill, count in skill_frequency.most_common()},
            "duplicates": duplicate_results, "near_duplicate_career_descriptions": near_results}
