"""Aggregate counts only: never emit names, IDs, narrative text or skill values."""

from collections import Counter

from .loading import iter_records


def profile_dataset(path, limit=None) -> dict:
    fields, errors = Counter(), Counter()
    types = {}
    seen = set()
    total = valid = duplicate_ids = empty_skills = 0
    for row in iter_records(path, limit):
        total += 1
        if row.errors:
            errors.update(row.errors)
            continue
        valid += 1
        record = row.profile
        candidate_id = record["candidate_id"].strip()
        duplicate_ids += int(candidate_id in seen)
        seen.add(candidate_id)
        empty_skills += int(not record["skills"])
        fields.update(record.keys())
        for key, value in record.items():
            types.setdefault(key, Counter())[type(value).__name__] += 1
    return {"lines_inspected": total, "valid_records": valid,
            "invalid_records": total - valid, "duplicate_candidate_ids": duplicate_ids,
            "empty_skill_lists": empty_skills, "field_counts": dict(fields),
            "field_types": {key: dict(value) for key, value in types.items()},
            "validation_errors": dict(errors), "line_limit": limit}
