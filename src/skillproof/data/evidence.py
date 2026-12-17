"""Extract attributable narrative evidence; omit contact and behavioral metadata."""

from skillproof.schemas import Evidence


def claimed_skills(profile: dict) -> list[str]:
    names = [item["name"] if isinstance(item, dict) else item for item in profile["skills"]]
    seen = set()
    result = []
    for name in names:
        name = name.strip()
        if name.casefold() not in seen:
            result.append(name)
            seen.add(name.casefold())
    return result


def extract_evidence(profile: dict, max_chars: int = 1200) -> list[Evidence]:
    """Chunk narratives, retaining paths into the cleaned profile for inspection."""
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    evidence = []

    def add(path, text):
        if not isinstance(text, str):
            return
        for offset in range(0, len(text), max_chars):
            chunk = text[offset:offset + max_chars].strip()
            if chunk:
                evidence.append(Evidence(f"{path}#{offset}", path, chunk))

    for key in ("headline", "summary"):
        add(f"profile.{key}", profile.get("profile", {}).get(key))
    for section in ("career_history", "projects", "achievements"):
        for index, entry in enumerate(profile.get(section, [])):
            path = f"{section}[{index}]"
            if isinstance(entry, str):
                add(path, entry)
            else:
                for key in ("description", "summary", "outcome"):
                    add(f"{path}.{key}", entry.get(key))
    return evidence
