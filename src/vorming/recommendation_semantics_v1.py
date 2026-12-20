"""D3.1 canonical recommendation-semantics contract.

This module is deliberately pure. It defines the new-format value object and
read-only legacy compatibility projection. It does not infer semantics from
source text, mutate canonical objects, perform review confirmation, or serve
recommendations.
"""
from __future__ import annotations

from typing import Any
import re


RECOMMENDATION_SEMANTICS_VERSION = "recommendation-semantics-v1"
DIRECTIONS = ("for", "against")
STRENGTHS = ("strong", "weak")
STRENGTH_STATUSES = ("explicit", "not_stated", "unmapped")
NORMALIZATION_SCHEMES = ("source_literal_v1",)

SOURCE_LITERAL_STRONG_RE = re.compile(
    r"\bsterk(?:e)?\s*(?:\([^)]*\)\s*)?(?:aanbeveling|advies)\b|"
    r"\b(?:aanbeveling|advies)\s*[:\-]\s*sterk\b|"
    r"\bsterkte van deze aanbeveling is sterk\b",
    re.I,
)
SOURCE_LITERAL_WEAK_RE = re.compile(
    r"\bzwak(?:ke)?\s*(?:\([^)]*\)\s*)?(?:aanbeveling|advies)\b|"
    r"\b(?:aanbeveling|advies)\s*[:\-]\s*zwak\b|"
    r"\bsterkte van deze aanbeveling is zwak\b",
    re.I,
)
SOURCE_DIRECTIONAL_LABEL_RE = re.compile(
    r"\b(?P<strength>sterk|zwak)\s*[-–—:]\s*(?P<direction>voor|tegen)\b",
    re.I,
)
# B5-c: closed list of verbal strength in a v3 recommendation core. Strong only;
# weak is never inferred from a verb. A negation earlier in the same sentence
# excludes the cue (fail closed).
SOURCE_VERBAL_STRENGTH_RE = re.compile(
    r"\bsterk\s+(?P<verb>aanbevolen|geadviseerd|afgeraden|ontraden)\b", re.I)
_VERBAL_DIRECTIONS = {"aanbevolen": "for", "geadviseerd": "for", "afgeraden": "against", "ontraden": "against"}
_NEGATION_RE = re.compile(r"\b(?:niet|geen|nooit)\b", re.I)

PROPOSED_FIELD = "proposed_recommendation_semantics"
CONFIRMED_FIELD = "confirmed_recommendation_semantics"
LEGACY_PROPOSED_FIELD = "proposed_recommendation_strength"
LEGACY_CONFIRMED_FIELD = "confirmed_recommendation_strength"

_REQUIRED_KEYS = frozenset(
    {
        "version",
        "direction",
        "strength",
        "strength_status",
        "direction_evidence_span",
        "strength_evidence_span",
        "source_label",
        "normalization_scheme",
    }
)

_LEGACY_MAP = {
    "doen": ("for", "strong", "DOEN"),
    "overweeg": ("for", "weak", "OVERWEEG"),
    "niet_doen": ("against", "strong", "NIET DOEN"),
}


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_recommendation_semantics(
    value: Any,
    *,
    confirmed: bool = False,
) -> list[str]:
    """Validate one semantics value object without mutating it."""

    if not isinstance(value, dict):
        return ["recommendation_semantics_not_object"]

    errors: list[str] = []
    keys = set(value)
    missing = sorted(_REQUIRED_KEYS - keys)
    unknown = sorted(keys - _REQUIRED_KEYS)
    errors.extend(f"recommendation_semantics_missing:{key}" for key in missing)
    errors.extend(f"recommendation_semantics_unknown:{key}" for key in unknown)

    if value.get("version") != RECOMMENDATION_SEMANTICS_VERSION:
        errors.append("recommendation_semantics_version_invalid")

    if value.get("direction") not in DIRECTIONS:
        errors.append("recommendation_direction_invalid")
    if not _nonempty_string(value.get("direction_evidence_span")):
        errors.append("recommendation_direction_evidence_missing")

    status = value.get("strength_status")
    strength = value.get("strength")
    evidence = value.get("strength_evidence_span")
    source_label = value.get("source_label")

    if status not in STRENGTH_STATUSES:
        errors.append("recommendation_strength_status_invalid")
    elif status == "explicit":
        if strength not in STRENGTHS:
            errors.append("recommendation_strength_invalid")
        if not _nonempty_string(evidence):
            errors.append("recommendation_strength_evidence_missing")
    elif status == "not_stated":
        if strength is not None:
            errors.append("recommendation_strength_must_be_null_when_not_stated")
        if evidence is not None:
            errors.append("recommendation_strength_evidence_forbidden_when_not_stated")
    elif status == "unmapped":
        if confirmed:
            errors.append("confirmed_recommendation_strength_unmapped")
        if strength is not None:
            errors.append("recommendation_strength_must_be_null_when_unmapped")
        if not _nonempty_string(evidence):
            errors.append("recommendation_strength_evidence_missing")
        if not _nonempty_string(source_label):
            errors.append("recommendation_source_label_missing_when_unmapped")

    if source_label is not None and not isinstance(source_label, str):
        errors.append("recommendation_source_label_invalid")

    if value.get("normalization_scheme") not in NORMALIZATION_SCHEMES:
        errors.append("recommendation_normalization_scheme_invalid")

    return errors


