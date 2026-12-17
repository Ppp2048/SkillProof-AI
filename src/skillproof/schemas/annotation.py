"""Human annotation contract, separate from provisional model assessments."""

import re


SCHEMA_VERSION = "phase2.1"
CLAIM_STATUSES = {"claimed", "not_claimed", "unclear"}
CATEGORIES = {"mention_only", "supported", "strongly_demonstrated", "abstain_insufficient_evidence"}
ABSTENTION_REASONS = {"ambiguous_skill", "conflicting_evidence", "unusable_source",
                      "unclear_attribution", "scope_not_assessable"}
REVIEW_FIELDS = (
    "reviewer_id", "claim_status", "evidence_category", "evidence_quotation", "source_path",
    "evidence_quotation_2", "source_path_2", "task_or_contribution", "outcome",
    "counterevidence_or_caveats", "counterevidence_quotation", "counterevidence_path",
    "abstention_reason", "reviewer_confidence", "reviewer_rationale",
)
IDENTITY_FIELDS = ("schema_version", "pair_id", "candidate_pseudonym", "claimed_skill")
CSV_FIELDS = (*IDENTITY_FIELDS, "source_text", *REVIEW_FIELDS)


def source_text(sources):
    return "\n\n".join(f"[{s['path']}] ({s['role']})\n{s['text']}" for s in sources)


def csv_safe(value):
    """Keep untrusted text from becoming a spreadsheet formula on open."""
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def validate_template(record):
    required = set(IDENTITY_FIELDS) | {"sources"} | set(REVIEW_FIELDS)
    if set(record) != required:
        raise ValueError("Template fields differ from the annotation contract")
    if record["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported annotation schema")
    for key, prefix in (("pair_id", "p"), ("candidate_pseudonym", "c")):
        if not isinstance(record[key], str) or not re.fullmatch(prefix + r"_[0-9a-f]{24}", record[key]):
            raise ValueError("Invalid pseudonymous identifier")
    if not isinstance(record["claimed_skill"], str) or not record["claimed_skill"].strip():
        raise ValueError("A target skill is required")
    if not isinstance(record["sources"], list) or not record["sources"]:
        raise ValueError("Source context is required")
    paths = set()
    for source in record["sources"]:
        if (set(source) != {"path", "text", "role"} or source["role"] not in {"claim", "narrative", "context"}
                or not all(isinstance(source[k], str) and source[k].strip() for k in source)):
            raise ValueError("Invalid source record")
        if source["path"] in paths:
            raise ValueError("Source paths must be unique")
        paths.add(source["path"])
    if any(record[key] != "" for key in REVIEW_FIELDS):
        raise ValueError("Template reviewer fields must be blank")


def validate_review(review, template, *, complete=True):
    """Return field-level errors, never quote candidate text in error messages.

    The untouched JSONL template is authoritative. Mechanical citation validity
    is necessary but does not establish that a quotation supports a judgment.
    """
    validate_template(template)
    errors = []
    expected_fields = set(CSV_FIELDS)
    if set(review) != expected_fields:
        return ["Review CSV columns differ from the contract"]
    for key in IDENTITY_FIELDS:
        if review[key] != csv_safe(template[key]):
            errors.append(f"Immutable field changed: {key}")
    if review["source_text"] != csv_safe(source_text(template["sources"])):
        errors.append("Immutable source context changed")
    if any(not isinstance(review[key], str) for key in REVIEW_FIELDS):
        return errors + ["Reviewer fields must contain strings"]
    if not complete and all(review[key] == "" for key in REVIEW_FIELDS):
        return errors
    for key in ("reviewer_id", "claim_status", "evidence_category", "reviewer_confidence", "reviewer_rationale"):
        if not review[key].strip():
            errors.append(f"Required reviewer field: {key}")
    if review["claim_status"] not in CLAIM_STATUSES:
        errors.append("Unknown claim_status")
    category = review["evidence_category"]
    if category not in CATEGORIES:
        errors.append("Unknown evidence_category")
    if review["reviewer_confidence"] not in {"low", "medium", "high"}:
        errors.append("Unknown reviewer_confidence")
    sources = {s["path"]: s for s in template["sources"]}
    for quote_key, path_key in (("evidence_quotation", "source_path"), ("evidence_quotation_2", "source_path_2"),
                                ("counterevidence_quotation", "counterevidence_path")):
        quote, path = review[quote_key], review[path_key]
        if bool(quote.strip()) != bool(path.strip()):
            errors.append(f"Quote and path must be supplied together: {quote_key}")
        if path and (path not in sources or not quote.strip() or quote not in sources[path]["text"]):
            errors.append(f"Quotation is not an exact substring at its source: {quote_key}")
    if category in {"mention_only", "supported", "strongly_demonstrated"} and not review["evidence_quotation"].strip():
        errors.append("Non-abstained assessment requires a primary quotation")
    if category in {"supported", "strongly_demonstrated"}:
        if sources.get(review["source_path"], {}).get("role") != "narrative":
            errors.append("Supported categories require primary narrative evidence")
        if not review["task_or_contribution"].strip():
            errors.append("Supported categories require a described task or contribution")
    if category == "strongly_demonstrated" and not review["outcome"].strip():
        primary = sources.get(review["source_path"], {})
        secondary = sources.get(review["source_path_2"], {})
        same_text = " ".join(primary.get("text", "").casefold().split()) == " ".join(
            secondary.get("text", "").casefold().split())
        if (not review["evidence_quotation_2"].strip() or secondary.get("role") != "narrative"
                or review["source_path_2"] == review["source_path"] or same_text):
            errors.append("Strong category needs a stated outcome or a second distinct narrative application")
    if category == "abstain_insufficient_evidence":
        if review["abstention_reason"] not in ABSTENTION_REASONS:
            errors.append("Abstention requires a controlled reason")
    elif review["abstention_reason"]:
        errors.append("Abstention reason must be blank for other categories")
    return errors
