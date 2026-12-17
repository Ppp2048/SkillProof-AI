"""Stream JSONL without exposing candidate contents in parsing errors."""

from dataclasses import dataclass
import json
from pathlib import Path

from .validation import validate_profile


@dataclass(frozen=True)
class Record:
    line_number: int
    profile: dict | None
    errors: tuple[str, ...]


def _reject_constant(value):
    raise ValueError("Non-finite JSON number")


def iter_records(path: str | Path, limit: int | None = None):
    """Limit counts physical lines, including invalid/blank lines."""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("limit must be a positive integer")
    with Path(path).open("rb") as handle:
        for number, raw in enumerate(handle, 1):
            if limit is not None and number > limit:
                break
            try:
                encoding = "utf-8-sig" if number == 1 else "utf-8"
                value = json.loads(raw.decode(encoding), parse_constant=_reject_constant)
            except (ValueError, UnicodeError):
                yield Record(number, None, ("invalid UTF-8 or JSON",))
                continue
            errors = tuple(validate_profile(value))
            yield Record(number, value if isinstance(value, dict) else None, errors)


def load_profiles(path: str | Path, limit: int | None = None):
    """Fail fast by default; use iter_records for explicit error accounting."""
    for row in iter_records(path, limit):
        if row.errors:
            raise ValueError(f"Invalid profile at line {row.line_number}: {'; '.join(row.errors)}")
        yield row.profile