def recommendation_semantics_errors(obj: dict[str, Any]) -> list[str]:
    """Validate object-level authority and type binding for D3.1 fields."""

    errors: list[str] = []

    if PROPOSED_FIELD in obj:
        errors.extend(
            f"proposed:{error}"
            for error in validate_recommendation_semantics(
                obj.get(PROPOSED_FIELD),
                confirmed=False,
            )
        )
        if str(obj.get("proposed_object_type") or "") != "recommendation":
            errors.append("proposed_recommendation_semantics_requires_recommendation_type")
        if LEGACY_PROPOSED_FIELD in obj:
            errors.append("proposed_recommendation_semantics_legacy_authority_conflict")

    if CONFIRMED_FIELD in obj:
        errors.extend(
            f"confirmed:{error}"
            for error in validate_recommendation_semantics(
                obj.get(CONFIRMED_FIELD),
                confirmed=True,
            )
        )
        if str(obj.get("confirmed_object_type") or "") != "recommendation":
            errors.append("confirmed_recommendation_semantics_requires_recommendation_type")
        if LEGACY_CONFIRMED_FIELD in obj:
            errors.append("confirmed_recommendation_semantics_legacy_authority_conflict")

    return errors


def proposed_recommendation_semantics_of(obj: dict[str, Any]) -> dict[str, Any]:
    value = obj.get(PROPOSED_FIELD)
    return dict(value) if isinstance(value, dict) else {}


def confirmed_recommendation_semantics_of(obj: dict[str, Any]) -> dict[str, Any]:
    """Return only persisted new-format confirmed semantics.

    Legacy values are intentionally not promoted through this accessor.
    """

    value = obj.get(CONFIRMED_FIELD)
    return dict(value) if isinstance(value, dict) else {}


def source_literal_strength(text: str) -> str | None:
    """Return the one explicit source-literal strength cue, if unambiguous.

    D3.2 deliberately does not treat conditional/voorwaardelijk as weak.
    """

    blob = str(text or "")
    labels = {match["strength"].casefold() for match in SOURCE_DIRECTIONAL_LABEL_RE.finditer(blob)}
    strong = bool(SOURCE_LITERAL_STRONG_RE.search(blob)) or "sterk" in labels
    weak = bool(SOURCE_LITERAL_WEAK_RE.search(blob)) or "zwak" in labels
    if strong == weak:
        return None
    return "strong" if strong else "weak"


def source_strength_cues(text: str):
    """Keep every literal cue; conflicting cues must never mean absence."""
    for pattern in (SOURCE_LITERAL_STRONG_RE, SOURCE_LITERAL_WEAK_RE, SOURCE_DIRECTIONAL_LABEL_RE):
        yield from pattern.finditer(str(text or ""))


def adjacent_source_strength_span(text: str, end: int) -> tuple[int, int] | None:
    """A trailing stamp binds across whitespace/punctuation, never prose."""
    start = end
    while start < len(text) and (text[start].isspace() or text[start] in ".!?:;,"):
        start += 1
    if start == end:
        return None
    for pattern in (SOURCE_DIRECTIONAL_LABEL_RE, SOURCE_LITERAL_STRONG_RE, SOURCE_LITERAL_WEAK_RE):
        match = pattern.match(text, start)
        if match:
            return match.span()
    return None


def is_source_strength_label(text: str) -> bool:
    """Recognize only standalone cues, including contradictory sequences."""
    blob = str(text or "").strip()
    end = 0
    for match in sorted(source_strength_cues(blob), key=lambda cue: cue.start()):
        if blob[end:match.start()].strip(" \t\r\n.!?:;,"):
            return False
        end = max(end, match.end())
    return end > 0 and not blob[end:].strip(" \t\r\n.!?:;,")


def source_label_direction(text: str) -> str | None:
    """Read direction only from an unambiguous explicit directional label."""
    directions = {match["direction"].casefold() for match in SOURCE_DIRECTIONAL_LABEL_RE.finditer(str(text or ""))}
    if len(directions) != 1:
        return None
    return "for" if directions == {"voor"} else "against"


