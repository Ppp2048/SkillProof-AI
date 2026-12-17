"""Validate the observed profile shape without requiring unrelated metadata."""


def validate_profile(record: object) -> list[str]:
    if not isinstance(record, dict):
        return ["record must be an object"]
    errors = []
    if not isinstance(record.get("candidate_id"), str) or not record["candidate_id"].strip():
        errors.append("candidate_id must be a nonempty string")
    if "profile" in record and not isinstance(record["profile"], dict):
        errors.append("profile must be an object")
    elif isinstance(record.get("profile"), dict):
        for key in ("headline", "summary"):
            if key in record["profile"] and not isinstance(record["profile"][key], str):
                errors.append(f"profile.{key} must be a string")
    skills = record.get("skills")
    if not isinstance(skills, list):
        errors.append("skills must be a list")
    else:
        for skill in skills:
            name = skill.get("name") if isinstance(skill, dict) else skill
            if not isinstance(name, str) or not name.strip():
                errors.append("skill entries require a nonempty name")
                break
    for section in ("career_history", "projects", "achievements"):
        if section not in record:
            continue
        if not isinstance(record[section], list):
            errors.append(f"{section} must be a list")
            continue
        for entry in record[section]:
            if not isinstance(entry, (str, dict)):
                errors.append(f"{section} entries must be strings or objects")
                break
            if isinstance(entry, dict):
                for key in ("description", "summary", "outcome"):
                    if key in entry and not isinstance(entry[key], str):
                        errors.append(f"{section}.{key} must be a string")
    return errors
