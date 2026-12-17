"""AI reviewer extension of the Phase II contract; no changes to human files."""

from .annotation import (ABSTENTION_REASONS, CATEGORIES, CLAIM_STATUSES, REVIEW_FIELDS,
                         csv_safe, source_text, validate_review)


MODEL_FIELDS = (
    "claim_status", "evidence_category", "exact_evidence_quote", "source_path",
    "secondary_evidence_quote", "secondary_source_path", "candidate_contribution",
    "task_or_application", "outcome", "caveats", "counterevidence", "counterevidence_quote",
    "counterevidence_source_path", "abstention_reason", "confidence", "rationale",
    "evidence_basis", "inference_explanation",
)
METADATA_FIELDS = ("pair_id", "candidate_id", "target_skill", "reviewer_id", "model_id", "prompt_version")
RESPONSE_SCHEMA = {"type": "object", "properties": {key: {"type": "string"} for key in MODEL_FIELDS},
                   "required": list(MODEL_FIELDS), "additionalProperties": False}
for key, values in {"claim_status": CLAIM_STATUSES, "evidence_category": CATEGORIES,
                    "abstention_reason": ABSTENTION_REASONS | {""}, "confidence": {"low", "medium", "high"},
                    "evidence_basis": {"direct", "inference", "none"}}.items():
    RESPONSE_SCHEMA["properties"][key]["enum"] = sorted(values)


def validate_agent_response(response, packet):
    errors = []
    if not isinstance(response, dict) or set(response) != set(MODEL_FIELDS):
        return {"valid": False, "errors": ["Response fields differ from schema"], "citations": [],
                "semantic_review_required": True, "flags": ["invalid_schema"]}
    if any(not isinstance(response[key], str) for key in MODEL_FIELDS):
        return {"valid": False, "errors": ["All response fields must be strings"], "citations": [],
                "semantic_review_required": True, "flags": ["invalid_schema"]}
    review = {key: csv_safe(packet[key]) for key in ("schema_version", "pair_id", "candidate_pseudonym", "claimed_skill")}
    review.update(dict.fromkeys(REVIEW_FIELDS, ""))
    review.update(source_text=csv_safe(source_text(packet["sources"])), reviewer_id="ai_review",
                  claim_status=response["claim_status"], evidence_category=response["evidence_category"],
                  evidence_quotation=response["exact_evidence_quote"], source_path=response["source_path"],
                  evidence_quotation_2=response["secondary_evidence_quote"], source_path_2=response["secondary_source_path"],
                  task_or_contribution=response["candidate_contribution"], outcome=response["outcome"],
                  counterevidence_or_caveats=response["caveats"],
                  counterevidence_quotation=response["counterevidence_quote"], counterevidence_path=response["counterevidence_source_path"],
                  abstention_reason=response["abstention_reason"], reviewer_confidence=response["confidence"],
                  reviewer_rationale=response["rationale"])
    errors.extend(validate_review(review, packet))
    if response["evidence_basis"] not in {"direct", "inference", "none"}:
        errors.append("Invalid evidence_basis")
    if response["evidence_basis"] == "inference" and not response["inference_explanation"].strip():
        errors.append("Inference must be explicitly explained")
    positive = response["evidence_category"] in {"supported", "strongly_demonstrated"}
    if positive and (not response["task_or_application"].strip() or response["evidence_basis"] == "none"):
        errors.append("Positive assessment requires an application and evidence basis")
    sources = {s["path"]: s for s in packet["sources"]}
    citations = []
    for name, quote_key, path_key in (
        ("primary", "exact_evidence_quote", "source_path"),
        ("secondary", "secondary_evidence_quote", "secondary_source_path"),
        ("counterevidence", "counterevidence_quote", "counterevidence_source_path"),
    ):
        quote, path = response[quote_key], response[path_key]
        if quote or path:
            citations.append({"kind": name, "path_valid": path in sources,
                              "quote_valid": bool(quote.strip()) and path in sources and quote in sources[path]["text"]})
    flags = []
    if errors:
        flags.append("invalid_assessment")
    if positive:
        # Exact substring checks cannot establish semantic relevance or entailment.
        flags.append("positive_reasoning_requires_human_entailment_review")
        primary_text = response["exact_evidence_quote"].casefold()
        if packet["claimed_skill"].casefold() not in primary_text:
            flags.append("possible_irrelevant_quote_or_alias_link_review")
    if response["evidence_category"] == "strongly_demonstrated":
        flags.append("strong_category_review")
    if response["confidence"] == "low":
        flags.append("low_confidence")
    if response["evidence_basis"] == "inference":
        flags.append("inference_requires_human_review")
    return {"valid": not errors, "errors": errors, "citations": citations,
            "semantic_review_required": True, "flags": flags}