def source_verbal_strength_cues(text: str, start: int = 0, end: int | None = None):
    """B5-c verbal cues inside text[start:end], negation read from the whole sentence."""
    blob = str(text or "")
    # Scan the whole text so word boundaries past the range still apply; a
    # semicolon does not end the sentence for the negation check.
    for match in SOURCE_VERBAL_STRENGTH_RE.finditer(blob):
        if (start <= match.start() and match.end() <= (len(blob) if end is None else end)
                and not _NEGATION_RE.search(re.split(r"[.!?\n]", blob[:match.start()])[-1])):
            yield match


def verbal_cue_direction(match) -> str:
    return _VERBAL_DIRECTIONS[match["verb"].casefold()]


def preceding_source_strength_span(text: str, start: int) -> tuple[int, int] | None:
    """B5-c lead-in label: directly before the core, only colon/spaces between.

    Without a colon, a label after other text may be the trailing stamp of
    that text; it stays unbound (fail closed).
    """
    end = start
    while end > 0 and text[end - 1] in " \t:\u00a0":
        end -= 1
    if end == start:
        return None
    for pattern in (SOURCE_DIRECTIONAL_LABEL_RE, SOURCE_LITERAL_STRONG_RE, SOURCE_LITERAL_WEAK_RE):
        for match in pattern.finditer(text, 0, end):
            if match.end() == end:
                if ":" not in text[end:start] and text[:match.start()].strip():
                    return None
                return match.span()
    return None


def _review_direction_evidence(obj: dict[str, Any]) -> str:
    proposed = proposed_recommendation_semantics_of(obj)
    evidence = str(proposed.get("direction_evidence_span") or "").strip()
    if evidence:
        return evidence
    content = obj.get("content") if isinstance(obj.get("content"), dict) else {}
    return str(content.get("clean_text") or content.get("raw_text") or "").strip()


def annotation_strength_label_text(obj: dict[str, Any]) -> str:
    metadata = obj.get("metadata") or {}
    record = metadata.get("recommendation_strength_label_evidence")
    if (metadata.get("human_annotation") and isinstance(record, dict)
            and record.get("version") == "annotation-strength-label-v1"):
        return str(record.get("text") or "")
    return ""


def _review_strength_candidates(obj: dict[str, Any]) -> list[str]:
    if label := annotation_strength_label_text(obj):
        return [label]
    proposed = proposed_recommendation_semantics_of(obj)
    candidates = [
        proposed.get("strength_evidence_span"),
        proposed.get("source_label"),
    ]
    structure = obj.get("structure") if isinstance(obj.get("structure"), dict) else {}
    candidates.extend(structure.get("section_path") or [])
    content = obj.get("content") if isinstance(obj.get("content"), dict) else {}
    candidates.append(content.get("clean_text"))
    return [str(raw).strip() for raw in candidates if raw]


def _review_strength_evidence(candidates: list[str], strength: str) -> str | None:
    return next((text for text in candidates if source_literal_strength(text) == strength), None)


def complete_annotation_semantics(raw: Any) -> bool:
    """#1067: a worker's annotation carries Metis' direction/strength proposal only when it is complete.

    Anything less is no proposal: the reviewer chooses on the review card. The
    stored annotation is never changed; this only decides what is built.
    """
    if not isinstance(raw, dict) or raw.get("direction") not in {"for", "against"}:
        return False
    if not raw.get("direction_evidence"):
        return False
    status = raw.get("strength_status")
    if status == "not_stated":
        return raw.get("strength") is None
    return status == "explicit" and raw.get("strength") in {"strong", "weak"} and bool(raw.get("strength_evidence"))


