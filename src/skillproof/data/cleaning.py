"""Non-mutating whitespace cleaning; preserve metadata and source list positions."""

from .validation import validate_profile


def clean_profile(record: dict) -> dict:
    errors = validate_profile(record)
    if errors:
        raise ValueError("; ".join(errors))

    def clean(value):
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        return value

    return clean(record)