def confirmed_recommendation_semantics_from_review(
    obj: dict[str, Any],
    *,
    direction: str,
    strength_choice: str,
) -> dict[str, Any]:
    """Build confirmed semantics from explicit human choices + source-bound evidence.

    The reviewer owns the interpretation. Metis owns only the closed contract and
    evidence binding. Explicit strength cannot be confirmed without a matching
    source-literal strong/weak cue; not_stated carries no strength evidence.
    """

    safe_direction = str(direction or "").strip()
    safe_strength = str(strength_choice or "").strip()
    if safe_direction not in DIRECTIONS:
        raise ValueError("recommendation_direction_required")
    if safe_strength not in {"strong", "weak", "not_stated"}:
        raise ValueError("recommendation_strength_confirmation_required")

    direction_evidence = _review_direction_evidence(obj)
    if not direction_evidence:
        raise ValueError("recommendation_direction_evidence_missing")

    strength_candidates = _review_strength_candidates(obj)
    if safe_strength == "not_stated":
        if any(any(source_strength_cues(text)) for text in strength_candidates):
            raise ValueError("recommendation_strength_not_stated_conflict")
        value = {
            "version": RECOMMENDATION_SEMANTICS_VERSION,
            "direction": safe_direction,
            "strength": None,
            "strength_status": "not_stated",
            "direction_evidence_span": direction_evidence,
            "strength_evidence_span": None,
            "source_label": None,
            "normalization_scheme": "source_literal_v1",
        }
    else:
        evidence = _review_strength_evidence(strength_candidates, safe_strength)
        if not evidence:
            raise ValueError("recommendation_strength_evidence_required")
        value = {
            "version": RECOMMENDATION_SEMANTICS_VERSION,
            "direction": safe_direction,
            "strength": safe_strength,
            "strength_status": "explicit",
            "direction_evidence_span": direction_evidence,
            "strength_evidence_span": evidence,
            "source_label": evidence,
            "normalization_scheme": "source_literal_v1",
        }

    # A directional source stamp is explicit evidence. A non-directional
    # strength label still leaves the interpretation to the reviewer.
    cues = (direction_evidence, value.get("strength_evidence_span") or "")
    if any(source_label_direction(match.group()) != safe_direction
           for cue in cues for match in SOURCE_DIRECTIONAL_LABEL_RE.finditer(cue)):
        raise ValueError("recommendation_direction_source_conflict")
    errors = validate_recommendation_semantics(value, confirmed=True)
    if errors:
        raise ValueError("recommendation_semantics_confirmation_invalid")
    return value


def _strength_choice(value: dict[str, Any]) -> str:
    return "not_stated" if value.get("strength_status") == "not_stated" else str(value.get("strength") or "")


def annotation_review_proposal(obj: dict[str, Any]) -> tuple[str, str, str]:
    """Return the exact proposal token and pair that the first review can offer."""
    from src.integrity_kernel import compute_canonical_object_hash, stable_hash

    proposal = proposed_recommendation_semantics_of(obj)
    if not proposal or validate_recommendation_semantics(proposal):
        return "", "", ""
    direction, strength = proposal["direction"], _strength_choice(proposal)
    try:
        confirmed_recommendation_semantics_from_review(obj, direction=direction, strength_choice=strength)
    except ValueError:
        return "", "", ""
    token = stable_hash({"object": compute_canonical_object_hash(obj), "proposal": proposal})
    return token, direction, strength


def still_bound_confirmation(obj: dict[str, Any]) -> dict[str, Any] | None:
    """Retain confirmation only if its original evidence binds on this version."""
    original = confirmed_recommendation_semantics_of(obj)
    if not original:
        return None
    try:
        current = confirmed_recommendation_semantics_from_review(
            obj, direction=original.get("direction"), strength_choice=_strength_choice(original))
    except ValueError:
        return None
    return original if current == original else None


def resolve_annotation_recommendation_review(obj, *, action, token, direction, strength):
    """Resolve consent and audit evidence against the owner-checked current object."""
    action, token, direction, strength = (str(value or "").strip() for value in
                                          (action, token, direction, strength))
    action = action or "skip"
    if action not in {"accept", "decline", "skip"}:
        raise ValueError("recommendation_review_choice_invalid")
    proposal_token, proposed_direction, proposed_strength = annotation_review_proposal(obj)
    own_choice = bool(direction or strength)
    if action == "decline" and not proposal_token and not own_choice:
        action = "skip"
    if action != "decline" and own_choice:
        raise ValueError("recommendation_review_choice_conflict")
    if action == "accept":
        if not proposal_token or token != proposal_token:
            raise ValueError("recommendation_review_proposal_changed")
        direction, strength = proposed_direction, proposed_strength
    elif action == "decline" and own_choice and not (direction and strength):
        raise ValueError("recommendation_semantics_required")
    if direction and strength:
        confirmed = confirmed_recommendation_semantics_from_review(
            obj, direction=direction, strength_choice=strength)
    else:
        confirmed = still_bound_confirmation(obj) if action == "skip" else None
    return confirmed, {"outcome": action, "proposal_available": bool(proposal_token),
                       "proposal_token": proposal_token or None, "own_choice": own_choice}



def legacy_recommendation_semantics_view(
    obj: dict[str, Any],
    *,
    confirmed: bool = True,
) -> dict[str, Any]:
    """Return a non-persisted compatibility view of one legacy stamp value."""

    field = LEGACY_CONFIRMED_FIELD if confirmed else LEGACY_PROPOSED_FIELD
    raw = str(obj.get(field) or "").strip()
    mapped = _LEGACY_MAP.get(raw)
    if mapped is None:
        return {}
    direction, strength, label = mapped
    return {
        "authority": "legacy_compatibility",
        "persisted": False,
        "legacy_field": field,
        "legacy_value": raw,
        "direction": direction,
        "strength": strength,
        "strength_status": "explicit",
        "source_label": label,
    }
