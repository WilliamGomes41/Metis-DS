"""Internal operations console MVP — knowledge-kernel surface for researchers.

Protocol v2.6/v2.8: ingest mailbox, family × class tree, named reviewers,
mandatory review return-loop, local G0 identity. Capture is not publication.
Azure deployments can bind exact source bytes to the G2 canonical Blob store;
local ``sources/private/`` remains the G0 stand-in for local development.
"""
from __future__ import annotations

from src.request_diagnostics_v1 import diagnostic_clock, diagnostic_phase, diagnostic_since

import fcntl
import hashlib
import json
import os
import re
import tempfile
import threading
import unicodedata
import uuid
import time
import zipfile
from contextlib import contextmanager, nullcontext, suppress
from contextvars import ContextVar
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from src.vorming.admission_gate_v1 import (
    GATE_BLOCKED,
    admission_of,
    apply_admission_gate,
    is_admission_blocked,
)
from src.vorming.candidate_eligibility_v1 import candidate_eligibility_of
from src.vorming.passage_register_v1 import apply_passage_register, apply_register_from_review
from src.review.review_cockpit_v1 import (
    SUITABILITY_VALUES,
    confirmable_proposed_type,
    found_under_path,
    map_eindoordeel,
    merge_heading_parent_relations,
    next_ordinary_object_id,
    resolve_found_under_parent,
    review_passage_record,
    review_passage_requested,
)
from src.review.beslisboom_path_v1 import (
    CLOSED_BOOM_TYPES,
    CLOSED_KLASSEN,
    boom_freeze_errors,
    extract_boom_fragments,
    is_confirmable_type_for_path,
    is_geen_actie_outcome,
    is_live_rest_sole_source,
    is_live_rest_url,
    map_geen_actie,
    outcome_review_errors,
    review_path_for_klasse,
    stamp_boom_flags,
)
from src.vorming.source_preparation_context_v1 import build_formation_context
from src.vorming.extract_html_v1 import extract as extract_html
from src.vorming.extract_pdf_v2 import extract as extract_pdf
from src.review.four_eyes_v1 import (
    mark_four_eyes_on_object,
    publish_authorization_contract,
    requires_four_eyes,
    content_requires_four_eyes,
)
from src.review.review_duty_v1 import SECOND_REVIEW, exact_current_approver_ids, review_duty_for, reviewer_route_for
from src.g2_source_store import G2SourceStoreError, ImmutableSourceStore, is_g2_locator
from src.integrity_kernel import compute_canonical_object_hash, schema_errors, sha256_bytes, stamp_canonical_hashes
from src.documents.klasse_wijzigen_v1 import (
    DOCUMENT_CLASS_CHANGED_EVENT,
    is_cross_model_class_change,
    source_identity_fields,
)
from src.object_taxonomy_v1 import (
    is_closed_recommendation_strength,
    review_priority_rank,
)
from src.knowledge_relations_v1 import (
    CONFIRMED_FIELD as CONFIRMED_KNOWLEDGE_RELATIONS_FIELD,
    PROPOSED_FIELD as PROPOSED_KNOWLEDGE_RELATIONS_FIELD,
    STRUCTURAL_RELATION_TYPES,
    confirmed_knowledge_relations_of,
)
from src.review.knowledge_relation_review_v1 import (
    build_confirmed_relation_set,
    has_semantic_relation_review,
    legacy_confirmed_mirror,
    plan_semantic_relation_review,
    relation_review_evidence,
)
from src.vorming.recommendation_semantics_v1 import (
    CONFIRMED_FIELD as CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD,
    LEGACY_CONFIRMED_FIELD as LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD,
    confirmed_recommendation_semantics_from_review,
    confirmed_recommendation_semantics_of,
    proposed_recommendation_semantics_of, resolve_annotation_recommendation_review,
)
from src.review.open_original_v1 import OpenOriginalError, open_source_passage, researcher_visible_prose
from src.publication.publish_authorization_v1 import current_review_bindings, record_authorization, invalidate_for_object, still_matches, tuple_record
from src.review.review_ledger import append_event, read_events
from src.review.review_command_state_v1 import active_review_command, review_bindings_view, review_envelopes_view
from src.review.review_interaction_v1 import validate_review_interaction_identity
from src.review.review_workflow_v3 import _apply_review_state
from src.review.revision_workflow import (bump_patch, create_revision, revise_object, current_revisions,
                                   reprocessed_history, lineage_evidence,
                                   with_current_revision)
from src.vorming.semantic_replay_v1 import SEMANTIC_REPLAY_SPEC_KEY
from src.settings.quality_evidence_v1 import record_processing, review_evidence, instant as quality_instant
from src.vorming.semantic_transform_generic_v1 import transform as _transform_generic
from src.serving_relations_v1 import (
    binding_relations,
    confirm_relation_set,
    is_closed_relation_type,
)
from src.documents.topic_identity_v1 import normalize_topic_label, topic_identity_key


REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_V12 = REPO_ROOT / "schemas" / "knowledge_object.schema.v1.2.json"
SCHEMA_V13 = REPO_ROOT / "schemas" / "knowledge_object.schema.v1.3.json"
SCHEMA_V14 = REPO_ROOT / "schemas" / "knowledge_object.schema.v1.4.json"
CONSOLE_VERSION = "operations-console-v1.0.0"
SNAPSHOT_OBJECT_WRITE_CONFLICT = "snapshot_object_write_conflict"
# Open-original failures that mean the record cannot be shown from its source.
OPEN_ORIGINAL_REQUIRED_CODES = frozenset({
    "source_locator_missing", "freeze_bytes_missing", "locator_kind_mismatch", "unsupported_locator"})
CAPTURED = "captured_not_published"
# These two normal progress reasons are written by receipt/formation below.
PROCESSING_NOT_STARTED = "source_selection_not_started"
PROCESSING_IN_PROGRESS = "pre_review_llm_processing_in_progress"
NON_BLOCKING_PROCESSING_REASONS = frozenset({PROCESSING_NOT_STARTED, PROCESSING_IN_PROGRESS})


def stored_processing_blocked(envelope):
    """A stored failure/expired attempt, never a normal not-started/running state."""
    blocker = envelope.get("processing_blocker")
    if blocker and blocker not in NON_BLOCKING_PROCESSING_REASONS:
        return True
    attempts = envelope.get("processing_attempts") or []
    latest = attempts[-1] if attempts else {
        "state": envelope.get("latest_processing_state"),
        "expires_at": envelope.get("latest_processing_expires_at")}
    if latest.get("state") in {"failed", "interrupted"}:
        return True
    from src.vorming.processing_retry_v1 import now
    return bool(latest.get("state") == "running" and latest.get("expires_at")
                and datetime.fromisoformat(latest["expires_at"]) <= now())


PRE_REVIEW_BLOCKED = "blocked_pending_pre_review"
PUBLISHED_ENVELOPE_STATES = frozenset({"published", "superseded", "withdrawn"})
UNPUBLISHED_DELETE_EVENT = "unpublished_snapshot_deleted"
PUBLICATION_PROTOCOL_VERSION = "4.5.0"
ALLOWED_DELETE_NEXT = frozenset({"/ingest", "/review", "/tree"})
ALLOWED_ROLES = frozenset({"researcher", "reviewer", "publisher"})
ALLOWED_CLASSES = CLOSED_KLASSEN
SOURCE_VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+)*$")
YEAR_AS_VERSION_RE = re.compile(r"^(19|20)\d{2}$")
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
NL_DATE_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{4})$")
SAFE_PATH_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
SNAPSHOT_ID_RE = re.compile(r"^snap-[0-9a-f]{16}-[0-9a-f]{8}$")
STORE_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
REVIEW_TYPE_NAMES = frozenset(
    {
        "unclassified",
        "heading",
        "definition",
        "explanation",
        "condition",
        "exception",
        "recommendation",
        "document",
        "path",
        "node",
        "outcome",
    }
)
CLASS_ORDER = {
    "richtlijn": 4,
    "handreiking": 3,
    "artikel": 2,
    "transcript": 1,
    "podcast": 1,
    "beslisboom": 0,
}
FORBIDDEN_REVIEWER_IDENTITIES = frozenset(
    {
        "ai",
        "grok bot",
        "grok",
        "metis",
        "implementation engineer",
        "auditor",
    }
)
WORD_TYPES = {
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
BOOM_MARKERS = (
    'data-kennisplatform-player="boom"',
    "kennisplatform-boom-player",
    'class="boom-player"',
    "articulate-rise",
    "storyline-player",
    "window.playerconfig",
)
PBKDF2_ROUNDS = 80_000
DEFAULT_SESSION_TTL_SECONDS = 12 * 60 * 60
SESSION_SAVE_RETRIES = 2


class ConsoleError(ValueError):
    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        current_revision: str | None = None,
    ) -> None:
        self.code = code
        self.current_revision = current_revision
        super().__init__(message or code)


def docling_console_error(exc):
    """One Docling-to-console conversion for every extraction route.

    Carries the unverified page numbers (never text) to the attempt diagnostic.
    """
    error = ConsoleError(exc.code)
    error.unverified_pages = getattr(exc, "pages", None)
    error.page_findings = getattr(exc, "page_findings", None)
    return error


def canonical_source_manifest(envelope):
    """Project the frozen source metadata for every deterministic transform."""
    manifest = {
        "canonical_source": {
            "source_id": envelope["source_id"],
            "title": envelope["title"],
            "publisher": "V&VN",
            "source_url": envelope.get("live_url") or f"urn:vvn:freeze:{envelope['sha256']}",
            "source_type": "interactive_tree" if envelope["content_kind"] == "boom" else envelope["content_kind"],
            "source_level": 1,
            "canonicality": "canonical",
            "source_checksum": envelope["sha256"],
            "checksum_algorithm": "sha256",
            "integrity_status": "verified",
            "publication_date": envelope["date"],
            "version": envelope["version"],
        }
    }
    return manifest


def transform_generic(spec, manifest, fragments):
    """Keep materialisation failures in the existing command error channel."""
    from src.vorming.knowledge_materialisation_v1 import MaterialisationError
    try:
        return _transform_generic(spec, manifest, fragments)
    except MaterialisationError as exc:
        error = ConsoleError("pre_review_llm_proposal_rejected", exc.code)
        error.validation_finding = deepcopy(exc.finding)
        error.pre_review_diagnostics = {"reason_code": exc.code}
        raise error from exc


UrlFetcher = Callable[[str], tuple[bytes, str, str]]


def _has_path_escape(value: str) -> bool:
    return (not value) or value in {".", ".."} or "/" in value or "\\" in value or ".." in value


def safe_path_token(value: str, *, pattern: re.Pattern[str] | None = None, code: str = "invalid_store_path") -> str:
    """Allowlist a single path component. Reject separators and ``..`` before any join."""
    raw = "" if value is None else str(value)
    if _has_path_escape(raw):
        raise ConsoleError(code)
    matched = (pattern or SAFE_PATH_TOKEN_RE).fullmatch(raw)
    if matched is None:
        raise ConsoleError(code)
    return matched.group(0)


def safe_store_filename(value: str) -> str:
    """Freeze upload name must be a single basename. ``Path.name`` is not enough (``..``)."""
    return safe_path_token(value, pattern=SAFE_PATH_TOKEN_RE, code="invalid_store_path")


def normalize_upload_filename(value: str | None) -> str:
    """Normalize browser names; keep stored names and path joins strictly validated."""
    raw = value or ""
    if ".." in raw:
        raise ConsoleError("invalid_store_path")
    basename = raw.replace("\\", "/").rsplit("/", 1)[-1]
    ascii_name = unicodedata.normalize("NFKD", basename).encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", ascii_name.strip())
    return safe_store_filename(normalized)


def safe_snapshot_id(snapshot_id: str) -> str:
    return safe_path_token(snapshot_id, pattern=SNAPSHOT_ID_RE, code="unknown_snapshot")


def safe_path_under(root: Path, *parts: str) -> Path:
    """Resolve ``root/parts`` and require the result to stay under ``root``."""
    if not parts:
        raise ConsoleError("invalid_store_path")
    resolved_root = Path(os.path.realpath(os.fspath(root)))
    tokens = [safe_path_token(part) for part in parts]
    joined = os.path.join(os.fspath(resolved_root), *tokens)
    resolved = Path(os.path.realpath(joined))
    root_s = os.fspath(resolved_root)
    resolved_s = os.fspath(resolved)
    if os.path.commonpath([root_s, resolved_s]) != root_s:
        raise ConsoleError("invalid_store_path")
    return resolved


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def utc_after(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _parse_utc(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_ingest_source_date(value: str | None) -> str:
    """Persist freeze colofon/publicatiedatum as ISO YYYY-MM-DD.

    Screen locale may be DD-MM-YYYY. Stored bytes MUST be ISO, no time/tz.
    Empty is rejected. Today and ingest-click MUST NOT be substituted.
    """
    raw = "" if value is None else str(value)
    if not raw.strip():
        raise ConsoleError("source_date_required")
    if re.search(r"\s", raw):
        raw = raw.strip()
        if not raw:
            raise ConsoleError("source_date_required")
    iso = None
    if ISO_DATE_RE.fullmatch(raw):
        iso = raw
    else:
        matched = NL_DATE_RE.fullmatch(raw)
        if matched:
            day, month, year = matched.groups()
            iso = f"{year}-{month}-{day}"
    if iso is None:
        raise ConsoleError("invalid_source_date")
    try:
        parsed = date.fromisoformat(iso)
    except ValueError as exc:
        raise ConsoleError("invalid_source_date") from exc
    if parsed.isoformat() != iso:
        raise ConsoleError("invalid_source_date")
    return iso


def validate_ingest_source_version(value: str | None) -> str:
    """Require dotted non-negative integers. Reject year-as-version and spaces."""
    raw = "" if value is None else str(value)
    if not raw:
        raise ConsoleError("source_version_required")
    if re.search(r"\s", raw) or raw != raw.strip():
        raise ConsoleError("invalid_source_version")
    if YEAR_AS_VERSION_RE.fullmatch(raw) or not SOURCE_VERSION_RE.fullmatch(raw):
        raise ConsoleError("invalid_source_version")
    return raw


def _authoritative_review_type(obj: dict[str, Any]) -> str | None:
    confirmed = obj.get("confirmed_object_type")
    stored = obj.get("object_type")
    proposed = obj.get("proposed_object_type")
    if confirmed:
        return confirmed
    if stored and stored != "unclassified":
        return stored
    return proposed


def inferred_review_path(obj: dict[str, Any]) -> str:
    if (obj.get("metadata") or {}).get("decision_unit_construction"):
        return "boom"
    authoritative = _authoritative_review_type(obj)
    if authoritative in CLOSED_BOOM_TYPES or obj.get("proposed_object_type") in CLOSED_BOOM_TYPES:
        return "boom"
    return "richtlijn"


def review_lane(obj: dict[str, Any], review_path: str | None = None) -> str:
    """Queue routing from the first authoritative type. Not a speed switch.

    Confirmed type wins. Stored type wins over a stale proposal. Proposed
    type is used only when the object is still unclassified, so a human
    reclassification to recommendation cannot be batch-overwritten as heading.
    On the boom path, ``path`` is structure (fast) and never advice.
    """
    if obj.get("object_type") == "document":
        return "document"
    path = review_path or inferred_review_path(obj)
    authoritative = _authoritative_review_type(obj)
    if path == "boom":
        if authoritative == "path":
            return "fast"
        return "slow"
    if authoritative == "heading":
        return "fast"
    return "slow"


def review_row_title(obj: dict[str, Any], *, max_len: int = 160) -> str:
    """Freeze source sentence or real heading. MUST NOT use type name or kernel id."""
    content = obj.get("content") or {}
    text = re.sub(
        r"\s+",
        " ",
        str(content.get("clean_text") or content.get("raw_text") or ""),
    ).strip()
    if text and text.casefold() not in REVIEW_TYPE_NAMES and not text.startswith(("console-", "snap-")):
        snippet = text
    else:
        snippet = "Kennisobject"
    if len(snippet) > max_len:
        return snippet[: max_len - 1] + "…"
    return snippet


def review_card_sentence(obj: dict[str, Any]) -> str:
    """Open-card freeze sentence once. Full text; not truncated; not a type name."""
    return review_row_title(obj, max_len=10_000)


def review_row_status(obj: dict[str, Any]) -> str:
    """Short same-line status. waiting / classified / confirmed in onderzoekerstaal."""
    confirmed = obj.get("confirmed_object_type")
    status = (obj.get("governance") or {}).get("validation_status") or ""
    if status == "approved" or confirmed:
        if status == "approved":
            return "bevestigd"
        return "geclassificeerd"
    return "wacht"


def review_stacks(
    objects: Iterable[dict[str, Any]],
    review_path: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Koppen (fast heading) vs all slow content. Document rows are not stacks.

    The old Inhoud enumeration is every slow object, including leftover
    unclassified. Protocol v2.19 presents slow duty separately: use
    ``slow_review_duty`` for the researcher-required cards. On the boom
    path the fast stack is ``path`` structure.
    """
    rows = [obj for obj in objects if obj.get("object_type") != "document"]
    koppen = [obj for obj in rows if review_lane(obj, review_path=review_path) == "fast"]
    inhoud = [obj for obj in rows if review_lane(obj, review_path=review_path) != "fast"]
    return koppen, inhoud


from src.console_read_snapshot_v1 import ConsoleReadSnapshot, CURRENT_READ as _DOCUMENT_READS

_STRUCTURE_CONFIRMATION = ContextVar("metis_structure_confirmation", default=False)

SLOW_REVIEW_DUTY_TYPES = frozenset({"recommendation", "condition", "exception"})
SLOW_BOOM_DUTY_TYPES = frozenset({"node", "outcome"})


def is_slow_review_duty(obj: dict[str, Any], review_path: str | None = None, *, bindings=None, fragments=None) -> bool:
    """True for the researcher-required slow hand work (Protocol v2.19).

    Proposed or stored ``recommendation``, ``condition``, ``exception``, or
    any high-risk object. Headings stay in Koppen. Leftover unclassified is
    not this duty. MUST NOT auto-confirm types. MUST NOT treat leftover as
    light enough to skip four-eyes or to serve. On the boom path, ``node``
    and ``outcome`` are the duty types.
    """
    if obj.get("object_type") == "document":
        return False
    path = review_path or inferred_review_path(obj)
    if path != "boom" and not review_duty_for(
        obj, review_path=path, bindings=bindings, fragments=fragments
    ):
        return False
    return slow_review_kind(obj, review_path=path)


def slow_review_kind(obj: dict[str, Any], *, review_path: str) -> bool:
    """Classify work whose current duty was already established by its owner."""
    path = review_path
    if obj.get("object_type") == "document":
        return False
    if is_admission_blocked(obj, review_path=path):
        return False
    if review_lane(obj, review_path=path) == "fast":
        return False
    if content_requires_four_eyes(obj) or requires_four_eyes(obj):
        return True
    duty_types = SLOW_BOOM_DUTY_TYPES if path == "boom" else SLOW_REVIEW_DUTY_TYPES
    confirmed = obj.get("confirmed_object_type")
    stored = obj.get("object_type")
    proposed = obj.get("proposed_object_type")
    if confirmed in duty_types:
        return True
    if stored in duty_types:
        return True
    if proposed in duty_types:
        return True
    return False


def slow_review_duty(
    objects: Iterable[dict[str, Any]],
    review_path: str | None = None,
    *, bindings=None, fragments=None,
) -> list[dict[str, Any]]:
    """Presented Inhoud cards: recommendation + condition/exception/high-risk."""
    bindings = tuple(bindings or ())
    from src.review.review_card_facts_v1 import preserve_review_sources as preserve_fragments
    fragments = preserve_fragments(fragments) if fragments is not None else None
    rows = [obj for obj in objects if is_slow_review_duty(obj, review_path=review_path, bindings=bindings, fragments=fragments)]
    return rows if review_path == "boom" else sorted(rows, key=review_priority_rank)


def remaining_unclassified(objects: Iterable[dict[str, Any]], *, bindings=None, fragments=None) -> list[dict[str, Any]]:
    """Leftover unclassified that MUST NOT be equal one-by-one duty cards.

    Stored objects remain. Presentation of duty is not deletion. Hiding
    stored fragments without a new extract remains forbidden.
    """
    rows = [obj for obj in objects if obj.get("object_type") != "document"]
    leftover: list[dict[str, Any]] = []
    for obj in rows:
        if is_slow_review_duty(obj, bindings=bindings, fragments=fragments) or review_lane(obj) == "fast":
            continue
        if obj.get("confirmed_object_type"):
            continue
        stored = obj.get("object_type")
        if stored and stored != "unclassified":
            continue
        leftover.append(obj)
    return leftover


def remaining_not_duty(objects: Iterable[dict[str, Any]], *, bindings=None, fragments=None) -> list[dict[str, Any]]:
    """Slow objects that are not the presented researcher duty."""
    rows = [obj for obj in objects if obj.get("object_type") != "document"]
    return [
        obj
        for obj in rows
        if review_lane(obj) != "fast" and not is_slow_review_duty(obj, bindings=bindings, fragments=fragments)
    ]


def _slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return text or "document"


def _normalize_identity(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _is_forbidden_identity(value: str) -> bool:
    return _normalize_identity(value) in FORBIDDEN_REVIEWER_IDENTITIES


def _hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return salt.hex(), digest.hex()


def _atomic_replace_bytes(path: Path, payload: bytes) -> None:
    """Write ``payload`` via a unique temp file in the same directory, then replace.

    MUST NOT use a shared fixed ``path.suffix + ".tmp"`` name (concurrent writers
    race). ``os.replace`` is atomic on the same filesystem; an interrupt during
    the temp write leaves the destination intact.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, path)
    except Exception:
        with suppress(OSError):
            tmp.unlink()
        raise


def _atomic_write(path: Path, payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    _atomic_replace_bytes(path, text.encode("utf-8"))


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    _atomic_replace_bytes(path, payload)


def _objects_jsonl_bytes(rows: list[dict[str, Any]]) -> bytes:
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode("utf-8")


def default_url_fetcher(url: str) -> tuple[bytes, str, str]:
    from src.ingest.ingest_limits_v1 import fetch_url_limited

    return fetch_url_limited(url)


def _is_word_bytes(data: bytes, filename: str, content_type: str | None) -> bool:
    name = Path(filename).name.lower()
    ctype = (content_type or "").split(";")[0].strip().lower()
    if name.endswith(".docx") or name.endswith(".doc") or ctype in WORD_TYPES:
        return True
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        return True
    if data.startswith(b"PK"):
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                return any(item.startswith("word/") for item in archive.namelist())
        except zipfile.BadZipFile:
            return False
    return False


def _is_boom_player(data: bytes, filename: str) -> bool:
    name = Path(filename).name.lower()
    if name == "story.html":
        return True
    text = data.decode("utf-8", errors="replace").lower()
    return any(marker in text for marker in BOOM_MARKERS)


def classify_official_file(data: bytes, filename: str, content_type: str | None) -> str:
    if _is_word_bytes(data, filename, content_type):
        raise ConsoleError("word_not_first_wave")
    if _is_boom_player(data, filename):
        raise ConsoleError("story_html_boom_player_out_of_first_wave")
    name = Path(filename).name.lower()
    ctype = (content_type or "").split(";")[0].strip().lower()
    if name.endswith(".pdf") or data.startswith(b"%PDF") or ctype == "application/pdf":
        return "pdf"
    if (
        name.endswith(".html")
        or name.endswith(".htm")
        or ctype in {"text/html", "application/xhtml+xml"}
        or data.lstrip().lower().startswith(b"<!doctype html")
        or data.lstrip().lower().startswith(b"<html")
    ):
        return "html"
    raise ConsoleError("unsupported_official_file")


def unpublished_delete_permitted(account: dict[str, Any] | None, envelope: dict[str, Any]) -> bool:
    """D-DEL-1: de rol publisher of de uploader van dit document; NOOIT een ander account."""
    if not account or account.get("retirement"):
        return False
    if "publisher" in set(account.get("roles") or []):
        return True
    uploader = str(envelope.get("uploader_account_id") or "")
    return bool(uploader) and str(account.get("account_id") or "") == uploader


def _recorded_authorization(bindings, binding, account):
    """D-SEC-1: elke goedkeuring loopt via de identiteitscontrole van het contract."""
    from src.publication.publish_authorization_v1 import ApproverIdentityError
    try:
        return record_authorization(bindings, binding, account=account)
    except ApproverIdentityError as exc:
        raise ConsoleError(str(exc)) from exc

# Why a page may be left out of the source; each still requires a written note.
SOURCE_PAGE_ACCOUNTING_CATEGORIES = {
    "colofon_of_copyright": "Colofon, copyright of contactgegevens",
    "lege_of_scheidingspagina": "Lege pagina of scheidingspagina",
    "navigatie": "Inhoudsopgave of andere navigatie",
    "geen_kennisinhoud": "Andere inhoud zonder kennis voor Metis",
}

POSTGRES_WORKFLOW_AUTHORITY_REQUIRED = "postgres_workflow_authority_required"


class OperationsConsole:
    @contextmanager
    def document_read_operation(self, *, retained_only=False):
        """Own authoritative document inputs for one read operation.

        Do not use around commands. Each request owns its state; even nested
        scopes are independent. PostgreSQL uses this to avoid repeated reads.
        Diagnostic callers can forbid native extraction when retained evidence
        disappears during the read. Other callers keep the existing fallback.
        """
        parent = self._document_reads()
        token = _DOCUMENT_READS.set(ConsoleReadSnapshot(
            console=self, retained_only=retained_only or bool(parent and parent.retained_only)))
        try:
            yield
        finally:
            _DOCUMENT_READS.reset(token)

    def _document_reads(self):
        reads = _DOCUMENT_READS.get()
        return reads if reads is not None and reads.console is self else None

    def __init__(
        self,
        *,
        root: Path,
        source_store: Path | None = None,
        runtime: Path | None = None,
        immutable_source_store: ImmutableSourceStore | None = None,
        url_fetcher: UrlFetcher | None = None,
        schema_path: Path | None = None,
    ) -> None:
        # D6b: PostgreSQL is the only workflow authority; the file topology is gone.
        if not getattr(type(self), "_metis_complete_postgres_authority", False):
            raise RuntimeError(POSTGRES_WORKFLOW_AUTHORITY_REQUIRED)
        self.root = Path(root)
        self.source_store = Path(source_store or self.root / "sources" / "private")
        self.runtime = Path(runtime or self.root / "output" / "runtime" / "operations-console")
        self.immutable_source_store = immutable_source_store
        self.url_fetcher = url_fetcher or default_url_fetcher
        self.schema_path = Path(schema_path or SCHEMA_V14)
        self.source_store.mkdir(parents=True, exist_ok=True)
        self.runtime.mkdir(parents=True, exist_ok=True)
        # Ledger key for the registered PostgreSQL event backend; never a file authority.
        self._ledger_path = self.runtime / "review_ledger.jsonl"
        # Process views of PostgreSQL state; the workflow mixins refresh them.
        self._accounts: dict[str, dict[str, Any]] = {}
        self._sessions: dict[str, dict[str, Any]] = {}
        self._envelopes: dict[str, dict[str, Any]] = {}
        self._bindings: dict[str, list[dict[str, Any]]] = {}
        self._objects_tls = threading.local()
        self._store_thread_lock = threading.RLock()
        self._store_lock_depth = 0
        self._store_lock_handle: Any = None
        self._prepared_envelopes: dict[str, Any] | None = None
        self._prepared_bindings: dict[str, Any] | None = None

    @contextmanager
    def _store_write_lock(self) -> Iterator[None]:
        """Exclusive lock for one complete store transaction (shared maps + files).

        MUST NOT be held across ingest extract. Review POSTs take this only for
        the durable commit, not for heavy parse/transform. Re-entrant for
        ``_save_envelopes`` / ``_save_bindings`` called from ``_commit_prepared_store``.
        """
        command = active_review_command(self)
        if command is not None and command.preparing:
            # Request-local staging has no durable writes. Its executor owns
            # the actual outer lock after preparation and current-input guards.
            yield
            return
        lock_path = self.runtime / "store.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        waited = diagnostic_clock()
        with self._store_thread_lock:
            first = self._store_lock_depth == 0
            if first:
                handle = open(lock_path, "a+b")
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                except Exception:
                    handle.close()
                    raise
                self._store_lock_handle = handle
                waited = diagnostic_since("store_lock_wait", waited)
            self._store_lock_depth += 1
            try:
                yield
            finally:
                self._store_lock_depth -= 1
                if first:
                    diagnostic_since("store_lock_hold", waited, overlapping=True)
                    handle = self._store_lock_handle
                    self._store_lock_handle = None
                    if handle is not None:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                        handle.close()

    def _rebase_snapshot_map(
        self,
        live: dict[str, Any],
        prepared: dict[str, Any],
        snapshot_id: str,
    ) -> dict[str, Any]:
        """Apply one snapshot's prepared entry onto the live map.

        A caller's full-map copy may be stale on other keys. Only this
        snapshot's record is published; other writers' committed keys stay.
        """
        merged = deepcopy(live)
        if snapshot_id in prepared:
            merged[snapshot_id] = deepcopy(prepared[snapshot_id])
        else:
            merged.pop(snapshot_id, None)
        return merged

    def _objects_expected_revs(self) -> dict[str, str]:
        revs = getattr(self._objects_tls, "expected", None)
        if revs is None:
            revs = {}
            self._objects_tls.expected = revs
        return revs

    def _save_objects_pinned(
        self,
        snapshot_id: str,
        rows: list[dict[str, Any]],
        expected_revision: str | None = None,
    ) -> None:
        if expected_revision is None:
            self._save_objects(snapshot_id, rows)
            return
        self._save_objects(snapshot_id, rows, expected_revision=expected_revision)

    def _require_mutable_working_revision(self, snapshot_id: str, *, current=False) -> None:
        """Published work is historical input, never current review work."""
        command = active_review_command(self, snapshot_id)
        if command is not None and command.preparing:
            if command.inputs.unpublished is not True:
                raise ConsoleError('review_preparation_publication_input_missing')
            return
        if current:
            from src.publication.durable_publication_console_v1 import DurablePublicationConsole
            published = DurablePublicationConsole.snapshot_is_published(self, snapshot_id)
        else:
            published = snapshot_id and self.snapshot_is_published(snapshot_id)
        if published:
            raise ConsoleError("published_working_revision_immutable")

    @staticmethod
    def _changed_snapshot_ids(
        current: dict[str, Any], prepared: dict[str, Any]
    ) -> set[str]:
        keys = set(current) | set(prepared)
        return {
            str(key)
            for key in keys
            if current.get(key) != prepared.get(key)
        }

    def _guard_prepared_working_revision_mutation(
        self,
        *,
        envelopes: dict[str, Any] | None,
        bindings: dict[str, Any] | None,
        objects: tuple[str, list[dict[str, Any]]] | None,
        snapshot_id: str | None,
    ) -> None:
        """Seal every curation commit, not only named Review entry points.

        File-backed and Azure-without-workflow-Postgres topologies otherwise let
        direct helpers such as ``confirm_object_type`` and ``confirm_relations``
        reach the generic commit boundary without passing through ``review_object``.
        """
        candidates: set[str] = set()
        if snapshot_id:
            candidates.add(str(snapshot_id))
        if objects is not None:
            candidates.add(str(objects[0]))
        if envelopes is not None:
            candidates.update(
                self._changed_snapshot_ids(
                    dict(getattr(self, "_envelopes", {})), envelopes
                )
            )
        if bindings is not None:
            candidates.update(
                self._changed_snapshot_ids(
                    dict(getattr(self, "_bindings", {})), bindings
                )
            )

        for candidate in sorted(value for value in candidates if value):
            try:
                self._require_mutable_working_revision(candidate)
            except ConsoleError as exc:
                # A brand-new ingest is not a mutation of an existing
                # WorkingRevision and may reach the commit boundary before the
                # envelope exists in the current store.
                if exc.code == "unknown_snapshot":
                    continue
                raise

    def _require_role(self, account_id: str, role: str, *, current: bool = False, key_share: bool = False) -> dict[str, Any]:
        account = (self._account(account_id, current=current, key_share=True) if key_share
                   else self._account(account_id, current=current))
        if role not in account["roles"]:
            raise ConsoleError(f"{role}_role_required")
        return account

    @diagnostic_phase("document_load")
    def _envelope(self, snapshot_id: str) -> dict[str, Any]:
        envelope = review_envelopes_view(self).get(snapshot_id)
        if not envelope:
            raise ConsoleError("unknown_snapshot")
        return envelope

    def public_signup(self, **_kwargs: Any) -> dict[str, Any]:
        raise ConsoleError("public_signup_forbidden")

    def _public_account(self, record: dict[str, Any]) -> dict[str, Any]:
        return {
            "account_id": record["account_id"],
            "username": record["username"],
            "display_name": record["display_name"],
            "roles": list(record["roles"]),
        }

    def _resolve_named_reviewers(self, named_reviewers: list[str], uploader_id: str) -> list[str]:
        if not named_reviewers:
            raise ConsoleError("named_reviewers_required")
        resolved: list[str] = []
        for raw in named_reviewers:
            value = str(raw).strip()
            if _is_forbidden_identity(value):
                raise ConsoleError("forbidden_reviewer_identity")
            account = self._accounts.get(value) or next(
                (row for row in self._accounts.values() if row["username"] == value or row["display_name"] == value),
                None,
            )
            if account is None:
                raise ConsoleError("forbidden_reviewer_identity" if _is_forbidden_identity(value) else "unknown_reviewer")
            if _is_forbidden_identity(account["username"]) or _is_forbidden_identity(account["display_name"]):
                raise ConsoleError("forbidden_reviewer_identity")
            if "reviewer" not in account["roles"]:
                raise ConsoleError("named_reviewer_must_have_reviewer_role")
            resolved.append(account["account_id"])
        unique = list(dict.fromkeys(resolved))
        others = [account_id for account_id in unique if account_id != uploader_id]
        if not others:
            raise ConsoleError("uploader_cannot_be_sole_required_reviewer")
        return unique

    def _chosen_review_configuration(self, choice: dict[str, Any] | None, uploader_id: str) -> dict[str, Any] | None:
        """H2 2b-2: B10-keuze van de uploader; lezers tellen NOOIT en krijgen geen toegang."""
        if choice is None:
            return None
        from src.review.review_configuration_v1 import CONTRACT, CONTRACT_V2, validate_configuration
        keys = {"option", "four_eyes_required", "reviewers", "readers"}
        if not isinstance(choice, dict) or set(choice) - {"contract"} != keys \
                or choice.get("contract", CONTRACT) not in {CONTRACT, CONTRACT_V2}:
            raise ConsoleError("invalid_review_configuration")
        value = {"contract": CONTRACT, **choice, "revision": 1, "locked_at": None, "source": "chosen"}
        try:
            value = validate_configuration(value, uploader_id=uploader_id)
        except ValueError as exc:
            raise ConsoleError(str(exc)) from None
        account_ids = {account["account_id"] for account in self.list_accounts()}
        if any(reader not in account_ids for reader in value["readers"]):
            raise ConsoleError("unknown_reader")
        return value

    def manage_review_participation(self, **command: Any) -> dict[str, Any]:
        from src.review.review_participation_v1 import execute
        return execute(self, **command)

    def change_review_policy(self, **command: Any) -> dict[str, Any]:
        if self.snapshot_is_published(command["snapshot_id"]):
            raise ConsoleError("published_working_revision_immutable")
        raise ConsoleError("managed_participation_command_required")

    def update_decision_graph(self, **command: Any) -> dict[str, Any]:
        from src.review.decision_review_commands_v1 import execute
        return execute(self, action="graph", **command)

    def confirm_decision_graph(self, **command: Any) -> dict[str, Any]:
        from src.review.decision_review_commands_v1 import execute
        return execute(self, action="confirm", **command)

    def _validated_review_policy(self, value: dict[str, Any]) -> dict[str, Any]:
        from src.review.review_policy_v1 import validate_policy, participants
        try:
            policy = validate_policy(value)
        except ValueError as exc:
            raise ConsoleError(str(exc)) from exc
        for actor_id in participants(policy):
            account = self._require_role(actor_id, "reviewer")
            if account.get("retirement") or any(
                _is_forbidden_identity(str(account.get(key) or ""))
                for key in ("username", "display_name")
            ):
                raise ConsoleError("forbidden_reviewer_identity")
        return policy

    def create_managed_account(
        self,
        *,
        actor_id: str,
        username: str,
        password: str,
        roles: Iterable[str],
        display_name: str | None = None,
    ) -> dict[str, Any]:
        self._require_role(actor_id, "publisher")
        return self.create_account(username, password, roles, display_name=display_name)

    def waiting_task_counts(self, account_id: str) -> dict[str, int]:
        account = self._account(account_id)
        roles = set(account["roles"])
        envelopes = self.list_envelopes()
        ingest = 0
        review = 0
        publish = 0
        for envelope in envelopes:
            objects = self._load_objects(envelope["snapshot_id"], remember=False)
            statuses = {(row.get("governance") or {}).get("validation_status") for row in objects}
            if envelope.get("uploader_account_id") == account_id and statuses & {"revise", "rejected"}:
                ingest += 1
            if account_id in (envelope.get("named_reviewers") or []) and "reviewer" in roles:
                if "needs_review" in statuses or not objects:
                    review += 1
                elif objects and all(
                    (row.get("governance") or {}).get("validation_status") == "needs_review"
                    or row.get("object_type") == "document"
                    for row in objects
                ):
                    review += 1
                elif "needs_review" in statuses:
                    review += 1
            if (
                "publisher" in roles
                and envelope.get("state") == CAPTURED
                and envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED
                and not self.snapshot_is_published(envelope["snapshot_id"])
            ):
                publish += 1
        if "reviewer" in roles:
            from src.review.review_duty_v1 import reviewer_route_counts
            from src.review.knowledge_path_v1 import is_structural_projection
            from src.publication.publication_readiness_v1 import review_followup_queues
            review = 0
            for envelope in envelopes:
                sid = envelope["snapshot_id"]
                if account_id not in (envelope.get("named_reviewers") or []):
                    continue
                if envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED:
                    continue
                rows = self.snapshot_objects(sid)
                path = review_path_for_klasse(envelope["class"])
                bindings = self.object_review_bindings(sid)
                fragments = self.review_source_fragments(sid)
                routes = reviewer_route_counts(rows, review_path=path, reviewer_id=account_id,
                                               bindings=bindings, fragments=fragments)
                structure = path != "boom" and any(is_structural_projection(row)
                    and (row.get("governance") or {}).get("validation_status") != "approved"
                    for row in rows)
                followups = review_followup_queues(rows, review_path=path, bindings=bindings,
                                                  fragments=fragments)
                if routes["actionable_review_duties"] or structure or any(followups.values()):
                    review += 1
        if "publisher" not in roles:
            publish = 0
        if "researcher" not in roles:
            ingest = 0
        return {
            "ingest": ingest,
            "tree": 0,  # Compatibility slot; review work belongs to the Review queue.
            "review": review,
            "publish": publish,
            "accounts": 0,
        }

    @diagnostic_phase("review_bindings")
    def object_review_bindings(self, snapshot_id: str, *, objects=None, bindings=None) -> list[dict[str, Any]]:
        self._envelope(snapshot_id)
        if objects is None:
            objects = self._read_current_objects(snapshot_id)
        if bindings is None:
            bindings = review_bindings_view(self).get(snapshot_id, [])
        return current_review_bindings(objects, bindings)

    def _prepare_knowledge_revision(self, snapshot_id, previous, proposed, *, reason, actor):
        return revise_object(previous, proposed, snapshot_id=snapshot_id,
                             reason=reason, actor=actor)

    def _commit_knowledge_change(self, snapshot_id, previous, proposed, *, reason, actor):
        """Existing store transaction for repair metadata/provenance mutations."""
        revision = self.objects_revision(snapshot_id)
        updated = self._prepare_knowledge_revision(snapshot_id, previous, proposed, reason=reason, actor=actor)
        rows = self._load_objects(snapshot_id, remember=False)
        rows = with_current_revision(rows, updated)
        bindings = deepcopy(review_bindings_view(self))
        bindings[snapshot_id] = invalidate_for_object(bindings.get(snapshot_id, []), previous["object_id"])
        self._commit_prepared_store(objects=(snapshot_id, rows), bindings=bindings,
                                    expected_revision=revision, snapshot_id=snapshot_id)
        return deepcopy(updated)

    def confirm_object_type(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_id: str,
        confirmed_object_type: str,
        expected_revision: str | None = None,
    ) -> dict[str, Any]:
        reviewer = self._require_role(actor_id, "reviewer")
        self._require_mutable_working_revision(snapshot_id)
        if actor_id not in self._envelope(snapshot_id)["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        review_path = review_path_for_klasse(self._envelope(snapshot_id)["class"])
        if not is_confirmable_type_for_path(confirmed_object_type, review_path):
            raise ConsoleError("unknown_object_type")
        current = self.snapshot_objects(snapshot_id, for_update=True)
        target = next((row for row in current if row["object_id"] == object_id), None)
        if target is None:
            raise ConsoleError("unknown_object")
        previous = deepcopy(target)
        if target.get("object_type") == "document":
            raise ConsoleError("unknown_object_type")
        if is_admission_blocked(target, review_path=review_path):
            raise ConsoleError("blocked_candidate_not_reviewable")
        self._require_open_original(snapshot_id, object_id)
        if target.get("confirmed_object_type") != confirmed_object_type:
            target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
        target["confirmed_object_type"] = confirmed_object_type
        target["object_type"] = confirmed_object_type
        if confirmed_object_type not in {"recommendation", "outcome"}:
            target.pop("confirmed_recommendation_strength", None)
        if confirmed_object_type != "recommendation":
            target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
        mark_four_eyes_on_object(target, confirmed_type=confirmed_object_type)
        target = self._prepare_knowledge_revision(snapshot_id, previous, target,
            reason="type confirmation", actor=reviewer["username"])
        stamp_canonical_hashes(target)
        history = with_current_revision(self._load_objects(snapshot_id), target)
        new_bindings = deepcopy(review_bindings_view(self))
        new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)
        from src.review.ko_transitions_v1 import apply_ko_event
        apply_ko_event(current=previous, prepared=target, event='confirm_type',
            review_path=review_path, after_bindings=new_bindings.get(snapshot_id, []))
        self._commit_prepared_store(
            objects=(snapshot_id, history),
            bindings=new_bindings,
            expected_revision=expected_revision,
        )
        return deepcopy(target)

    def confirm_relations(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_id: str,
        relations: list[dict[str, Any]],
        expected_revision: str | None = None,
    ) -> dict[str, Any]:
        reviewer = self._require_role(actor_id, "reviewer")
        self._require_mutable_working_revision(snapshot_id)
        if actor_id not in self._envelope(snapshot_id)["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        current = self.snapshot_objects(snapshot_id, for_update=True)
        target, history, new_bindings = self._prepare_relation_confirmation(
            snapshot_id=snapshot_id, object_id=object_id, relations=relations, current=current, actor=reviewer["username"])
        from src.review.ko_transitions_v1 import apply_ko_event
        previous = next(row for row in current if row['object_id'] == object_id)
        apply_ko_event(current=previous, prepared=target, event='confirm_relations',
            review_path=review_path_for_klasse(self._envelope(snapshot_id)['class']),
            after_bindings=new_bindings.get(snapshot_id, []))
        self._commit_prepared_store(objects=(snapshot_id, history), bindings=new_bindings,
                                    expected_revision=expected_revision)
        return deepcopy(target)

    def _prepare_relation_confirmation(self, *, snapshot_id, object_id, relations, current, actor):
        """Existing relation validation prepares rows; the caller owns the commit."""
        target = next((deepcopy(row) for row in current if row["object_id"] == object_id), None)
        if target is None:
            raise ConsoleError("unknown_object")
        for row in relations:
            if not is_closed_relation_type(row.get("relation_type")):
                raise ConsoleError("unknown_relation_type")
        try:
            confirmed = confirm_relation_set(relations)
        except ValueError as exc:
            raise ConsoleError("unknown_relation_type") from exc
        from src.vorming.heading_parent_list_v1 import is_heading_object, parent_proposal_may_bind

        for row in confirmed:
            if row.get("relation_type") not in {"parent", "child"}:
                continue
            peer = next((item for item in current if item.get("object_id") == row.get("target_object_id")), None)
            if peer is None:
                continue
            if row["relation_type"] == "child":
                child, parent = target, peer
            else:
                child, parent = peer, target
            if is_heading_object(child) and is_heading_object(parent):
                if not parent_proposal_may_bind(child, parent, current):
                    raise ConsoleError("invalid_parent_structure")
        original_target = deepcopy(target)
        previous_relations = binding_relations(target)
        previous_child_relations = [
            row
            for row in previous_relations
            if row.get("relation_type") == "child"
        ]
        confirmed_parents = [
            row["target_object_id"]
            for row in confirmed
            if row.get("relation_type") == "child"
        ]
        if len(confirmed_parents) > 1:
            raise ConsoleError("multiple_parents_not_allowed")
        canonical_parent_changed = False
        if confirmed_parents:
            canonical_parent_changed = target.get("parent_object_id") != confirmed_parents[0]
            target["parent_object_id"] = confirmed_parents[0]
        elif previous_child_relations:
            canonical_parent_changed = target.get("parent_object_id") is not None
            target["parent_object_id"] = None
        if target.get("confirmed_relations") != confirmed or canonical_parent_changed:
            target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
        target["confirmed_relations"] = confirmed
        target = self._prepare_knowledge_revision(snapshot_id, original_target, target,
            reason="relation confirmation", actor=actor)
        stamp_canonical_hashes(target)

        previous_children = {
            row["target_object_id"]
            for row in previous_relations
            if row.get("relation_type") == "parent"
        }
        confirmed_children = {
            row["target_object_id"]
            for row in confirmed
            if row.get("relation_type") == "parent"
        }
        peer_updates: list[dict[str, Any]] = []
        for child_id in previous_children | confirmed_children:
            peer = next((item for item in current if item.get("object_id") == child_id), None)
            if peer is None:
                continue
            if child_id in confirmed_children:
                desired_parent = object_id
            else:
                # Only undo the parent assignment that this relation created.
                # The child may have been re-parented independently since then.
                if peer.get("parent_object_id") != object_id:
                    continue
                desired_parent = None
            if peer.get("parent_object_id") == desired_parent:
                continue
            updated_peer = deepcopy(peer)
            updated_peer["parent_object_id"] = desired_parent
            updated_peer["object_version"] = bump_patch(
                str(updated_peer.get("object_version") or "1.0")
            )
            updated_peer = self._prepare_knowledge_revision(snapshot_id, peer, updated_peer,
                reason="parent relation confirmation", actor=actor)
            stamp_canonical_hashes(updated_peer)
            peer_updates.append(updated_peer)
        history = with_current_revision(self._load_objects(snapshot_id), target)
        history.extend(peer_updates)
        new_bindings = deepcopy(review_bindings_view(self))
        new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)
        for peer in peer_updates:
            new_bindings[snapshot_id] = invalidate_for_object(
                new_bindings.get(snapshot_id, []), peer["object_id"]
            )
        return target, history, new_bindings

    def _source_cache_path(self, envelope: dict[str, Any]) -> Path:
        digest = safe_path_token(str(envelope["sha256"]), pattern=STORE_DIGEST_RE)
        filename = safe_store_filename(Path(str(envelope["binary_path"])).name)
        return safe_path_under(self.source_store, digest, filename)

    @diagnostic_phase("source_verify")
    def _verified_source_bytes(self, envelope: dict[str, Any], *, cache_recovery: bool = True) -> tuple[Path, bytes]:
        """Rebuild the configured cache from the existing immutable authority."""
        command = active_review_command(self)
        if command is not None:
            baseline = command.inputs.envelope
            keys = ('snapshot_id', 'source_id', 'document_id', 'sha256', 'version', 'content_kind')
            if any(envelope.get(key) != baseline.get(key) for key in keys):
                raise ConsoleError('source_lineage_unavailable')
            if command.inputs.source_bytes is None or command.inputs.source_path is None:
                raise ConsoleError(command.inputs.source_failure or 'freeze_bytes_missing')
            return command.inputs.source_path, command.inputs.source_bytes
        freeze_path = self._source_cache_path(envelope)
        try:
            freeze_bytes = freeze_path.read_bytes() if freeze_path.is_file() else None
        except OSError:
            freeze_bytes = None
        expected_digest = str(envelope["sha256"])
        if freeze_bytes is not None and sha256_bytes(freeze_bytes) != expected_digest:
            freeze_bytes = None
        immutable_locator = envelope.get("immutable_storage_locator")
        if freeze_bytes is None and immutable_locator and self.immutable_source_store is not None:
            try:
                freeze_bytes = self.immutable_source_store.load_verified(immutable_locator)
            except (G2SourceStoreError, ValueError) as exc:
                raise ConsoleError("immutable_source_recovery_failed") from exc
            if sha256_bytes(freeze_bytes) != expected_digest:
                raise ConsoleError("immutable_source_recovery_failed")
            if cache_recovery:
                _atomic_write_bytes(freeze_path, freeze_bytes)
        if freeze_bytes is None:
            raise ConsoleError("freeze_bytes_missing")
        return freeze_path, freeze_bytes

    def _assert_source_work_unchanged(self, envelope: dict[str, Any], revision: str, published_error: str) -> None:
        """Called under the existing store lock immediately before committing."""
        snapshot_id = envelope["snapshot_id"]
        if self.snapshot_is_published(snapshot_id):
            raise ConsoleError(published_error)
        from src.vorming.attempt_diagnostics_v1 import comparable_envelope
        if comparable_envelope(self._envelope(snapshot_id)) != comparable_envelope(envelope) or self.objects_revision(snapshot_id) != revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=self.objects_revision(snapshot_id))

    def open_source_passage(
        self, *, snapshot_id: str, object_id: str, include_document: bool = False,
    ) -> dict[str, Any]:
        envelope = self._envelope(snapshot_id)
        # Borrow the current rows and copy only the one this passage opens.
        target = next((row for row in self._read_current_objects(snapshot_id, envelope=envelope)
                       if row["object_id"] == object_id), None)
        if target is None:
            raise ConsoleError("unknown_object")
        target = deepcopy(target)
        _, freeze_bytes = self._verified_source_bytes(envelope)
        try:
            opened = open_source_passage(
                freeze_bytes=freeze_bytes,
                content_kind=envelope["content_kind"],
                locator=None,
                object_record=target,
                include_locators=include_document,
            )
            if include_document:
                opened.update(freeze_bytes=freeze_bytes, content_kind=envelope["content_kind"])
            return opened
        except OpenOriginalError as exc:
            raise ConsoleError(exc.code) from exc

    def _require_open_original(self, snapshot_id: str, object_id: str) -> dict[str, Any]:
        try:
            command = active_review_command(self, snapshot_id)
            if command is not None and command.inputs.original_checks is not None:
                target = command.current_object(object_id)
                if target is None:
                    raise ConsoleError('unknown_object')
                return command.inputs.require_original(target)
            return self.open_source_passage(snapshot_id=snapshot_id, object_id=object_id)
        except ConsoleError as exc:
            if exc.code in OPEN_ORIGINAL_REQUIRED_CODES:
                raise ConsoleError("open_original_required") from exc
            raise

    @contextmanager
    def _open_original_reader(self, envelope: dict[str, Any], freeze_bytes: bytes | None):
        """_require_open_original for many records of one already-verified source.

        The caller has read the current objects and verified the source bytes once;
        a PDF is opened once. Each record gets the same check and error codes.
        """
        document = None
        if freeze_bytes is not None and envelope["content_kind"] == "pdf":
            import fitz
            document = fitz.open(stream=BytesIO(freeze_bytes), filetype="pdf")

        def require(record: dict[str, Any]) -> dict[str, Any]:
            try:
                return open_source_passage(freeze_bytes=freeze_bytes, content_kind=envelope["content_kind"],
                                           locator=None, object_record=record, pdf_document=document)
            except OpenOriginalError as exc:
                if exc.code in OPEN_ORIGINAL_REQUIRED_CODES:
                    raise ConsoleError("open_original_required") from exc
                raise ConsoleError(exc.code) from exc
        try:
            yield require
        finally:
            if document is not None:
                document.close()

    def _ingest_operational(self, command):
        # New full-ingest requests use the same durable receipt/reservation/
        # worker lifecycle as HTTP; an old idempotent receipt stays untouched.
        from src.integrity_kernel import stable_hash
        store=getattr(self,'workflow_document_store',None)
        if store is None:
            raise ConsoleError('document_inputs_postgres_required')
        existed=False
        if command.get('command_id'):
            identity=stable_hash({'actor_id':command['actor_id'],'command_id':command['command_id']})
            sid=f'snap-{identity[:16]}-{identity[16:24]}'
            with store._connect() as con:
                existed=con.execute('SELECT 1 FROM workflow.documents WHERE snapshot_id=%s',(sid,)).fetchone() is not None
        receipt=self.ingest(**command,_receive_only=True)
        if existed:
            return receipt
        sid=receipt['snapshot_id']
        attempt,fresh=self.reserve_source_selection(actor_id=command['actor_id'],snapshot_id=sid,
            command_id='ingest-'+sid,expected_revision=store.revision_for_rows([]))
        if fresh:
            self.execute_source_selection(actor_id=command['actor_id'],snapshot_id=sid,attempt=attempt)
        return self._receipt(self._envelope(sid))

    def ingest(
        self,
        *,
        actor_id: str,
        ingest_kind: str,
        title: str,
        version: str,
        date: str,
        live_url: str,
        class_: str,
        family: str,
        named_reviewers: list[str],
        filename: str | None = None,
        data: bytes | None = None,
        content_type: str | None = None,
        url: str | None = None,
        replaces_snapshot_id: str | None = None,
        review_policy: dict[str, Any] | None = None,
        review_choice: dict[str, Any] | None = None,
        source_status: str = "unknown",
        command_id: str | None = None,
        revision_reason: str = "",
        _receive_only: bool = False,
        _registration_boundary: Any = None,
        _registration_guard: Any = None,
    ) -> dict[str, Any]:
        self._require_role(actor_id, "researcher")
        from src.workflows.operational_document_inputs_v1 import admission_requested
        operational_admission=admission_requested()
        if class_ == "beslisboom":
            # Direct API ingestion and the upload form register the same immutable
            # input. Building a tree begins with an explicit annotation command.
            _receive_only = True
        if operational_admission and not _receive_only:
            return self._ingest_operational(dict(actor_id=actor_id,ingest_kind=ingest_kind,title=title,version=version,
                date=date,live_url=live_url,class_=class_,family=family,named_reviewers=named_reviewers,
                filename=filename,data=data,content_type=content_type,url=url,replaces_snapshot_id=replaces_snapshot_id,
                review_policy=review_policy,review_choice=review_choice,source_status=source_status,
                command_id=command_id,revision_reason=revision_reason,_registration_boundary=_registration_boundary,
                _registration_guard=_registration_guard))
        if source_status not in {"unknown", "established", "draft"}:
            raise ConsoleError("invalid_source_status")
        if ingest_kind not in {"new", "new_version"}:
            raise ConsoleError("invalid_ingest_kind")
        if class_ not in ALLOWED_CLASSES:
            raise ConsoleError("invalid_class")
        with self._store_write_lock():
            self._reload_store_locked()
            family_hook = self.resolve_family_label(family, required_code="ingest_fields_required")
        if not title.strip():
            raise ConsoleError("ingest_fields_required")
        source_version = safe_path_token(
            validate_ingest_source_version(version),
            pattern=SOURCE_VERSION_RE,
            code="invalid_source_version",
        )
        source_date = safe_path_token(
            normalize_ingest_source_date(date),
            pattern=ISO_DATE_RE,
            code="invalid_source_date",
        )
        review_configuration = self._chosen_review_configuration(review_choice, actor_id)
        derived, policy_from_choice = None, False
        if review_configuration is not None:
            from src.review.review_configuration_v1 import policy_for_configuration
            derived = policy_for_configuration(review_configuration, uploader_id=actor_id)
        # v2: the kernel derives the policy from the choice; a policy sent along MUST be equal.
        # v1 (#1072): a policy sent along keeps its H2-1 checks below; without one, a choice that needs two
        # approvals gets its derived policy, so the review duty asks every required person.
        if review_configuration is not None and (review_configuration["contract"] != "review-configuration-v1"
                                                 or derived is not None and review_policy is None):
            if review_policy is not None and review_policy != derived:
                raise ConsoleError("review_configuration_policy_conflict")
            policy_from_choice = review_policy is None and derived is not None
            review_policy = derived
            if review_policy is None and review_configuration["option"] == "uploader_and_other" \
                    and not named_reviewers:
                named_reviewers = [*review_configuration["reviewers"], actor_id]
            if review_policy is None and review_path_for_klasse(class_) == "boom":
                # Een beslisboom draagt zijn graafreview op een policy; "een van beiden" kan dat niet.
                raise ConsoleError("decision_tree_needs_all_reviewers_required")
        if review_policy is None:
            if review_configuration is not None and not named_reviewers:
                named_reviewers = list(review_configuration["reviewers"])
            if review_configuration is not None and review_configuration["option"] == "uploader_sole" \
                    and not named_reviewers:
                # 2b-3: uploader_sole: de uploader is de enige reviewer; NOOIT named_reviewers_required.
                reviewers = [actor_id]
            else:
                reviewers = self._resolve_named_reviewers(named_reviewers, actor_id)
            if review_configuration is not None and \
                    {r for r in reviewers if r != actor_id} != set(review_configuration["reviewers"]):
                raise ConsoleError("review_configuration_policy_conflict")
            if review_configuration is not None and review_configuration["contract"] != "review-configuration-v1":
                from src.review.review_configuration_v1 import eligible_reviewers
                if set(reviewers) != eligible_reviewers(review_configuration, uploader_id=actor_id):
                    # v2: alleen aangewezen personen mogen beoordelen, de uploader alleen als aangewezen.
                    raise ConsoleError("review_configuration_policy_conflict")
        else:
            review_policy = self._validated_review_policy(review_policy)
            from src.review.review_policy_v1 import participants, required_reviewers
            reviewers = participants(review_policy)
            # A policy derived from the choice may add the uploader (v1 one_other with four eyes, #1072); the
            # named reviewers are the choice's reviewers, so they are compared without the uploader.
            named, members = set(named_reviewers or ()), set(reviewers)
            if policy_from_choice:
                # Same input contract as before the derived policy: names and aliases resolve to account IDs.
                if named_reviewers:
                    named = set(self._resolve_named_reviewers(named_reviewers, actor_id))
                named, members = named - {actor_id}, members - {actor_id}
            if named_reviewers and named != members:
                raise ConsoleError("review_policy_membership_conflict")
            required = set(required_reviewers(review_policy))
            if review_configuration is not None and required - {actor_id} != set(review_configuration["reviewers"]):
                raise ConsoleError("review_configuration_policy_conflict")
            if review_configuration is not None and review_configuration["contract"] == "review-configuration-v1":
                # H2-1 wint: alleen een eenduidige mapping legt vier ogen vast; needs_choice NOOIT.
                from src.review.review_configuration_v1 import from_review_policy
                mapped = from_review_policy(review_policy, uploader_id=actor_id)
                # B10: two_others needs both named reviewers with or without the four-eyes flag, so the flag
                # carries no duty there and cannot conflict (#1072).
                if not mapped["needs_choice"] and \
                        mapped["four_eyes_required"] != review_configuration["four_eyes_required"] and \
                        not mapped["option"] == review_configuration["option"] == "two_others":
                    raise ConsoleError("review_configuration_policy_conflict")
            if review_configuration is not None and set(review_configuration["readers"]) & set(reviewers):
                # Lezers krijgen NOOIT reviewtoegang via een (optionele) policy-deelname.
                raise ConsoleError("review_configuration_reader_is_reviewer")
        if review_configuration is None and review_policy is None:
            # H2-7 (a): ingest zonder keuze slaat de legacy-default op.
            from src.review.review_configuration_v1 import legacy_default, validate_configuration
            review_configuration = legacy_default({"uploader_account_id": actor_id, "named_reviewers": reviewers})
            review_configuration.pop("needs_choice")
            try:
                review_configuration = validate_configuration(review_configuration, uploader_id=actor_id)
            except ValueError as exc:
                raise ConsoleError(str(exc)) from None
        review_path = review_path_for_klasse(class_)
        candidate_url = url or live_url or ""
        if review_path == "boom" and is_live_rest_url(candidate_url):
            if data is None or is_live_rest_sole_source(
                data=data or b"",
                live_url=candidate_url,
                filename=filename or "",
            ):
                raise ConsoleError("live_rest_not_sole_source")
        if url:
            data, fetched_type, fetched_name = self.url_fetcher(url)
            filename = filename or fetched_name
            content_type = content_type or fetched_type
        if data is None:
            raise ConsoleError("official_file_or_url_required")
        filename = normalize_upload_filename(filename)
        if review_path == "boom" and review_policy is not None and data.startswith(b"%PDF-"):
            kind = classify_official_file(data, filename, content_type)
        elif review_path == "boom":
            freeze_errors = boom_freeze_errors(
                data=data,
                filename=filename,
                live_url=live_url or url or "",
            )
            if "story_html_alone_insufficient" in freeze_errors:
                raise ConsoleError("story_html_alone_insufficient")
            if "live_rest_sole_source" in freeze_errors:
                raise ConsoleError("live_rest_not_sole_source")
            if freeze_errors:
                raise ConsoleError(freeze_errors[0])
            kind = "boom"
        elif review_policy is not None and not boom_freeze_errors(data=data, filename=filename, live_url=live_url or ""):
            kind = "boom"
        else:
            kind = classify_official_file(data, filename, content_type)
        if url and kind == "html":
            raise ConsoleError("live_url_html_not_allowed")
        digest = safe_path_token(sha256_bytes(data), pattern=STORE_DIGEST_RE)
        ingest_command = None
        if command_id is not None:
            if not command_id.strip() or len(command_id) > 128:
                raise ConsoleError("ingest_command_invalid")
            from src.integrity_kernel import stable_hash
            ingest_command = {"id": command_id, "actor_id": actor_id,
                "payload_hash": stable_hash({"digest": digest, "filename": filename, "kind": kind,
                    "title": title.strip(), "version": source_version, "date": source_date,
                    "class": class_, "family": family_hook, "reviewers": reviewers, "policy": review_policy,
                    "review_configuration": review_configuration,
                    "source_status": source_status, "live_url": live_url or url or "", "ingest_kind": ingest_kind,
                    "replaces_snapshot_id": replaces_snapshot_id, "revision_reason": revision_reason})}
            identity_hash = stable_hash({"actor_id": actor_id, "command_id": command_id})
            command_snapshot = f"snap-{identity_hash[:16]}-{identity_hash[16:24]}"
            try:
                prior = self._envelope(command_snapshot)
            except ConsoleError as exc:
                if exc.code != "unknown_snapshot":
                    raise
                prior = None
            if prior is not None:
                if prior.get("ingest_command") != ingest_command:
                    raise ConsoleError("ingest_command_conflict")
                return self._durable_receipt(prior) if _receive_only else self._receipt(prior)
        immutable_locator = None
        if self.immutable_source_store is not None:
            try:
                immutable_locator = self.immutable_source_store.store_verified(
                    data=data,
                    sha256=digest,
                    filename=filename,
                )
            except (G2SourceStoreError, ValueError) as exc:
                raise ConsoleError("immutable_source_storage_failed") from exc
        stored_path = safe_path_under(self.source_store, digest, filename)
        stored_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(stored_path, data)
        locator = immutable_locator or f"g0-local:sources/private/{digest}/{filename}"
        snapshot_id = command_snapshot if ingest_command else f"snap-{digest[:16]}-{uuid.uuid4().hex[:8]}"
        document_id = f"console-{_slug(family_hook)}-{_slug(title)}-{_slug(source_version)}-{digest[:8]}"
        source_id = f"src-{digest[:16]}"
        previous = None
        if ingest_kind == "new_version":
            if not replaces_snapshot_id:
                raise ConsoleError("replaces_snapshot_id_required")
            previous = self._envelope(replaces_snapshot_id)
            if review_policy is not None and document_id == previous["document_id"]:
                document_id = f"{document_id}-revision-{snapshot_id[5:]}"

        envelope = {
            "snapshot_id": snapshot_id,
            "source_id": source_id,
            "document_id": document_id,
            "sha256": digest,
            "locator": locator,
            "binary_path": str(stored_path.resolve()),
            "immutable_storage_locator": immutable_locator,
            "state": CAPTURED,
            "publication_eligibility": (
                "eligible_for_transform_and_review"
                if immutable_locator
                else "blocked_pending_immutable_storage"
            ),
            "content_kind": kind,
            "ingest_kind": ingest_kind,
            "title": title.strip(),
            "version": source_version,
            "date": source_date,
            "live_url": live_url or url or "",
            "class": class_,
            "family": family_hook,
            "named_reviewers": reviewers,
            "uploader_account_id": actor_id,
            "source_declaration": {"status": source_status, "declared_by": actor_id, "declared_at": utc_now()},
            "is_live_capture": ingest_kind == "new",
            "replaces_snapshot_id": replaces_snapshot_id,
            "revision_reason": revision_reason,
            "object_diff": None,
            "acquired_at": utc_now(),
            "console_version": CONSOLE_VERSION,
        }

        if ingest_command:
            envelope["ingest_command"] = ingest_command
        if review_policy is not None:
            envelope["review_policy"] = deepcopy(review_policy)
        if review_configuration is not None:
            envelope["review_configuration"] = deepcopy(review_configuration)
        elif review_policy is not None:
            # H2 2b-2: gedrag volgt de policy-mapping (H2-1); de herkomst MOET zichtbaar zijn.
            envelope["configuration_source"] = "legacy_policy_mapping"
        if _receive_only:
            if operational_admission:
                envelope["processing_storage"]="task-v1"
            # Durable receipt is a separate command. No extractor/provider has
            # run, and no attempt is implicitly authorized by receiving bytes.
            envelope["received_source"] = {"filename": filename, "bytes": len(data)}
            if class_ == "beslisboom":
                from src.vorming.human_annotation_decision_tree_v1 import ROUTE
                envelope["received_source"]["formation_route"] = ROUTE
            envelope["publication_eligibility"] = PRE_REVIEW_BLOCKED
            envelope["processing_blocker"] = PROCESSING_NOT_STARTED
            boundary = _registration_boundary or self._store_write_lock
            with boundary():
                self._reload_store_locked()
                prior = self._envelope(snapshot_id) if snapshot_id in self._envelopes else None
                if prior is not None:
                    if ingest_command and prior.get("ingest_command") == ingest_command:
                        return self._durable_receipt(prior) if _receive_only else self._receipt(prior)
                    raise ConsoleError("ingest_command_conflict")
                self._require_role(actor_id, "researcher")
                if _registration_guard is not None:
                    _registration_guard(envelope)
                try:
                    self._commit_prepared_store(envelopes={snapshot_id: envelope}, objects=(snapshot_id, []),
                                                expected_revision="", snapshot_id=snapshot_id,document_storage_admission=operational_admission)
                except ConsoleError:
                    self._reload_store_locked()
                    prior = self._envelope(snapshot_id) if snapshot_id in self._envelopes else None
                    if ingest_command and prior and prior.get("ingest_command") == ingest_command:
                        return self._durable_receipt(prior) if _receive_only else self._receipt(prior)
                    raise
            return self._durable_receipt(self._envelope(snapshot_id))
        attempt_id = None
        attempt_deadline = None
        initial_eligibility = envelope["publication_eligibility"]
        expected_revision = None
        if self._bounded_semantic_preparation(kind, class_):
            from src.vorming.processing_retry_v1 import reserve, now
            limits = self._processing_limits()
            attempt_deadline = time.monotonic() + limits.attempt
            with self._store_write_lock():
                self._reload_store_locked()
                prior = self._envelope(snapshot_id) if snapshot_id in self._envelopes else None
                if prior is not None:
                    if ingest_command and prior.get("ingest_command") == ingest_command:
                        return self._durable_receipt(prior) if _receive_only else self._receipt(prior)
                    raise ConsoleError("ingest_command_conflict")
                expected_revision = (self.workflow_document_store.revision_for_rows([])
                                     if getattr(self, "workflow_document_store", None) is not None else "")
                envelope["publication_eligibility"] = PRE_REVIEW_BLOCKED
                envelope["processing_blocker"] = PROCESSING_IN_PROGRESS
                from src.vorming.source_selection_v1 import active_configuration
                envelope["processing_configuration"] = active_configuration(self)
                attempt, _ = reserve(envelope, command_id=uuid.uuid4().hex, actor_id=actor_id,
                    revision=expected_revision, clock=now(), limits=limits, kind="ingest")
                attempt["processing_configuration"] = deepcopy(envelope["processing_configuration"])
                attempt_id = attempt["attempt_id"]
                try:
                    # Existing create-if-absent CAS/advisory lock also protects
                    # reservation when another runtime has a different file lock.
                    self._commit_prepared_store(envelopes={snapshot_id:envelope}, objects=(snapshot_id, []),
                                                expected_revision="", snapshot_id=snapshot_id)
                except ConsoleError:
                    self._reload_store_locked()
                    prior = self._envelope(snapshot_id) if snapshot_id in self._envelopes else None
                    if ingest_command and prior and prior.get("ingest_command") == ingest_command:
                        return self._durable_receipt(prior) if _receive_only else self._receipt(prior)
                    raise
                expected_revision = self.objects_revision(snapshot_id)
            expected_envelope = deepcopy(self._envelope(snapshot_id))
        with self._source_attempt_failure(snapshot_id, attempt_id):
            processing_started = quality_instant()
            try:
                fragments, spec = self._fragments_and_spec(
                    kind,
                    stored_path,
                    data=data,
                    document_id=document_id,
                    source_id=source_id,
                    title=title.strip(),
                    family=family_hook,
                    class_=class_,
                    formation_context=build_formation_context(self, envelope=envelope,
                        actor_id=actor_id, expected_revision=expected_revision,
                        attempt=attempt if attempt_id else None, deadline=attempt_deadline,
                        expected_envelope=expected_envelope if attempt_id else None),
                )
            except ConsoleError as exc:
                if not exc.code.startswith(("pre_review_llm_", "docling_")):
                    raise
                if attempt_id:
                    self._record_processing_failure(snapshot_id, attempt_id, exc)
                    return self._receipt(self._envelope(snapshot_id))
                blocked_envelope = deepcopy(envelope)
                blocked_envelope["publication_eligibility"] = PRE_REVIEW_BLOCKED
                blocked_envelope["processing_blocker"] = exc.code
                record_processing(blocked_envelope, [], fragments=[], replay=None,
                                  started_at=processing_started, outcome="blocked", reason=exc.code)
                self._commit_prepared_store(
                    envelopes={snapshot_id: blocked_envelope},
                    snapshot_id=snapshot_id,
                )
                return self._receipt(blocked_envelope)

            replay_record = spec.pop(SEMANTIC_REPLAY_SPEC_KEY, None)
            if isinstance(replay_record, dict):
                envelope["semantic_replay"] = deepcopy(replay_record)

            manifest = {
                "canonical_source": {
                    "source_id": source_id,
                    "title": title.strip(),
                    "publisher": "V&VN",
                    "source_url": live_url or url or f"urn:vvn:freeze:{digest}",
                    "source_type": "interactive_tree" if kind == "boom" else kind,
                    "source_level": 1,
                    "canonicality": "canonical",
                    "source_checksum": digest,
                    "checksum_algorithm": "sha256",
                    "integrity_status": "verified",
                    "publication_date": source_date,
                    "version": source_version,
                }
            }
            objects = transform_generic(spec, manifest, fragments)
            if review_path == "boom":
                stamp_boom_flags(objects, fragments)
            else:
                objects = apply_admission_gate(
                    objects,
                    klasse=class_,
                    fragments=fragments,
                    document_version=source_version,
                    source_hash=digest,
                )
            objects = apply_passage_register(objects)
            if review_policy is not None:
                from src.review.review_policy_v1 import project_policy
                project_policy(objects, review_policy)
            if previous:
                envelope["object_diff"] = self._diff_objects(
                    self.snapshot_objects(previous["snapshot_id"]),
                    objects,
                )
            record_processing(envelope, objects, fragments=fragments, replay=replay_record,
                              started_at=processing_started)
            if attempt_id:
                envelope["quality_processing_runs"][-1]["attempt_id"] = attempt_id
                envelope["publication_eligibility"] = initial_eligibility
                envelope.pop("processing_blocker", None)
            prepared_envelopes = {snapshot_id: envelope}
            if attempt_id:
                from src.workflows.formation_task_store_v1 import FormationTaskStore
                envelope = FormationTaskStore(self.workflow_document_store).activation_envelope(envelope, attempt_id)
                prepared_envelopes[snapshot_id] = envelope
            from src.workflows.review_card_inputs_postgres_v1 import prepare_activation
            review_card_preparation = prepare_activation(getattr(self, 'workflow_document_store', None), envelope, objects, fragments)
            try:
                transaction = self._reprocessing_transaction(snapshot_id) if attempt_id else self._store_write_lock()
                with transaction:
                    if attempt_id:
                        from src.vorming.processing_retry_v1 import assert_active, finish, attach_transport, now
                        assert_active(self._envelope(snapshot_id), attempt_id, now())
                        if time.monotonic() >= attempt_deadline:
                            raise ConsoleError("processing_attempt_expired")
                        self._assert_source_work_unchanged(expected_envelope, expected_revision, "published_objects_must_not_be_rewritten")
                        self._require_role(actor_id, "researcher")
                        self._verified_source_bytes(expected_envelope)
                        assert_active(self._envelope(snapshot_id), attempt_id, now())
                        if time.monotonic() >= attempt_deadline:
                            raise ConsoleError("processing_attempt_expired")
                        from src.vorming.attempt_diagnostics_v1 import merge_diagnostics
                        merge_diagnostics(envelope, self._envelope(snapshot_id))
                        finish(envelope, attempt_id, state="succeeded", budget_aware=True)
                        attach_transport(next(a for a in envelope["processing_attempts"] if a["attempt_id"] == attempt_id),
                                         (replay_record or {}).get("provider_evidence", {}).get("transport", {}))
                    self._commit_prepared_store(
                        objects=(snapshot_id, objects), envelopes=prepared_envelopes,
                        expected_revision=expected_revision if attempt_id else "" if ingest_command else None,
                        review_card_preparation=review_card_preparation,
                        formation_activation_ref=(next(reversed(envelope.get('processing_attempts') or []), {}).get('diagnostic') or {}).get('formation_evidence_ref'),
                    )
            except ConsoleError:
                if not ingest_command or attempt_id:
                    raise
                try:
                    prior = self._envelope(snapshot_id)
                except ConsoleError as exc:
                    if exc.code != "unknown_snapshot":
                        raise
                    prior = None
                if prior and prior.get("ingest_command") == ingest_command:
                    return self._durable_receipt(prior) if _receive_only else self._receipt(prior)
                raise
            return self._receipt(envelope)

    def create_review_successor(self, **command: Any) -> dict[str, Any]:
        from src.review.decision_successor_v1 import execute
        return execute(self, **command)

    def _durable_receipt(self, envelope):
        """Confirm receipt bytes and local registration before acknowledging.

        PostgreSQL's transaction is the registration authority in production;
        local compatibility explicitly syncs the atomic files and directories.
        If syncing fails after registration, an identical retry reconfirms it.
        This does not alter shared review-write or rollback semantics.
        """
        source, _ = self._verified_source_bytes(envelope)
        if self.immutable_source_store is not None:
            # Read back authority, even when a matching filesystem cache exists.
            try:
                durable = self.immutable_source_store.load_verified(envelope["immutable_storage_locator"])
            except (G2SourceStoreError, ValueError) as exc:
                raise ConsoleError("immutable_source_recovery_failed") from exc
            if sha256_bytes(durable) != envelope["sha256"]:
                raise ConsoleError("immutable_source_recovery_failed")
            return self._receipt(envelope)
        with self._store_write_lock():
            paths = [source]
            for path in paths:
                with path.open("rb") as stored:
                    os.fsync(stored.fileno())
            for directory in {p.parent for p in paths} | {self.source_store, self.runtime}:
                descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
        return self._receipt(envelope)

    def receive_source(self, **command: Any) -> dict[str, Any]:
        """Receive immutable bytes and registration without source selection."""
        return self.ingest(**command, _receive_only=True)

    def reserve_source_selection(self, *, actor_id, snapshot_id, command_id, expected_revision):
        """Short durable reservation, shared by HTTP and synchronous workers."""
        from src.vorming.source_selection_v1 import reserve_selection
        result = reserve_selection(self, actor_id=actor_id, snapshot_id=snapshot_id,
                                   command_id=command_id, expected_revision=expected_revision)
        from src.vorming.processing_trace_v1 import observe
        observe('processing_reserved' if result[1] else 'processing_command_reused', snapshot_id, result[0])
        return result

    def execute_source_selection(self, *, actor_id, snapshot_id, attempt, _dispatch_stop=None):
        from datetime import datetime
        from src.vorming.processing_retry_v1 import now
        if attempt.get("dispatch"):
            from src.vorming.source_processing_dispatch_v1 import claim
            attempt = claim(self, snapshot_id=snapshot_id, attempt_id=attempt["attempt_id"],
                            actor_id=actor_id, stop_event=_dispatch_stop)
            if attempt is None:
                return self._receipt(self._envelope(snapshot_id))
        from src.vorming.processing_document_budget_v1 import document_scoped
        deadline_at = datetime.fromisoformat(attempt["expires_at"])
        if document_scoped(attempt):
            deadline_at = min(deadline_at, datetime.fromisoformat(attempt["dispatch"]["worker_expires_at"]))
        remaining = (deadline_at - now()).total_seconds()
        from src.vorming.worker_handover_v1 import worker_execution
        with worker_execution(_dispatch_stop, console=self, sid=snapshot_id, attempt=attempt):
            return self._execute_source_attempt(actor_id=actor_id, snapshot_id=snapshot_id,
                                               attempt=attempt, deadline=time.monotonic() + remaining)

    def _processing_limits(self):
        from src.vorming.bounded_model_call_v1 import ModelCallLimits
        reader = getattr(self, "_model_call_limits_reader", None)
        return reader() if reader is not None else ModelCallLimits()

    def _bounded_semantic_preparation(self, kind, class_):
        from src.vorming.docling_pdf_v1 import enabled
        if kind == "pdf" and enabled():
            return True
        if not getattr(self, "_pre_review_semantic_bound", False):
            return False
        return kind in {"html", "pdf", "boom"}  # every supported source gets a model proposal

    def _formation_envelope(self, snapshot_id, *, envelope=None):
        header = self._envelope(snapshot_id) if envelope is None else envelope
        if '_document_inputs' not in header:
            return header
        return self.workflow_document_store.formation_input(header)

    def _tree_envelope(self,snapshot_id, *, envelope=None, prepared=None):
        header=self._envelope(snapshot_id) if envelope is None else envelope
        if prepared is not None and '_document_inputs' in header:
            from src.workflows.processing_archives_v1 import source_binding
            if (header['_document_inputs'].get('tree')!=(prepared.get('_document_inputs') or {}).get('tree')
                    or source_binding(header)!=source_binding(prepared)):
                raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
            return {**header,'decision_graph_evidence':prepared['decision_graph_evidence']}
        if '_document_inputs' not in header or 'decision_graph_evidence' in header:
            return header
        from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
        try:
            if (header['_document_inputs'].get('formation_variant') == 'human'
                    and header['_document_inputs'].get('tree')):
                return self.workflow_document_store.tree_input(header, fields=('decision_graph_evidence','decision_tree_formation'))
            return self.workflow_document_store.tree_input(header)
        except WorkflowDocumentStoreError as error:
            raise ConsoleError('workflow_document_unavailable',str(error)) from error

    def _processing_command_envelope(self, snapshot_id, *, command_id=None, attempt_id=None):
        header=self._envelope(snapshot_id)
        if '_document_inputs' not in header:
            return header
        return self.workflow_document_store.processing_command_input(header,command_id=command_id,attempt_id=attempt_id)

    def _processing_history_envelope(self, snapshot_id):
        header=self._envelope(snapshot_id)
        if '_document_inputs' not in header:
            return header
        return self.workflow_document_store.processing_history_input(snapshot_id)

    def _processing_envelope(self, snapshot_id, *, command_id=None, attempt_id=None):
        reads = self._document_reads()
        if (reads is not None and command_id is None and attempt_id is None
                and snapshot_id in reads.processing_inputs):
            return reads.processing_inputs[snapshot_id]
        header = self._formation_envelope(snapshot_id)
        if '_document_inputs' not in header:
            return header
        return self.workflow_document_store.processing_command_input(header,command_id=command_id,attempt_id=attempt_id)

    @diagnostic_phase("processing_status")
    def processing_status(self, snapshot_id: str, *, actor_id: str | None = None,
                          formation_fragments=None) -> dict[str, Any]:
        """Actuele detailcontrole; compacte overzichten gebruiken eigen expliciete invoer."""
        from src.vorming.processing_retry_v1 import status
        envelope=self._processing_envelope(snapshot_id)
        if actor_id is not None:
            from src.vorming.source_selection_v1 import authorize
            authorize(self, actor_id, envelope)
        result = status(envelope, policy=self._processing_limits())
        if (self.snapshot_is_published(snapshot_id)
                or self._read_current_objects(snapshot_id)
                or self.object_review_bindings(snapshot_id, objects=self._read_current_objects(snapshot_id))):
            result["retry_allowed"] = False
        from src.vorming.recoverable_formation_v1 import incomplete
        stored_incomplete = incomplete(envelope)
        if not stored_incomplete:
            # Zonder opgeslagen open vorming is de diepe controle identiek
            # (``incomplete`` eindigt dan direct op False).
            result["formation_incomplete"] = stored_incomplete
            result["formation_checked"] = not stored_incomplete
        else:
            objects = self._read_current_objects(snapshot_id)
            if formation_fragments is None:
                from src.vorming.source_preparation_context_v1 import stored_extraction
                try:
                    formation_fragments = self._prepared_review_source(envelope)
                    if formation_fragments is None:
                        formation_fragments = stored_extraction(envelope)
                except ConsoleError:
                    formation_fragments = None
            result["formation_incomplete"] = incomplete(envelope, objects=objects,
                bindings=self.object_review_bindings(snapshot_id, objects=objects),
                fragments=formation_fragments)
            result["formation_checked"] = True
        evidence = (envelope.get("semantic_replay") or {}).get("provider_evidence") or {}
        result["formation_state"] = "pending" if result["formation_incomplete"] else "complete"
        if evidence.get("task_policy"):
            from src.vorming.bounded_formation_v1 import formation_progress as project_formation_progress
            result["formation_progress"] = deepcopy(
                evidence.get("formation_progress") or project_formation_progress(evidence)
            )
        else:
            result["formation_progress"] = {}
        if envelope.get("processing_storage") == "task-v1":
            latest = next(reversed(envelope.get("processing_attempts") or []), {})
            reference = (latest.get("diagnostic") or {}).get("validator_input_ref")
            if reference:
                from src.workflows.formation_task_store_v1 import FormationTaskStore
                result["formation_progress"] = FormationTaskStore(self.workflow_document_store).progress(reference["context_id"], attempt=latest)
                # A successful activation can contain independent review work
                # and unresolved source findings. Attempt success is not closure.
                activated = bool(envelope.get("semantic_replay")) and latest.get("state") in {"succeeded", "incomplete_budget"}
                result["formation_incomplete"] = result["formation_incomplete"] or not activated
                result["formation_state"] = "pending" if result["formation_incomplete"] else "complete"
                result["formation_checked"] = bool(envelope.get("semantic_replay")) or not result["formation_incomplete"]
        from src.vorming.source_selection_v1 import resume_contract_current
        result["resume_allowed"] = bool(self._can_resume_formation(snapshot_id,envelope=envelope)
            and resume_contract_current(envelope) and result["state"] != "running"
            and (result["retry_attempts_used"] < result["max_attempts"] or result["recovery_available"])
            and result["reason_code"] not in {"processing_retry_cooldown", "processing_structural_limit"})
        return result

    def _read_current_objects(self, snapshot_id: str, *, envelope=None) -> list[dict[str, Any]]:
        """Borrow operation-owned immutable inputs for pure domain calculations.

        Public snapshot_objects keeps its detached caller copy. Commands never
        borrow these rows; remember=True always loads/pins current working data.
        """
        command = active_review_command(self, snapshot_id)
        if command is not None:
            if envelope is not None and str(envelope.get('snapshot_id') or '') != snapshot_id:
                raise ConsoleError('unknown_snapshot')
            return list(command.current_objects)
        if envelope is None:
            self._envelope(snapshot_id)
        elif str(envelope.get("snapshot_id") or "") != snapshot_id:
            raise ConsoleError("unknown_snapshot")
        reads = self._document_reads()
        def current():
            documents = getattr(self, 'workflow_document_store', None)
            if documents is not None and hasattr(documents, 'current_document_objects'):
                try:
                    return documents.current_document_objects(snapshot_id)
                except Exception as exc:
                    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
                    if isinstance(exc, WorkflowDocumentStoreError):
                        raise ConsoleError('workflow_document_unavailable') from exc
                    raise
            return current_revisions(self._load_objects(snapshot_id, remember=False), snapshot_id=snapshot_id)
        if reads is None:
            return current()
        if snapshot_id not in reads.current_objects:
            reads.current_objects[snapshot_id] = current()
        return reads.current_objects[snapshot_id]

    def _can_resume_formation(self, snapshot_id, *, envelope=None):
        from src.vorming.recoverable_formation_v1 import incomplete, VERSION
        from src.vorming.bounded_formation_v1 import VERSION as TASK_VERSION
        from src.review.source_context_review_v1 import ROLE_KEY, LINKS_KEY
        envelope = self._processing_envelope(snapshot_id) if envelope is None else envelope
        from src.vorming.prose_transition_v1 import current
        if current(envelope) is not None:
            return False
        if envelope.get("processing_storage") == "task-v1" and any(
                (a.get("diagnostic") or {}).get("validator_input_ref") for a in envelope.get("processing_attempts") or []):
            latest = next(reversed(envelope.get("processing_attempts") or []), {})
            contract = ((latest.get("diagnostic") or {}).get("semantic_identity") or {}).get("components", {}).get("semantic_contract_version", "")
            pending = bool((latest.get("diagnostic") or {}).get("validator_input_ref")
                and (latest.get("state") != "succeeded" or incomplete(envelope))
                and VERSION in contract and TASK_VERSION in contract)
        else:
            contract = ((envelope.get("semantic_replay") or {}).get("identity") or {}).get("components", {}).get("semantic_contract_version", "")
            pending = incomplete(envelope) and VERSION in contract and TASK_VERSION in contract
        # Legacy partial activation may have left unreviewed objects before
        # cutover. Preserve the existing human-work guard for both formats.
        return bool(pending
            and not self.snapshot_is_published(snapshot_id)
            and not self.object_review_bindings(snapshot_id)
            and not any(((row.get("governance") or {}).get("validation_status") not in {None, "needs_review"}
                     and not ((row.get("governance") or {}).get("validation_status") == "superseded"
                              and (lineage_evidence(row) or {}).get("reason") == "same-source candidate retirement"))
                or ROLE_KEY in (row.get("metadata") or {}) or LINKS_KEY in (row.get("metadata") or {})
                    or ((row.get("metadata") or {}).get("passage_register") or {}).get("source") == "review"
                for row in self._read_current_objects(snapshot_id)))

    def resume_formation(self, *, actor_id, snapshot_id, command_id, expected_revision):
        """Resume open producer work; reviewed/published work requires successor."""
        from src.vorming.processing_retry_v1 import reserve, now
        limits = self._processing_limits()
        deadline = time.monotonic() + limits.attempt
        with self._reprocessing_transaction(snapshot_id):
            envelope = deepcopy(self._processing_command_envelope(snapshot_id,command_id=command_id))
            from src.vorming.source_selection_v1 import authorize
            authorize(self, actor_id, envelope)
            from src.vorming.human_annotation_decision_tree_v1 import require_annotation_command
            require_annotation_command(envelope)
            duplicate = next((a for a in envelope.get("processing_attempts", []) if a["command_id"] == command_id), None)
            if duplicate is None:
                if not self._can_resume_formation(snapshot_id):
                    raise ConsoleError("pre_review_retry_existing_work")
                if self.objects_revision(snapshot_id) != expected_revision:
                    raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=self.objects_revision(snapshot_id))
                from src.vorming.source_selection_v1 import assert_resume_configuration
                envelope["processing_configuration"] = assert_resume_configuration(self, envelope)
            attempt, fresh = reserve(envelope, command_id=command_id, actor_id=actor_id,
                revision=expected_revision, clock=now(), limits=limits, kind="resume")
            if fresh:
                attempt["processing_configuration"] = deepcopy(envelope["processing_configuration"])
            self._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
        if not fresh:
            if attempt["kind"] != "resume" or attempt["expected_revision"] != expected_revision:
                raise ConsoleError("processing_command_conflict")
            if attempt["state"] in {"succeeded", "incomplete_budget"}:
                return self._receipt(envelope)
            raise ConsoleError("processing_attempt_in_progress" if attempt["state"] == "running"
                               else attempt.get("error_code") or "processing_dependency_failed")
        return self._execute_source_attempt(actor_id=actor_id, snapshot_id=snapshot_id, attempt=attempt, deadline=deadline)

    @contextmanager
    def _reprocessing_transaction(self, snapshot_id: str) -> Iterator[None]:
        # Local single-worker compatibility uses the existing durable file boundary;
        # production PostgreSQL overrides this with its existing row transaction.
        with self._store_write_lock():
            self._reload_store_locked()
            self._processing_command_envelope(snapshot_id)
            yield

    def _diagnostic_writer(self, snapshot_id, attempt_id):
        if not attempt_id:
            return None
        from src.vorming.formation_checkpoint_v1 import task_checkpoint_writer
        targeted = task_checkpoint_writer(self, snapshot_id, attempt_id)
        if targeted is not None:
            return targeted
        def write(phase, values):
            from src.vorming.processing_retry_v1 import assert_active, now
            from src.vorming.attempt_diagnostics_v1 import checkpoint
            from src.vorming.source_selection_v1 import authorize
            with self._reprocessing_transaction(snapshot_id):
                # Command reads already own detached decoded JSON.
                current = self._processing_command_envelope(snapshot_id)
                active = assert_active(current, attempt_id, now())
                authorize(self, active["actor_id"], current)
                checkpoint(active, phase, values)
                try:
                    self._commit_prepared_store(envelopes={snapshot_id: current}, snapshot_id=snapshot_id)
                except Exception as error:
                    raise ConsoleError("processing_diagnostic_write_failed") from error
            from src.vorming.processing_trace_v1 import observe
            observe('processing_checkpoint', snapshot_id, active, phase=phase)
        return write

    def authorize_processing_recovery(self, *, actor_id, snapshot_id, reason, build_attempt_id=None):
        """One grant per blocked snapshot; consumption belongs to reservation."""
        from src.vorming.processing_retry_v1 import now, expire_running, status as processing_retry_status
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ConsoleError("processing_recovery_reason_required")
        with self._reprocessing_transaction(snapshot_id):
            account = self._account(actor_id, current=True)
            if account.get("retirement"):
                raise ConsoleError("not_authenticated")
            if "publisher" not in account["roles"]:
                raise ConsoleError("publisher_role_required")
            envelope = deepcopy(self._processing_command_envelope(snapshot_id))
            if actor_id not in envelope.get("named_reviewers", []) and actor_id != envelope.get("uploader_account_id"):
                raise ConsoleError("reviewer_not_named_on_snapshot")
            if self.snapshot_is_published(snapshot_id):
                raise ConsoleError("published_objects_must_not_be_rewritten")
            objects, revision = self.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
            if build_attempt_id is not None:
                from src.vorming.human_annotation_recovery_v1 import current_build_stop
                from src.workflows.workflow_transaction_v1 import workflow_transaction_connection
                con = workflow_transaction_connection()
                if con is None or not current_build_stop(con, snapshot_id, build_attempt_id):
                    raise ConsoleError("processing_recovery_not_required")
            elif (not self._can_resume_formation(snapshot_id)
                    and (envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED or objects
                         or self._bindings.get(snapshot_id))):
                raise ConsoleError("pre_review_retry_existing_work")
            expire_running(envelope, now())
            attempts = envelope.get("processing_attempts") or []
            if attempts and attempts[-1].get("error_code") in {"pre_review_llm_input_limit_exceeded", "pre_review_llm_output_limit_exceeded"}:
                raise ConsoleError("processing_structural_limit")
            retry_policy = self._processing_limits()
            retry_status = processing_retry_status(envelope, policy=retry_policy)
            if retry_status["retry_attempts_used"] < retry_policy.max_attempts or any(a["state"] == "running" for a in attempts):
                raise ConsoleError("processing_recovery_not_required")
            if envelope.get("processing_recovery"):
                raise ConsoleError("processing_recovery_already_authorized")
            grant = {"authorization_id": "pra_" + uuid.uuid4().hex, "actor_id": actor_id,
                     "reason": reason.strip(), "authorized_at": now().isoformat(),
                     "source_hash": envelope["sha256"], "source_version": envelope["version"],
                     "revision": revision, "consumed_by": None}
            envelope["processing_recovery"] = grant
            self._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
            return deepcopy(grant)

    def account_source_page(self, *, actor_id, snapshot_id, page, category, note):
        """Record why one unresolved source page holds no knowledge content.

        Append-only and bound to the page's exact current findings and source
        hash. Extraction then leaves that page out whole; a changed finding is
        unresolved again. Only before any candidate exists, so no formed work
        silently loses or gains source.
        """
        from src.vorming.docling_contract_v1 import PAGES_UNRESOLVED
        from src.vorming.processing_retry_v1 import now
        from src.vorming.source_selection_v1 import authorize
        if category not in SOURCE_PAGE_ACCOUNTING_CATEGORIES:
            raise ConsoleError("source_page_accounting_category_invalid")
        if not isinstance(note, str) or not 10 <= len(note.strip()) <= 500:
            raise ConsoleError("source_page_accounting_note_required")
        with self._reprocessing_transaction(snapshot_id):
            envelope = deepcopy(self._processing_command_envelope(snapshot_id))
            authorize(self, actor_id, envelope)
            if self.snapshot_is_published(snapshot_id):
                raise ConsoleError("published_objects_must_not_be_rewritten")
            objects, _ = self.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
            if objects:
                raise ConsoleError("source_page_accounting_requires_unformed_source")
            attempts = envelope.get("processing_attempts") or []
            latest = attempts[-1] if attempts else {}
            if latest.get("state") != "failed" or latest.get("error_code") != PAGES_UNRESOLVED:
                raise ConsoleError("source_page_accounting_not_required")
            finding = next((row for row in (latest.get("diagnostic") or {}).get("page_findings") or []
                            if row.get("page") == page), None)
            if finding is None:
                raise ConsoleError("source_page_accounting_not_required")
            accountings = envelope.setdefault("source_page_accountings", [])
            if any(row["page"] == page and row["reasons"] == finding["reasons"]
                   and row["source_sha256"] == envelope["sha256"] for row in accountings):
                raise ConsoleError("source_page_accounting_already_recorded")
            row = {"accounting_id": "spa_" + uuid.uuid4().hex, "page": page,
                   "reasons": list(finding["reasons"]), "source_sha256": envelope["sha256"],
                   "attempt_id": latest["attempt_id"], "category": category, "note": note.strip(),
                   "actor_id": actor_id, "recorded_at": now().isoformat()}
            accountings.append(row)
            self._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
            return deepcopy(row)

    def _record_processing_failure(self, snapshot_id, attempt_id, error, *, claim_token=None):
        from src.vorming.processing_retry_v1 import KEY, finish
        from src.vorming.formation_checkpoint_v1 import record_task_failure
        handled = record_task_failure(self,snapshot_id,attempt_id,error,claim_token=claim_token)
        if handled:
            return handled
        with self._reprocessing_transaction(snapshot_id):
            current = deepcopy(self._processing_command_envelope(snapshot_id))
            active = next(a for a in current[KEY] if a["attempt_id"] == attempt_id)
            if active["state"] == "running":
                finish(current, attempt_id, state="failed", error=error)
                if active.get("kind") == "ingest" and (current.get("processing_blocker") == "pre_review_llm_processing_in_progress"
                        or current.get("received_source")) and not self.snapshot_objects(snapshot_id):
                    current["processing_blocker"] = active["error_code"]
                    record_processing(current, [], fragments=[], replay=None, started_at=active["started_at"],
                                      outcome="blocked", reason=active["error_code"])
                self._commit_prepared_store(envelopes={snapshot_id:current}, snapshot_id=snapshot_id)

        from src.vorming.processing_trace_v1 import observe
        observe('processing_finished', snapshot_id, active)

    @contextmanager
    def _source_attempt_failure(self, snapshot_id, attempt_id, *, claim_token=None):
        try:
            yield
        except Exception as error:
            from src.vorming.worker_handover_v1 import WorkerHandover
            if isinstance(error, WorkerHandover):
                return
            if attempt_id is not None:
                if self._record_processing_failure(snapshot_id, attempt_id, error,claim_token=claim_token) == "handover":
                    return
            raise

    def _execute_source_attempt(self, *, actor_id, snapshot_id, attempt, deadline):
        from src.vorming.processing_retry_v1 import assert_active, now
        from src.vorming.source_selection_v1 import authorize
        # Denial precedes the failure recorder: a forged or revoked caller must
        # not claim/fail another actor's accepted attempt.
        with self._reprocessing_transaction(snapshot_id):
            current = self._processing_command_envelope(snapshot_id)
            authorize(self, actor_id, current)
            stored = assert_active(current, attempt["attempt_id"], now())
            if (current.get("processing_storage") == "task-v1"
                    and (stored.get("dispatch") or {}).get("token") != (attempt.get("dispatch") or {}).get("token")):
                raise ConsoleError("processing_command_conflict")
            if stored["actor_id"] != actor_id or any(
                attempt.get(key) != stored.get(key) for key in
                ("actor_id", "source_hash", "source_version", "expected_revision",
                 "command_id", "kind", "processing_configuration", "annotation_seal_id", "producer_contract")
            ):
                raise ConsoleError("processing_command_conflict")
        with self._source_attempt_failure(snapshot_id, attempt["attempt_id"],claim_token=(attempt.get("dispatch") or {}).get("token")):
            if attempt.get('kind') in {'human_annotation_source', 'human_annotation_build'}:
                if attempt['kind'] == 'human_annotation_source':
                    from src.vorming.human_annotation_source_v1 import execute
                else:
                    from src.vorming.human_annotation_build_v1 import execute
                result = execute(self, actor_id=actor_id, snapshot_id=snapshot_id, attempt=attempt, deadline=deadline)
                # Success is observed like a failure; the trace otherwise never sees it end.
                from src.vorming.processing_trace_v1 import observe
                finished = next((row for row in self._processing_history_envelope(snapshot_id).get('processing_attempts') or []
                                 if row['attempt_id'] == attempt['attempt_id']), attempt)
                observe('processing_finished', snapshot_id, finished)
                return result
            if attempt.get("processing_configuration"):
                from src.vorming.source_selection_v1 import configuration
                if attempt["processing_configuration"] != configuration(self):
                    raise ConsoleError("processing_configuration_changed")
            return self.reextract_unpublished(actor_id=actor_id, snapshot_id=snapshot_id,
                 _attempt_id=attempt["attempt_id"], _attempt_deadline=deadline,
                 _claim_token=(attempt.get("dispatch") or {}).get("token"))
        return self._receipt(self._processing_command_envelope(snapshot_id))

    def retry_pre_review(self, *, actor_id: str, snapshot_id: str, command_id: str) -> dict[str, Any]:
        """Retry an empty blocked source without losing evidence or prior work."""
        from src.vorming.processing_retry_v1 import KEY, reserve, now
        limits = self._processing_limits()
        deadline = time.monotonic() + limits.attempt
        with self._reprocessing_transaction(snapshot_id):
            envelope = deepcopy(self._processing_command_envelope(snapshot_id))
            from src.vorming.source_selection_v1 import authorize
            authorize(self, actor_id, envelope)
            from src.vorming.human_annotation_decision_tree_v1 import require_annotation_command
            require_annotation_command(envelope)
            if self.snapshot_is_published(snapshot_id):
                raise ConsoleError("published_objects_must_not_be_rewritten")
            objects, revision = self.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
            duplicate = any(a["command_id"] == command_id for a in envelope.get(KEY, []))
            if not duplicate:
                if envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED:
                    raise ConsoleError("pre_review_reprocess_not_required")
                if objects or self._bindings.get(snapshot_id):
                    raise ConsoleError("pre_review_retry_existing_work")
                # Reservation MOET read the configuration in force now; fail closed if unreadable.
                try:
                    from src.vorming import source_selection_v1
                    envelope["processing_configuration"] = source_selection_v1.configuration(self)
                except Exception as error:
                    raise ConsoleError("processing_configuration_unavailable") from error
            attempt, fresh = reserve(envelope, command_id=command_id, actor_id=actor_id, revision=revision, clock=now(), limits=limits)
            if fresh:  # RESV-1 F3: pin on a NEW attempt only; a returned attempt MAG NIET be overwritten
                if not envelope.get("processing_configuration"):
                    raise ConsoleError("processing_configuration_unavailable")  # fail-closed, before commit
                attempt["processing_configuration"] = deepcopy(envelope["processing_configuration"])
            self._commit_prepared_store(envelopes={snapshot_id: envelope}, snapshot_id=snapshot_id)
        if not fresh:
            if attempt["state"] in {"succeeded", "incomplete_budget"}:
                return self._receipt(envelope)
            if attempt["state"] == "running":
                raise ConsoleError("processing_attempt_in_progress")
            error = ConsoleError(attempt["error_code"], attempt.get("validation_code") or attempt["error_code"])
            error.pre_review_diagnostics = {"reference": attempt.get("processing_reference"), "reason_code": attempt.get("validation_code")}
            raise error
        return self._execute_source_attempt(actor_id=actor_id, snapshot_id=snapshot_id,
                                            attempt=attempt, deadline=deadline)

    def reextract_unpublished(self, *, actor_id: str, snapshot_id: str, _attempt_id: str | None = None, _attempt_deadline: float | None = None, _claim_token: str | None = None) -> dict[str, Any]:
        """Replace unpublished object identities with a new extract of the same freeze.

        Source hash stays. Published objects MUST NOT be rewritten. MUST NOT hide
        stored fragments in the UI without this extract.
        """
        from src.vorming.source_selection_v1 import authorize
        with self._reprocessing_transaction(snapshot_id):
            envelope = deepcopy(self._processing_command_envelope(snapshot_id,attempt_id=_attempt_id))
            account = authorize(self, actor_id, envelope)
            from src.vorming.human_annotation_decision_tree_v1 import require_annotation_command
            require_annotation_command(envelope)
        if '_document_inputs' in envelope:
            envelope=self.workflow_document_store.processing_execution_input(envelope)
        if _attempt_id is None and envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED:
            return self.retry_pre_review(actor_id=actor_id, snapshot_id=snapshot_id, command_id=uuid.uuid4().hex)
        from src.vorming.decision_tree_route_v1 import has_recorded_route
        if (envelope["class"] == "beslisboom" and not has_recorded_route(envelope)
                and (envelope.get("decision_unit_contract") or "decision_graph" in envelope
                     or self.snapshot_objects(snapshot_id))):
            # Formed under the retired route: re-forming needs an explicit successor revision.
            raise ConsoleError("decision_tree_legacy_route_retired")
        _, expected_revision = self.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
        if _attempt_id is not None:
            from src.vorming.processing_retry_v1 import assert_active, now
            attempt = assert_active(envelope, _attempt_id, now())
            if (envelope.get("processing_storage") == "task-v1"
                    and (attempt.get("dispatch") or {}).get("token") != _claim_token):
                raise ConsoleError("processing_command_conflict")
            if attempt["actor_id"] != actor_id or attempt["source_hash"] != envelope["sha256"]:
                raise ConsoleError("processing_command_conflict")
            if attempt["expected_revision"] != expected_revision:
                raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=expected_revision)
            if (attempt.get("kind", "retry") == "retry" and (envelope.get("publication_eligibility") != PRE_REVIEW_BLOCKED
                    or self.snapshot_objects(snapshot_id) or self._bindings.get(snapshot_id))):
                raise ConsoleError("pre_review_retry_existing_work")
        from src.review.source_context_review_v1 import ROLE_KEY, LINKS_KEY
        if (self._bindings.get(snapshot_id) or
                any(((row.get("governance") or {}).get("validation_status") not in {None, "needs_review"}
                     and not ((row.get("governance") or {}).get("validation_status") == "superseded"
                              and (lineage_evidence(row) or {}).get("reason") == "same-source candidate retirement"))
                    or ROLE_KEY in (row.get("metadata") or {}) or LINKS_KEY in (row.get("metadata") or {})
                    or ((row.get("metadata") or {}).get("passage_register") or {}).get("source") == "review"
                    for row in self.snapshot_objects(snapshot_id))):
            raise ConsoleError("pre_review_retry_existing_work")
        processing_started = quality_instant()
        if self.snapshot_is_published(snapshot_id):
            raise ConsoleError("published_objects_must_not_be_rewritten")
        if _attempt_id is None and self._bounded_semantic_preparation(envelope["content_kind"], envelope["class"]):
            from src.vorming.processing_retry_v1 import reserve, now
            limits = self._processing_limits()
            deadline = time.monotonic() + limits.attempt
            with self._reprocessing_transaction(snapshot_id):
                authorize(self, actor_id, self._envelope(snapshot_id))
                self._assert_source_work_unchanged(envelope, expected_revision, "published_objects_must_not_be_rewritten")
                reserved = deepcopy(self._processing_command_envelope(snapshot_id))
                from src.vorming.source_selection_v1 import active_configuration
                active = active_configuration(self)
                # #630 reconcile: reserve() reads the active configuration; the envelope keeps its own.
                had, previous = "processing_configuration" in reserved, reserved.get("processing_configuration")
                reserved["processing_configuration"] = active
                try:
                    attempt, _ = reserve(reserved, command_id=uuid.uuid4().hex, actor_id=actor_id,
                                         revision=expected_revision, clock=now(), limits=limits, kind="reextract")
                finally:
                    if had:
                        reserved["processing_configuration"] = previous
                    else:
                        reserved.pop("processing_configuration", None)
                attempt["processing_configuration"] = active  # RESV-1: attempt only; envelope unchanged
                self._commit_prepared_store(envelopes={snapshot_id:reserved}, snapshot_id=snapshot_id)
            return self._execute_source_attempt(actor_id=actor_id, snapshot_id=snapshot_id, attempt=attempt, deadline=deadline)
        freeze_path, freeze_bytes = self._verified_source_bytes(envelope)
        fragments, spec = self._fragments_and_spec(
            envelope["content_kind"],
            freeze_path,
            data=freeze_bytes,
            document_id=envelope["document_id"],
            source_id=envelope["source_id"],
            title=envelope["title"],
            family=envelope["family"],
            class_=envelope["class"],
            formation_context=build_formation_context(self, envelope=envelope,
                actor_id=actor_id, expected_revision=expected_revision,
                attempt=attempt if _attempt_id else None, deadline=_attempt_deadline),
        )
        replay_record = spec.pop(SEMANTIC_REPLAY_SPEC_KEY, None)
        manifest = canonical_source_manifest(envelope)
        objects = transform_generic(spec, manifest, fragments)
        if envelope["class"] == "beslisboom":
            stamp_boom_flags(objects, fragments)
        else:
            objects = apply_admission_gate(
                objects,
                klasse=envelope["class"],
                fragments=fragments,
                document_version=envelope["version"],
                source_hash=envelope["sha256"],
            )
        objects = apply_passage_register(objects)
        prepared_envelope = deepcopy(envelope)
        if '_document_inputs' in envelope:
            # Source-only legacy input is a read projection. Committed runs
            # already belong to the archive; this producer emits only its run.
            prepared_envelope.pop('quality_processing_runs',None)
        if envelope.get("review_policy"):
            from src.review.review_policy_v1 import project_policy
            project_policy(objects, envelope["review_policy"])
        if _attempt_id is not None and attempt.get("kind") == "resume":
            from src.vorming.recoverable_formation_v1 import preserve_unchanged
            objects = preserve_unchanged(objects, self.snapshot_objects(snapshot_id))
        if review_path_for_klasse(envelope["class"]) != "boom":
            objects = reprocessed_history(self._load_objects(snapshot_id, remember=False), objects,
                                          snapshot_id=snapshot_id, actor=account["username"])
        if isinstance(replay_record, dict):
            prepared_envelope["semantic_replay"] = deepcopy(replay_record)
        prepared_envelope["state"] = CAPTURED
        prepared_envelope["publication_eligibility"] = (
            "eligible_for_transform_and_review"
            if prepared_envelope.get("immutable_storage_locator")
            else "blocked_pending_immutable_storage"
        )
        prepared_envelope.pop("processing_blocker", None)
        record_processing(prepared_envelope, current_revisions(objects, snapshot_id=snapshot_id), fragments=fragments, replay=replay_record,
                          started_at=processing_started)
        if _attempt_id is not None:
            prepared_envelope["quality_processing_runs"][-1]["attempt_id"] = _attempt_id
        if _attempt_id is not None and attempt.get("kind", "retry") == "retry":
            if not any((obj.get("metadata") or {}).get("admission", {}).get("gate_result") == "allowed"
                       for obj in objects if obj.get("object_type") not in {"document", "heading"}):
                raise ConsoleError("pre_review_no_reviewable_candidates")
            successful_run = prepared_envelope["quality_processing_runs"][-1]
            successful_run["attempt_id"] = _attempt_id
        replaces_snapshot_id = str(prepared_envelope.get("replaces_snapshot_id") or "")
        if replaces_snapshot_id:
            prepared_envelope["object_diff"] = self._diff_objects(
                self.snapshot_objects(replaces_snapshot_id),
                objects,
            )
        from src.workflows.review_card_inputs_postgres_v1 import prepare_activation
        if _attempt_id is not None:
            from src.workflows.formation_task_store_v1 import FormationTaskStore
            prepared_envelope = FormationTaskStore(self.workflow_document_store).activation_envelope(prepared_envelope, _attempt_id)
        review_card_preparation = prepare_activation(getattr(self, 'workflow_document_store', None), prepared_envelope, objects, fragments)
        # Full source/replay/quality preparation is finished before the outer
        # document transaction. The commit receives only refs and observations.
        from src.vorming.bounded_formation_v1 import formation_progress, pending_source_extent
        before_provider=(envelope.get('semantic_replay') or {}).get('provider_evidence') or {}
        after_provider=(prepared_envelope.get('semantic_replay') or {}).get('provider_evidence') or {}
        before_progress=before_provider.get('formation_progress') or formation_progress(before_provider)
        after_progress=after_provider.get('formation_progress') or formation_progress(after_provider)
        before_extent=pending_source_extent(before_provider)
        after_extent=pending_source_extent(after_provider)
        progress_made=bool(after_progress.get('terminal_task_count',0)>before_progress.get('terminal_task_count',0)
            or after_progress.get('pending_task_count',0)<before_progress.get('pending_task_count',0)
            or after_extent['unknown_pending_count']<before_extent['unknown_pending_count']
            or (after_extent['unknown_pending_count']==before_extent['unknown_pending_count']
                and after_extent['pending_source_char_count']<before_extent['pending_source_char_count']))
        replay_for_stop=prepared_envelope.get('semantic_replay') or {}
        stop_input={'semantic_replay':{'identity':{'components':{'semantic_contract_version':
            ((replay_for_stop.get('identity') or {}).get('components') or {}).get('semantic_contract_version')}},
            'provider_evidence':{'formation_incomplete':after_provider.get('formation_incomplete'),
                'supplementary_calls':[{'error_code':c.get('error_code')} for c in
                    [after_provider,*(after_provider.get('supplementary_calls') or [])] if c.get('error_code')]}}}
        if '_document_inputs' in prepared_envelope:
            prepared_envelope=self.workflow_document_store.prepare_producer_inputs(prepared_envelope)
        with self._reprocessing_transaction(snapshot_id):
            self._reload_store_locked()
            if _attempt_id is not None:
                from src.vorming.processing_retry_v1 import assert_active, now
                active = assert_active(self._processing_command_envelope(snapshot_id,attempt_id=_attempt_id), _attempt_id, now())
                if (envelope.get("processing_storage") == "task-v1"
                        and (active.get("dispatch") or {}).get("token") != (attempt.get("dispatch") or {}).get("token")):
                    raise ConsoleError("processing_command_conflict")
                if active["actor_id"] != actor_id or active["source_hash"] != envelope["sha256"] or active.get("source_version", envelope["version"]) != envelope["version"]:
                    raise ConsoleError("processing_command_conflict")
                if _attempt_deadline is not None and time.monotonic() >= _attempt_deadline:
                    raise ConsoleError("processing_attempt_expired")
            self._assert_source_work_unchanged(envelope, expected_revision, "published_objects_must_not_be_rewritten")
            if envelope.get("successor_guard"):
                from src.review.decision_successor_v1 import assert_parent_current
                assert_parent_current(self, envelope)
            self._verified_source_bytes(envelope)
            authorize(self, actor_id, self._envelope(snapshot_id))
            if _attempt_id is not None:
                from src.vorming.source_selection_v1 import configuration
                if attempt.get("processing_configuration") and attempt["processing_configuration"] != configuration(self):
                    raise ConsoleError("processing_configuration_changed")
                from src.vorming.processing_retry_v1 import finish, attach_transport
                assert_active(self._processing_command_envelope(snapshot_id,attempt_id=_attempt_id), _attempt_id, now())
                if _attempt_deadline is not None and time.monotonic() >= _attempt_deadline:
                    raise ConsoleError("processing_attempt_expired")
                from src.vorming.attempt_diagnostics_v1 import merge_diagnostics
                merge_diagnostics(prepared_envelope, self._processing_command_envelope(snapshot_id,attempt_id=_attempt_id))
                finish(prepared_envelope, _attempt_id, state="succeeded", budget_aware=True,formation_input=stop_input)
                stored = next(a for a in prepared_envelope["processing_attempts"] if a["attempt_id"] == _attempt_id)
                if stored.get("kind") == "resume":
                    stored['formation_progress_made']=progress_made
                transport = (replay_record or {}).get("provider_evidence", {}).get("transport", {})
                if (replay_record or {}).get("semantic_execution") == "replay":
                    stored["replayed_call_id"] = transport.get("call_id")
                else:
                    attach_transport(stored, transport)
            self._commit_prepared_store(
                objects=(snapshot_id, objects),
                envelopes={snapshot_id: prepared_envelope},
                bindings={snapshot_id: []},
                expected_revision=expected_revision,
                review_card_preparation=review_card_preparation,
                formation_activation_ref=(next(reversed(prepared_envelope.get('processing_attempts') or []), {}).get('diagnostic') or {}).get('formation_evidence_ref'),
            )
        if _attempt_id is not None:
            from src.vorming.processing_trace_v1 import observe
            observe('processing_finished', snapshot_id, stored)
        return self._receipt(prepared_envelope)

    def _maybe_remove_unpublished_freeze_bytes(self, envelope: dict[str, Any]) -> bool:
        """Remove unshared unpublished source bytes from local cache and immutable storage.

        MUST NOT walk ``/home/data``. MUST NOT rmtree the source store.
        Published snapshots never reach this path.
        """
        digest = safe_path_token(str(envelope["sha256"]), pattern=STORE_DIGEST_RE)
        still_used = any(
            row.get("sha256") == digest and row.get("snapshot_id") != envelope["snapshot_id"]
            for row in self._envelopes.values()
        )
        if still_used:
            return False

        remote_removed = False
        locator = str(envelope.get("immutable_storage_locator") or "").strip()
        immutable = self.immutable_source_store
        if locator and immutable is not None:
            delete_verified = getattr(immutable, "delete_verified", None)
            if callable(delete_verified):
                try:
                    remote_removed = bool(delete_verified(locator))
                except G2SourceStoreError:
                    # Snapshot deletion must not become half-applied because external
                    # source cleanup failed. The orphan remains recoverable/operator-visible.
                    remote_removed = False

        filename = safe_store_filename(Path(str(envelope.get("binary_path") or "")).name)
        stored = safe_path_under(self.source_store, digest, filename)
        local_removed = False
        if stored.is_file():
            stored.unlink()
            local_removed = True
        parent = stored.parent
        try:
            if parent.is_dir() and parent != self.source_store.resolve() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass
        return local_removed or remote_removed

    def _delete_unpublished_snapshot_authority(self, snapshot_id: str) -> None:
        """Delete the workflow-authoritative snapshot when a durable authority is configured."""
        return None

    def delete_unpublished_snapshot(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        confirmed: bool = False,
        confirm_title: str = "",
    ) -> dict[str, Any]:
        """Remove one unpublished captured snapshot from the operations console.

        Whole snapshot only. MUST confirm. MUST type-to-confirm the exact title.
        MUST NOT delete a published projection.
        MUST NOT hide selected objects inside a freeze that stays in Review.
        Four-eyes is not required. Capture is not publication.
        """
        if ".." in snapshot_id or "/" in snapshot_id or "\\" in snapshot_id:
            raise ConsoleError("unknown_snapshot")
        token = safe_snapshot_id(snapshot_id)
        account = self._account(actor_id)
        if _is_forbidden_identity(account["username"]) or _is_forbidden_identity(account["display_name"]):
            raise ConsoleError("forbidden_reviewer_identity")
        if not confirmed:
            raise ConsoleError("delete_confirmation_required")
        with self._store_write_lock():
            self._reload_store_locked()
            envelope = deepcopy(self._envelope(token))
            # D-DEL-1: alleen de rol publisher en de uploader MOETEN verwijderen;
            # elk ander account MAG NIET verwijderen.
            if not unpublished_delete_permitted(account, envelope):
                raise ConsoleError("unpublished_delete_not_permitted")
            result = self._delete_unpublished_snapshot_locked(
                actor_id=actor_id,
                token=token,
                account=account,
                confirm_title=confirm_title,
            )
            # Durable implementations commit before returning. Irreversible source
            # cleanup must never participate in the rollback-capable transition.
            try:
                result["freeze_bytes_removed"] = self._maybe_remove_unpublished_freeze_bytes(envelope)
            except OSError:
                # The document is already deleted; a cache cleanup failure must
                # not report a failed domain transition or resurrect the snapshot.
                result["freeze_bytes_removed"] = False
            return result

    def _delete_unpublished_snapshot_locked(
        self,
        *,
        actor_id: str,
        token: str,
        account: dict[str, Any],
        confirm_title: str,
    ) -> dict[str, Any]:
        envelope = self._envelope(token)
        if self.snapshot_is_published(token):
            raise ConsoleError("published_projection_must_not_be_deleted")
        title = str(envelope["title"])
        if confirm_title != title:
            raise ConsoleError("delete_title_confirmation_required")
        digest = str(envelope["sha256"])
        self._delete_unpublished_snapshot_authority(token)
        self._envelopes.pop(token, None)
        self._bindings.pop(token, None)
        self._save_envelopes()
        self._save_bindings()
        append_event(
            self._ledger_path,
            event_type=UNPUBLISHED_DELETE_EVENT,
            object_id=token,
            object_version=str(envelope.get("version") or ""),
            actor=account["username"],
            details={
                "snapshot_id": token,
                "sha256": digest,
                "title": title,
                "actor_id": actor_id,
                "display_name": account["display_name"],
            },
        )
        return {
            "deleted": True,
            "snapshot_id": token,
            "sha256": digest,
            "title": title,
            "actor": account["username"],
            "freeze_bytes_removed": False,
            "four_eyes_required": False,
            "second_named_reviewer_required": False,
            "capture_is_publication": False,
            "g2": "BLOCKED",
        }

    def _extract(self, kind: str, path: Path, *, document_id: str, source_id: str, deadline=None,
                 assess_pages: bool = False, accounted_pages=None) -> list[dict[str, Any]]:
        if kind == "html":
            return extract_html(path, document_id=document_id, source_id=source_id)
        if kind == "boom":
            return extract_boom_fragments(path.read_bytes(), document_id=document_id, source_id=source_id)
        from src.vorming.docling_pdf_v1 import enabled, extract as extract_docling
        from src.vorming.docling_contract_v1 import DoclingError
        try:
            # Prose callers assess pages; decision trees keep the strict first-finding rule.
            return (extract_docling(path, document_id=document_id, source_id=source_id, deadline=deadline,
                                    assess_pages=assess_pages, accounted_pages=accounted_pages)
                    if enabled() else extract_pdf(path, document_id=document_id, source_id=source_id))
        except DoclingError as exc:
            raise docling_console_error(exc) from exc

    @diagnostic_phase("source_read")
    def _read_source_fragments(self, envelope, path):
        command = active_review_command(self)
        if command is not None:
            self._verified_source_bytes(envelope)
            if command.inputs.fragments is None:
                raise ConsoleError(command.inputs.source_failure or 'source_lineage_unavailable')
            return command.inputs.fragments
        if getattr(self, 'workflow_document_store', None) is not None:
            retained = self._prepared_review_source(envelope)
            if retained is not None:
                return retained
            envelope = self._legacy_review_source_envelope(envelope)
        from src.vorming.source_preparation_context_v1 import stored_extraction
        from src.vorming.docling_contract_v1 import stored_fragments
        retained = stored_extraction(envelope)
        if retained is None:
            retained = stored_fragments(envelope)
        if retained is not None:
            return retained
        reads = self._document_reads()
        if reads is not None and reads.retained_only:
            raise ConsoleError('retained_source_not_recorded')
        args = {"document_id": envelope["document_id"], "source_id": envelope["source_id"]}
        from src.vorming.decision_tree_route_v1 import has_recorded_route
        if has_recorded_route(envelope):
            # The recorded route owns its source representation.
            from src.vorming.decision_tree_route_v1 import source_fragments
            return source_fragments(envelope["content_kind"], path, path.read_bytes(), use_docling=False, **args)
        if envelope["content_kind"] == "pdf":
            # Historical compatibility is selected by persisted provenance,
            # never by a failed Docling conversion or the current config.
            if envelope["class"] == "beslisboom":
                from src.vorming.decision_graph_v1 import pdf_fragments
                return pdf_fragments(path, **args, use_docling=False,
                                     construct_units=bool(envelope.get("decision_unit_contract")))
            return extract_pdf(path, **args)
        return self._extract(envelope["content_kind"], path, **args)

    def _require_resolved_candidate_source(self, envelope, target):
        """Validate against verified source without changing durable row bytes."""
        from src.review.knowledge_path_v1 import source_lineage_resolves
        try:
            source_path, _ = self._verified_source_bytes(envelope)
            fragments = self._read_source_fragments(envelope, source_path)
        except (ConsoleError, ValueError, OSError) as exc:
            raise ConsoleError("source_lineage_unavailable") from exc
        source = target.get("source") or {}
        if (source.get("source_checksum") != envelope["sha256"]
                or source.get("version") != envelope["version"]):
            raise ConsoleError("source_lineage_incomplete")
        if not source_lineage_resolves(target, fragments=fragments):
            raise ConsoleError("source_lineage_incomplete")
        from src.vorming.semantic_passage_v1 import (
            STRENGTH_LABEL_EVIDENCE, STRENGTH_LABEL_SELECTION, validate_bound_recommendation_semantics,
        )
        metadata = target.get("metadata") or {}
        if (STRENGTH_LABEL_EVIDENCE in metadata or STRENGTH_LABEL_EVIDENCE in target
                or STRENGTH_LABEL_SELECTION in (metadata.get("human_annotation") or {})):
            try:
                validate_bound_recommendation_semantics(target, fragments=fragments)
            except (ValueError, KeyError, TypeError) as exc:
                raise ConsoleError("recommendation_strength_label_binding_mismatch") from exc
        return fragments

    def _legacy_review_source_envelope(self, envelope):
        if '_document_inputs' in envelope and not envelope.get('prepared_source_extraction'):
            envelope=self.workflow_document_store.source_input(envelope)
        record = envelope.get('prepared_source_extraction')
        if record and 'fragments' not in record:
            # Explicit old-layout reader, bound to the same captured extraction.
            from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
            try:
                extraction = self.workflow_document_store.review_source_extraction(
                    envelope['snapshot_id'], record.get('record_hash'))
            except WorkflowDocumentStoreError as error:
                raise ConsoleError(str(error)) from error
            if {k:v for k,v in extraction.items() if k not in {'fragments','docling_record'}} != record:
                raise ConsoleError('source_extraction_identity_mismatch')
            return {**envelope, 'prepared_source_extraction': extraction}
        return envelope

    def _prepared_review_source(self, envelope, *, objects=None, display_target=None):
        from src.integrity_kernel import stable_hash
        store = getattr(self, 'workflow_document_store', None)
        if store is None:
            return None
        record = envelope.get('prepared_source_extraction')
        if record is None:
            if envelope.get('_review_source_ref') is not None:
                raise ConsoleError('source_extraction_integrity_failed')
            return None
        if not isinstance(record, dict):
            raise ConsoleError('source_extraction_integrity_failed')
        from src.workflows.formation_task_store_v1 import FormationTaskStore
        from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
        from src.workflows.review_source_records_v1 import references
        from src.vorming.prepared_source_views_v1 import contract
        blocks, raw = references(objects)
        extraction = envelope.get('prepared_source_extraction') or {}
        key = (tuple(envelope.get(k) for k in ('snapshot_id','source_id','document_id','sha256','version','content_kind')),
               stable_hash({k:extraction.get(k) for k in ('version','source','record_hash','fragments_hash','extractor_contract')}),
               stable_hash(envelope.get('_review_source_ref')), tuple(sorted(contract().items())),
               None if objects is None else (tuple(sorted(blocks)), tuple(sorted(raw))))
        reads = self._document_reads()
        if reads is not None and key in reads.sources:
            return reads.sources[key]
        try:
            display_options = {'display_target': display_target} if display_target is not None else {}
            result = FormationTaskStore(store).read_review_source(envelope, objects=objects, **display_options)
        except WorkflowDocumentStoreError as error:
            raise ConsoleError(str(error)) from error
        if reads is not None:
            # Absence belongs to this same captured read snapshot too.
            reads.sources[key] = result
        return result

    def prepare_review_source_views(self, *, actor_id, snapshot_id, expected_revision):
        """Explicit preparation for existing sources; never called by GET/startup.

        Source validation, reconstruction and immutable artifact publication are
        outside the protected document transaction. The current kernel checks
        source/revision/authorization again before pinning the derived reference.
        """
        from src.vorming.source_selection_v1 import authorize
        from src.vorming.source_preparation_context_v1 import KEY, stored_extraction, extractor_contract
        from src.vorming.prepared_source_views_v1 import prepare
        from src.workflows.formation_task_store_v1 import FormationTaskStore
        from src.workflows.workflow_documents_postgres_v1 import _json_text
        envelope = deepcopy(self._envelope(snapshot_id))
        authorize(self, actor_id, envelope)
        if '_document_inputs' in envelope:
            envelope=self.workflow_document_store.source_input(envelope)
        self._require_mutable_working_revision(snapshot_id)
        if not expected_revision or self.objects_revision(snapshot_id) != expected_revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
        self._verified_source_bytes(envelope)
        fragments = stored_extraction(envelope, required_contract=extractor_contract(envelope['content_kind']))
        if fragments is None:
            raise ConsoleError('source_preparation_checkpoint_required')
        store = FormationTaskStore(self.workflow_document_store)
        extraction = envelope[KEY]
        with store.documents._connect() as con:
            store._immutable(con, 'prepared_extraction_versions', 'record_hash', extraction['record_hash'],
                             ['snapshot_id'], [snapshot_id], extraction)
        artifact = store.prepare_review_source({'snapshot_id': snapshot_id,
            'extraction_hash': extraction['record_hash']}, prepare(fragments).payload)
        reference = store.publish_review_source(artifact)
        with self._reprocessing_transaction(snapshot_id):
            self._assert_source_work_unchanged(envelope, expected_revision, 'published_objects_must_not_be_rewritten')
            authorize(self, actor_id, self._envelope(snapshot_id))
            self._require_mutable_working_revision(snapshot_id)
            with store.documents._connect() as con:
                from src.workflows.formation_evidence_v1 import assert_source_reference
                assert_source_reference(con, snapshot_id, reference)
                pinned = con.execute("UPDATE workflow.documents SET review_source_ref=%s::jsonb,review_read_envelope=NULL WHERE snapshot_id=%s "
                    "AND CASE WHEN document_storage_version=1 THEN (SELECT refs->>'extraction_hash' FROM workflow.document_inputs i WHERE i.snapshot_id=workflow.documents.snapshot_id) ELSE envelope_payload#>>'{prepared_source_extraction,record_hash}' END=%s",
                    (_json_text(reference),snapshot_id,reference['extraction_hash']))
                if pinned.rowcount != 1:
                    raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
        return reference

    def review_source_fragments(self, snapshot_id, *, envelope=None, objects=None, display_target=None):
        """Call-local authoritative extraction for content-duty readers."""
        command = active_review_command(self, snapshot_id)
        if command is not None:
            # The outer command prepared these exact pinned source inputs
            # before acquiring its write lock. Member readers must use the
            # same extraction rather than open a new source snapshot.
            captured = envelope if envelope is not None else command.envelope
            if review_path_for_klasse(captured['class']) == 'boom':
                return None
            try:
                self._verified_source_bytes(captured)
                return command.inputs.fragments
            except (ConsoleError, ValueError, OSError, KeyError):
                return None
        envelope = envelope if envelope is not None else self._envelope(snapshot_id)
        if review_path_for_klasse(envelope["class"]) == "boom":
            return None
        try:
            display_options = {'display_target': display_target} if display_target is not None else {}
            prepared = self._prepared_review_source(envelope, objects=objects, **display_options)
            if prepared is not None:
                self._verified_source_bytes(envelope, cache_recovery=False)
                return prepared
            source_path, _ = self._verified_source_bytes(envelope)
            return self._read_source_fragments(envelope, source_path)
        except (ConsoleError, ValueError, OSError, KeyError):
            # A reader may show repair/disposition, never content authority.
            return None

    def configure_source_processing(self, strategy) -> None:
        """Composition installs an explicit strategy; readers never invoke it."""
        self._source_processing_strategy = strategy

    def _fragments_and_spec(self, kind, path, **command):
        """Explicit mutation-only formation boundary, preserving legacy callers."""
        context = command.get("formation_context") or {}
        from src.vorming.human_annotation_v1 import owns_source
        if owns_source(self, context.get('snapshot_id')):
            raise ConsoleError('annotation_source_owned')
        if context.get('snapshot_id'):
            from src.vorming.prose_transition_v1 import assert_execution
            # Synchronous ingest may prepare a new source before registration.
            # Existing sources retain their authoritative execution fence.
            envelope = review_envelopes_view(self).get(context['snapshot_id'])
            if envelope is not None:
                assert_execution(envelope)
        reuse = context.get("extraction_reuse_summary")
        diagnostic = context.get("diagnostic_checkpoint")
        if reuse is not None and diagnostic:
            diagnostic("extraction_reused", {"extraction_checkpoint": reuse})
        checkpoint = context.get("extraction_checkpoint")
        if checkpoint is not None:
            context = dict(context)
            fragments = context.get("retained_fragments")
            if fragments is None:
                diagnostic = context.get("diagnostic_checkpoint")
                if diagnostic:
                    diagnostic("extraction_started", {})
                from src.vorming.docling_pdf_v1 import enabled, release_conversion_capacity
                extraction_args = {"deadline": context.get("attempt_deadline")} if kind == "pdf" and enabled() else {}
                fragments = self._extract(kind, path, document_id=command["document_id"],
                    source_id=command["source_id"], assess_pages=command["class_"] != "beslisboom",
                    accounted_pages=context.get("page_accountings"), **extraction_args)
                release_conversion_capacity()
            checkpoint(fragments)
            context["retained_fragments"] = fragments
            command["formation_context"] = context
        strategy = getattr(self, "_source_processing_strategy", None)
        if strategy is None:
            raise ConsoleError("source_processing_strategy_unconfigured")
        return strategy.prepare(kind, path, **command)

    def _diff_objects(self, previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> dict[str, Any]:
        def current_candidates(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            # Reprocessing passes the complete append-only T11 history. Reuse
            # its current-revision authority before deriving this projection.
            if len({row["object_id"] for row in rows}) != len(rows):
                rows = current_revisions(rows)
            return [
                row for row in rows
                if (row.get("governance") or {}).get("validation_status") != "superseded"
            ]

        def key(row: dict[str, Any]) -> str:
            return (row.get("content") or {}).get("clean_text") or ""

        previous = current_candidates(previous)
        current = current_candidates(current)
        prev = {key(row): compute_canonical_object_hash(row) for row in previous if row.get("object_type") != "document" and key(row)}
        curr = {key(row): compute_canonical_object_hash(row) for row in current if row.get("object_type") != "document" and key(row)}
        return {
            "added": sorted(text for text in curr if text not in prev),
            "removed": sorted(text for text in prev if text not in curr),
            "changed": sorted(text for text in curr if text in prev and curr[text] != prev[text]),
            "unchanged": sorted(text for text in curr if text in prev and curr[text] == prev[text]),
        }

    @diagnostic_phase("document_summary")
    def _receipt(self, envelope: dict[str, Any]) -> dict[str, Any]:
        with diagnostic_phase("payload_copy"):
            return deepcopy({key: value for key, value in envelope.items() if key != "semantic_replay"})

    @diagnostic_phase("objects_read")
    def snapshot_objects(
        self,
        snapshot_id: str,
        include_blocked: bool = False,
        *,
        for_update: bool = False,
        envelope: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        command = active_review_command(self, snapshot_id)
        if command is not None:
            # Public callers still own mutable detached JSON. Current heads
            # were validated when this immutable stage version was installed;
            # avoid thawing all histories and projecting them a second time.
            if envelope is not None and str(envelope.get('snapshot_id') or '') != snapshot_id:
                raise ConsoleError('unknown_snapshot')
            return deepcopy(command.histories if include_blocked else list(command.current_objects))
        if envelope is None:
            envelope = self._envelope(snapshot_id)
        elif str(envelope.get("snapshot_id") or "") != snapshot_id:
            raise ConsoleError("unknown_snapshot")
        if include_blocked or for_update:
            rows = self._load_objects(snapshot_id, remember=for_update)
        if include_blocked:
            with diagnostic_phase("payload_copy"):
                return deepcopy(rows)
        with diagnostic_phase("payload_copy"):
            return deepcopy(self._read_current_objects(snapshot_id, envelope=envelope) if not for_update else current_revisions(rows, snapshot_id=snapshot_id))

    def snapshot_containers(self, snapshot_id: str) -> dict[str, Any]:
        """Typed knowledge/source access over the current atomic revision."""
        from src.vorming.source_containers_v1 import partition
        from src.review.beslisboom_path_v1 import review_path_for_klasse
        return partition(self.snapshot_objects(snapshot_id),
                         review_path=review_path_for_klasse(self._envelope(snapshot_id)["class"]),
                         bindings=self.object_review_bindings(snapshot_id),
                         fragments=self.review_source_fragments(snapshot_id))

    def resolve_family_label(self, value: str | None, *, required_code: str = "family_required") -> str:
        """Reuse the first stored spelling for an equivalent Onderwerp.

        The existing envelope family field remains the authority. Comparison
        is Unicode-normalized, whitespace-collapsed and case-insensitive so
        researcher input such as Delier, delier and DELIER does not create
        separate branches. A genuinely new subject keeps the cleaned spelling.
        """
        label = normalize_topic_label(value)
        if not label:
            raise ConsoleError(required_code)
        identity = topic_identity_key(label)
        matches = [
            row
            for row in self.list_document_cards()
            if topic_identity_key(str(row.get("family") or "")) == identity
        ]
        if not matches:
            return label
        first = min(
            matches,
            key=lambda row: (
                str(row.get("acquired_at") or "9999"),
                str(row.get("snapshot_id") or ""),
            ),
        )
        return normalize_topic_label(str(first.get("family") or label)) or label

    def family_tree(self) -> dict[str, Any]:
        families: dict[str, dict[str, Any]] = {}
        for envelope in self.list_document_cards():
            family = envelope["family"]
            bucket = families.setdefault(family, {"family": family, "children": []})
            bucket["children"].append(
                {
                    "snapshot_id": envelope["snapshot_id"],
                    "class": envelope["class"],
                    "title": envelope["title"],
                    "version": envelope["version"],
                    "family": family,
                    "status": envelope["state"],
                    "publication_eligibility": envelope.get("publication_eligibility", ""),
                    "processing_blocker": envelope.get("processing_blocker"),
                    "sha256": envelope["sha256"],
                    "parent": family,
                    "is_live_capture": envelope["is_live_capture"],
                    "uploader_account_id": envelope["uploader_account_id"],
                }
            )
        for bucket in families.values():
            bucket["children"].sort(key=lambda child: (CLASS_ORDER.get(child["class"], 0) * -1, child["title"]))
        return {"axis": "family × class", "stable": True, "families": families}

    def move_family(self, *, actor_id: str, snapshot_id: str, new_family: str) -> dict[str, Any]:
        account = self._account(actor_id)
        if "researcher" not in account["roles"] and "publisher" not in account["roles"]:
            raise ConsoleError("curator_role_required")
        with self._store_write_lock():
            self._reload_store_locked()
            family = self.resolve_family_label(new_family)
            envelope = deepcopy(self._envelope(snapshot_id))
            envelope["family"] = family
            self._commit_prepared_store(
                envelopes={snapshot_id: envelope},
                snapshot_id=snapshot_id,
            )
        return self._receipt(envelope)

    def _full_rereview_rows(self, rows: list[dict[str, Any]]) -> None:
        for row in current_revisions(rows):
            governance = row.setdefault("governance", {})
            governance["validation_status"] = "needs_review"
            governance["validated_by"] = None
            governance["validation_date"] = None
            governance["review_snapshot_hash"] = None

    def _record_class_change_event(
        self,
        *,
        account: dict[str, Any],
        envelope: dict[str, Any],
        from_class: str,
        to_class: str,
        model: str,
    ) -> None:
        append_event(
            self._ledger_path,
            event_type=DOCUMENT_CLASS_CHANGED_EVENT,
            object_id=envelope["snapshot_id"],
            object_version=str(envelope.get("version") or ""),
            actor=account["username"],
            details={
                "snapshot_id": envelope["snapshot_id"],
                "sha256": envelope["sha256"],
                "title": envelope["title"],
                "from_class": from_class,
                "to_class": to_class,
                "actor_id": account["account_id"],
                "display_name": account["display_name"],
                "model": model,
            },
        )

    def promote_class(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        new_class: str,
    ) -> dict[str, Any]:
        account = self._require_role(actor_id, "reviewer")
        if new_class not in ALLOWED_CLASSES:
            raise ConsoleError("invalid_class")
        live = self._envelope(snapshot_id)
        if self.snapshot_is_published(snapshot_id):
            raise ConsoleError("published_class_change_blocked")
        from_class = live["class"]
        if new_class == from_class:
            raise ConsoleError("class_unchanged")
        if is_cross_model_class_change(from_class, new_class):
            # Re-forming the source for another model is new formation work. It
            # never rewrites this WorkingRevision in place (T11): it is created as
            # an explicit successor (create_review_successor with class_).
            raise ConsoleError("decision_graph_class_change_requires_successor" if live.get("decision_graph")
                               else "knowledge_class_change_requires_successor")
        identity_before = source_identity_fields(live)
        original_rows, expected_revision = self.snapshot_objects_and_revision(snapshot_id, include_blocked=True)
        _, freeze_bytes = self._verified_source_bytes(live)
        envelope = deepcopy(live)
        new_envelopes = deepcopy(review_envelopes_view(self))
        new_bindings = deepcopy(review_bindings_view(self))
        rows = deepcopy(original_rows)
        envelope["class"] = new_class
        self._full_rereview_rows(rows)
        new_envelopes[snapshot_id] = envelope
        new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), "")
        new_bindings[snapshot_id] = [{**row, "valid": False} for row in new_bindings.get(snapshot_id, [])]
        with self._store_write_lock():
            self._reload_store_locked()
            self._require_role(actor_id, "reviewer")
            self._assert_source_work_unchanged(live, expected_revision, "published_class_change_blocked")
            self._commit_prepared_store(
                objects=(snapshot_id, rows),
                envelopes=new_envelopes,
                bindings=new_bindings,
                expected_revision=expected_revision,
                ledger_fn=lambda: self._record_class_change_event(
                    account=account,
                    envelope=envelope,
                    from_class=from_class,
                    to_class=new_class,
                    model="same_model",
                ),
            )
        receipt = self._receipt(envelope)
        if source_identity_fields(receipt) != identity_before:
            raise ConsoleError("source_identity_must_not_change")
        return receipt

    def next_review_object_id(self, snapshot_id: str, object_id: str) -> str:
        envelope = self._envelope(snapshot_id)
        review_path = review_path_for_klasse(envelope["class"])
        return next_ordinary_object_id(
            self.snapshot_objects(snapshot_id),
            object_id,
            review_path=review_path,
            bindings=self.object_review_bindings(snapshot_id),
            fragments=self.review_source_fragments(snapshot_id),
        )

    @contextmanager
    def _heading_batch_mutation(self, snapshot_id: str) -> Iterator[None]:
        """Own the whole heading command, including late revision conflicts.

        The shared writer lock excludes competing local writers. The PostgreSQL
        workflow mixins wrap this boundary in the native transaction, which is
        the only rollback; there are no file captures or compensating writes.
        """
        with self._store_write_lock():
            self._reload_store_locked()
            self._require_mutable_working_revision(snapshot_id)
            previous = getattr(self._objects_tls, "heading_batch_snapshot", None)
            self._objects_tls.heading_batch_snapshot = snapshot_id
            try:
                yield
            finally:
                self._objects_tls.heading_batch_snapshot = previous
                self._objects_expected_revs().pop(snapshot_id, None)

    def review_object(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_id: str,
        decision: str = "",
        comment: str | None = None,
        proposed_correction: str | None = None,
        confirmed_object_type: str | None = None,
        recommendation_strength: str | None = None,
        recommendation_direction: str | None = None,
        recommendation_strength_level: str | None = None,
        recommendation_review_action: str | None = None,
        recommendation_proposal_token: str | None = None,
        relation_choices: Iterable[str] | None = None,
        relation_review_ack: bool = False,
        suitability: str | None = None,
        eindoordeel: str | None = None,
        documentpositie_action: str | None = None,
        found_under: str | None = None,
        parent_choice: str | None = None,
        type_action: str | None = None,
        expected_revision: str | None = None,
        interaction_evidence: dict[str, Any] | None = None,
        source_discrepancy: Iterable[str] | None = None,
        assessment: dict[str, Any] | None = None,
        evidence_not_applicable: bool = False,
    ) -> list[dict[str, Any]]:
        with self._atomic_snapshot_mutation(snapshot_id):
            reviewer = self._require_role(actor_id, "reviewer")
            if _is_forbidden_identity(reviewer["username"]) or _is_forbidden_identity(reviewer["display_name"]):
                raise ConsoleError("forbidden_reviewer_identity")
            envelope = self._envelope(snapshot_id)
            if actor_id not in envelope["named_reviewers"]:
                raise ConsoleError("reviewer_not_named_on_snapshot")
            mapped = map_eindoordeel(eindoordeel or "", decision)
            if mapped:
                decision = mapped
            from src.review.ko_transitions_v1 import command_assessment
            if decision == 'approve':
                assessment = command_assessment(assessment, interaction_evidence)
            if interaction_evidence is not None:
                try:
                    validate_review_interaction_identity(
                        interaction_evidence,
                        read_events(self._ledger_path),
                    )
                except ValueError as exc:
                    raise ConsoleError(str(exc)) from exc
            if decision in {"revise", "reject"} and not str(comment or "").strip():
                raise ConsoleError("review_comment_required")
            from src.review.source_discrepancy_v1 import assert_allowed, normalize
            discrepancy = normalize(source_discrepancy)
            assert_allowed(discrepancy, decision)
            rejecting = decision == "reject"
            if rejecting:
                confirmed_object_type = None
                recommendation_strength = None
                recommendation_direction = None
                recommendation_strength_level = None
                relation_choices = None
            current = self.snapshot_objects(snapshot_id, for_update=True)
            target = next((row for row in current if row["object_id"] == object_id), None)
            if target is None:
                raise ConsoleError("unknown_object")
            current_revision = self.objects_revision(snapshot_id)
            if expected_revision is not None:
                if current_revision != expected_revision:
                    raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=current_revision)
            from src.review.review_policy_v1 import object_policy
            policy = object_policy(target)
            if policy != envelope.get("review_policy"):
                raise ConsoleError("review_policy_projection_mismatch")
            if policy is not None and decision == "approve" and actor_id != policy["primary"]:
                raise ConsoleError("primary_review_required")
            quality_before = deepcopy(target)
            from src.review.source_context_review_v1 import role_of
            if decision == "approve" and role_of(target):
                raise ConsoleError("source_context_not_knowledge")
            if not rejecting and type_action == "dit_klopt" and not confirmed_object_type:
                confirmed_object_type = confirmable_proposed_type(target) or None
            parent_id = ""
            if not rejecting:
                parent_id = (parent_choice or "").strip()
                if not parent_id and documentpositie_action == "dit_klopt":
                    parent_id = resolve_found_under_parent(target, current)
            store_passage = review_passage_requested(
                suitability=suitability or "",
                eindoordeel=eindoordeel or "",
                type_action=type_action or "",
                documentpositie_action=documentpositie_action or "",
                found_under=found_under or "",
                parent_choice=parent_choice or "",
            )
            path_text = (found_under or "").strip()
            if store_passage and not path_text:
                path_text = found_under_path(target)
            if (eindoordeel or "").strip() and (suitability or "").strip() not in SUITABILITY_VALUES:
                raise ConsoleError("suitability_required")
            if decision not in {"approve", "revise", "reject", "later"}:
                raise ConsoleError("invalid_review_decision")
            confirmed = confirmed_object_type
            if not confirmed and target.get("confirmed_object_type"):
                confirmed = target["confirmed_object_type"]
            apply_type = bool(confirmed_object_type)
            review_path = review_path_for_klasse(envelope["class"])
            binding_authority = self.object_review_bindings(snapshot_id)
            from src.review.knowledge_path_v1 import content_reviewable, is_structural_projection
            from src.vorming.source_accountability_v1 import is_source_record
            source_fragments = None
            if review_path != "boom" and content_reviewable(target):
                source_fragments = self._require_resolved_candidate_source(envelope, target)
            from src.integrity_kernel import stable_hash
            relation_choices = tuple(relation_choices or ())
            if type(evidence_not_applicable) is not bool:
                raise ConsoleError("supporting_evidence_choice_invalid")
            command_hash = stable_hash({
                **({'assessment': assessment} if assessment is not None else {}),
                **({"evidence_not_applicable": True} if evidence_not_applicable else {}),
                # Present only when reported, so earlier command hashes stay valid.
                **({"source_discrepancy": discrepancy} if discrepancy else {}),
                **({"recommendation_review_action": recommendation_review_action,
                    "recommendation_proposal_token": recommendation_proposal_token}
                   if recommendation_review_action is not None else {}),
                "decision": decision, "confirmed_object_type": confirmed_object_type,
                "recommendation_strength": recommendation_strength,
                "recommendation_direction": recommendation_direction,
                "recommendation_strength_level": recommendation_strength_level,
                "relation_choices": sorted(relation_choices or ()), "relation_review_ack": relation_review_ack,
                "suitability": suitability, "eindoordeel": eindoordeel,
                "documentpositie_action": documentpositie_action, "found_under": found_under,
                "parent_choice": parent_choice, "type_action": type_action,
                "comment": comment, "proposed_correction": proposed_correction,
            })
            current_duty = review_duty_for(target, review_path=review_path,
                                          bindings=binding_authority, fragments=source_fragments)
            route = reviewer_route_for(target, review_path=review_path, reviewer_id=actor_id,
                                       bindings=binding_authority, fragments=source_fragments)
            if decision == "approve" and (review_path == "boom" or not current_duty):
                if any(
                    row.get("reviewer_id") == actor_id and row.get("decision") == "approve"
                    and row.get("review_command_hash") == command_hash and still_matches(row, target)
                    for row in binding_authority
                ):
                    # An exact semantic duplicate has no transition, audit or additional authority.
                    return deepcopy(current)
            review_domain = "content"
            if review_path != "boom":
                if is_structural_projection(target):
                    review_domain = "structure"
                    if decision == "approve" and not (
                        _STRUCTURE_CONFIRMATION.get() and str(confirmed_object_type or "") == "heading"
                    ):
                        raise ConsoleError("structure_confirmation_command_required")
                elif is_source_record(target):
                    review_domain = "source_disposition"
                    if decision == "approve" or apply_type:
                        raise ConsoleError("source_context_not_knowledge")
                elif not content_reviewable(target):
                    review_domain = "technical_repair"
                if decision == "approve" and review_domain != "structure":
                    if is_admission_blocked(target, review_path=review_path):
                        raise ConsoleError("blocked_candidate_not_reviewable")
                    if not current_duty:
                        raise ConsoleError("content_duty_required")
                if review_domain == "content" and (
                    not current_duty or not route or not route.get("actionable")
                ):
                    raise ConsoleError("content_duty_required")
            if discrepancy and review_domain != "content":
                raise ConsoleError("source_discrepancy_not_applicable")
            if (current_duty and current_duty.get("stage") == SECOND_REVIEW
                    and decision != "revise"):
                raise ConsoleError("second_review_command_required")
            if decision == "approve" or apply_type:
                if review_path != "boom" and content_reviewable(target):
                    self._require_resolved_candidate_source(envelope, target)
            recommendation_review = None
            review_confirmation = None
            if decision != "later":
                from src.vorming.source_accountability_v1 import is_source_record
                if is_source_record(target) and (decision == "approve" or apply_type):
                    raise ConsoleError("source_context_not_knowledge")
                if is_admission_blocked(target, review_path=review_path) and (
                    decision == "approve" or apply_type
                ):
                    raise ConsoleError("blocked_candidate_not_reviewable")
                if decision == "approve" or apply_type:
                    self._require_open_original(snapshot_id, object_id)
                if decision == "approve":
                    if not is_confirmable_type_for_path(confirmed, review_path):
                        raise ConsoleError("unknown_object_type")
                    apply_type = True
                if apply_type and confirmed and not is_confirmable_type_for_path(confirmed, review_path):
                    raise ConsoleError("unknown_object_type")
                if decision == "approve" and confirmed == "outcome":
                    errors = outcome_review_errors(target, peers=current)
                    if errors:
                        raise ConsoleError("outcome_review_failed", ",".join(errors))
                stamp_type = confirmed or target.get("confirmed_object_type") or target.get("object_type")
                strength_preview = (recommendation_strength or "").strip() or None
                direction_preview = (recommendation_direction or "").strip() or None
                strength_level_preview = (recommendation_strength_level or "").strip() or None
                has_new_recommendation_semantics = bool(
                    proposed_recommendation_semantics_of(target)
                    or confirmed_recommendation_semantics_of(target)
                    or direction_preview
                    or strength_level_preview
                )
                new_recommendation_semantics_mode = (
                    review_path != "boom"
                    and stamp_type == "recommendation"
                    and has_new_recommendation_semantics
                )
                optional_review = (decision == "approve" and review_path != "boom"
                                   and stamp_type == "recommendation"
                                   and bool((target.get("metadata") or {}).get("human_annotation")))
                if recommendation_review_action is not None and not optional_review:
                    raise ConsoleError("recommendation_review_choice_invalid")
                if optional_review:
                    action = recommendation_review_action
                    if action is None and (direction_preview or strength_level_preview):
                        # Direct kernel callers may explicitly provide a pair.
                        action = "decline"
                    if strength_preview:
                        raise ConsoleError("legacy_recommendation_strength_not_allowed")
                    try:
                        review_confirmation, recommendation_review = resolve_annotation_recommendation_review(
                            target, action=action, token=recommendation_proposal_token,
                            direction=direction_preview, strength=strength_level_preview)
                    except ValueError as exc:
                        raise ConsoleError(str(exc)) from exc
                elif decision == "approve" and new_recommendation_semantics_mode:
                    existing_semantics = confirmed_recommendation_semantics_of(target)
                    effective_direction = direction_preview or str(existing_semantics.get("direction") or "")
                    if strength_level_preview:
                        effective_strength_level = strength_level_preview
                    elif existing_semantics.get("strength_status") == "not_stated":
                        effective_strength_level = "not_stated"
                    else:
                        effective_strength_level = str(existing_semantics.get("strength") or "")
                    try:
                        confirmed_recommendation_semantics_from_review(
                            target,
                            direction=effective_direction,
                            strength_choice=effective_strength_level,
                        )
                    except ValueError as exc:
                        raise ConsoleError(str(exc)) from exc
                    if strength_preview:
                        raise ConsoleError("legacy_recommendation_strength_not_allowed")
                if decision == "approve" and stamp_type == "outcome":
                    effective = strength_preview or target.get("confirmed_recommendation_strength")
                    if not effective and not is_geen_actie_outcome(
                        str((target.get("content") or {}).get("clean_text") or "")
                    ):
                        raise ConsoleError("outcome_strength_required")
                if strength_preview:
                    legacy_strength_allowed = (
                        stamp_type == "outcome"
                        or (stamp_type == "recommendation" and not new_recommendation_semantics_mode)
                    )
                    if legacy_strength_allowed:
                        if not is_closed_recommendation_strength(strength_preview):
                            raise ConsoleError("unknown_recommendation_strength")
                    else:
                        will_clear = apply_type and confirmed and target.get(
                            "confirmed_recommendation_strength"
                        )
                        if not will_clear:
                            raise ConsoleError("recommendation_strength_requires_recommendation")
            d4_relation_review = (
                decision == "approve"
                and review_path != "boom"
                and has_semantic_relation_review(target)
            )
            relation_plan: dict[str, Any] | None = None
            if d4_relation_review:
                if not relation_review_ack:
                    raise ConsoleError("knowledge_relation_review_required")
                try:
                    relation_plan = plan_semantic_relation_review(
                        target,
                        objects=current,
                        selected_choices=list(relation_choices or []),
                        source_type=str(
                            confirmed
                            or target.get("confirmed_object_type")
                            or target.get("proposed_object_type")
                            or target.get("object_type")
                            or ""
                        ),
                    )
                except ValueError as exc:
                    raise ConsoleError(str(exc)) from exc
            relation_history = None
            relation_bindings = None
            if parent_id and parent_id != object_id and not d4_relation_review:
                target, relation_history, relation_bindings = self._prepare_relation_confirmation(
                    snapshot_id=snapshot_id, object_id=object_id, current=current, actor=reviewer["username"],
                    relations=merge_heading_parent_relations(target.get("confirmed_relations"), parent_id))
                current = list({row["object_id"]: row for row in relation_history}.values())
            passage = (
                review_passage_record(
                    suitability=suitability or "",
                    eindoordeel=eindoordeel or "",
                    type_action=type_action or "",
                    documentpositie_action=documentpositie_action or "",
                    found_under=path_text,
                    parent_object_id=parent_id,
                )
                if store_passage
                else None
            )
            if decision == "later":
                saved = deepcopy(target)
                if passage:
                    metadata = saved.setdefault("metadata", {})
                    metadata["review_passage"] = passage
                    saved = apply_register_from_review(saved, suitability=suitability or "")
                saved = self._prepare_knowledge_revision(snapshot_id, target, saved,
                    reason="review context change", actor=reviewer["username"])
                history = with_current_revision(
                    relation_history if relation_history is not None else self._load_objects(snapshot_id), saved)
                from src.review.ko_transitions_v1 import apply_ko_event
                apply_ko_event(current=target, prepared=saved, event='later',
                    review_path=review_path, bindings=binding_authority, fragments=source_fragments,
                    after_bindings=relation_bindings.get(snapshot_id, []) if relation_bindings is not None else binding_authority)
                self._commit_prepared_store(objects=(snapshot_id, history), bindings=relation_bindings,
                    expected_revision=current_revision, snapshot_id=snapshot_id)
                return deepcopy(self.snapshot_objects(snapshot_id))
            target = deepcopy(target)
            revision_predecessor = deepcopy(target)
            review_semantics_base_version = str(target.get("object_version") or "1.0")
            if apply_type and confirmed:
                if not is_confirmable_type_for_path(confirmed, review_path):
                    raise ConsoleError("unknown_object_type")
                if target.get("object_type") != "document":
                    if target.get("confirmed_object_type") != confirmed:
                        target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
                    target["confirmed_object_type"] = confirmed
                    target["object_type"] = confirmed
                    if confirmed != "recommendation":
                        target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
                    mark_four_eyes_on_object(target, confirmed_type=confirmed)
                    stamp_canonical_hashes(target)
            if decision == "approve" and confirmed == "outcome":
                errors = outcome_review_errors(target, peers=current)
                if errors:
                    raise ConsoleError("outcome_review_failed", ",".join(errors))
            strength = (recommendation_strength or "").strip() or None
            stamp_type = confirmed or target.get("confirmed_object_type") or target.get("object_type")
            direction_choice = (recommendation_direction or "").strip()
            strength_level_choice = (recommendation_strength_level or "").strip()
            has_new_recommendation_semantics = bool(
                proposed_recommendation_semantics_of(target)
                or confirmed_recommendation_semantics_of(target)
                or direction_choice
                or strength_level_choice
            )
            new_recommendation_semantics_mode = (
                review_path != "boom"
                and stamp_type == "recommendation"
                and has_new_recommendation_semantics
            )
            confirmed_semantics: dict[str, Any] | None = None
            if recommendation_review is not None:
                confirmed_semantics = review_confirmation
                previous = target.get(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD)
                legacy = target.pop(LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD, None)
                if confirmed_semantics != previous or legacy:
                    if str(target.get("object_version") or "1.0") == review_semantics_base_version:
                        target["object_version"] = bump_patch(review_semantics_base_version)
                    if confirmed_semantics is None:
                        target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
                    else:
                        target[CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD] = confirmed_semantics
                    stamp_canonical_hashes(target)
            elif decision == "approve" and new_recommendation_semantics_mode:
                existing_semantics = confirmed_recommendation_semantics_of(target)
                effective_direction = direction_choice or str(existing_semantics.get("direction") or "")
                if strength_level_choice:
                    effective_strength_level = strength_level_choice
                elif existing_semantics.get("strength_status") == "not_stated":
                    effective_strength_level = "not_stated"
                else:
                    effective_strength_level = str(existing_semantics.get("strength") or "")
                try:
                    confirmed_semantics = confirmed_recommendation_semantics_from_review(
                        target,
                        direction=effective_direction,
                        strength_choice=effective_strength_level,
                    )
                except ValueError as exc:
                    raise ConsoleError(str(exc)) from exc
                if target.get(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD) != confirmed_semantics:
                    if str(target.get("object_version") or "1.0") == review_semantics_base_version:
                        target["object_version"] = bump_patch(review_semantics_base_version)
                    target[CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD] = confirmed_semantics
                target.pop(LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD, None)
                strength = None
                stamp_canonical_hashes(target)
            elif apply_type and confirmed != "recommendation":
                if target.get(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD):
                    if str(target.get("object_version") or "1.0") == review_semantics_base_version:
                        target["object_version"] = bump_patch(review_semantics_base_version)
                    target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
                    stamp_canonical_hashes(target)

            strength_allowed = (
                stamp_type == "outcome"
                or (stamp_type == "recommendation" and not new_recommendation_semantics_mode)
            )
            previous_strength = target.get("confirmed_recommendation_strength")
            if apply_type and confirmed and not strength_allowed and previous_strength:
                target.pop("confirmed_recommendation_strength", None)
                strength = None
                stamp_canonical_hashes(target)
            if not strength and decision == "approve" and stamp_type == "outcome":
                text = str((target.get("content") or {}).get("clean_text") or "")
                if is_geen_actie_outcome(text):
                    mapped = map_geen_actie(text)
                    strength = mapped["strength"]
                    target["no_action"] = True
                    metadata = target.setdefault("metadata", {})
                    metadata["no_action"] = True
            if decision == "approve" and stamp_type == "outcome":
                effective = strength or target.get("confirmed_recommendation_strength")
                if not effective:
                    raise ConsoleError("outcome_strength_required")
            if strength:
                if stamp_type not in {"recommendation", "outcome"}:
                    raise ConsoleError("recommendation_strength_requires_recommendation")
                if not is_closed_recommendation_strength(strength):
                    raise ConsoleError("unknown_recommendation_strength")
                if target.get("confirmed_recommendation_strength") != strength:
                    if not apply_type:
                        target["object_version"] = bump_patch(str(target.get("object_version") or "1.0"))
                    target["confirmed_recommendation_strength"] = strength
                    stamp_canonical_hashes(target)
            confirmed_relation_set: list[dict[str, Any]] | None = None
            if d4_relation_review and relation_plan is not None:
                structural: list[dict[str, Any]] = []
                if parent_id and parent_id != object_id:
                    parent = next(
                        (row for row in current if row.get("object_id") == parent_id),
                        None,
                    )
                    if parent is None:
                        raise ConsoleError("knowledge_relation_target_missing")
                    structural.append(
                        {
                            "relation_type": "child",
                            "target_object_id": parent_id,
                            "target_object_version": str(parent.get("object_version") or ""),
                        }
                    )
                else:
                    for row in confirmed_knowledge_relations_of(target):
                        if str(row.get("relation_type") or "") in STRUCTURAL_RELATION_TYPES:
                            peer = next(
                                (
                                    item
                                    for item in current
                                    if item.get("object_id") == row.get("target_object_id")
                                ),
                                None,
                            )
                            if peer is None or str(peer.get("object_version") or "") != str(
                                row.get("target_object_version") or ""
                            ):
                                raise ConsoleError("knowledge_relation_target_stale")
                            structural.append(row)
                    if not structural and target.get("parent_object_id"):
                        existing_parent_id = str(target.get("parent_object_id") or "")
                        peer = next(
                            (
                                item
                                for item in current
                                if item.get("object_id") == existing_parent_id
                            ),
                            None,
                        )
                        if peer is None:
                            raise ConsoleError("knowledge_relation_target_missing")
                        structural.append(
                            {
                                "relation_type": "child",
                                "target_object_id": existing_parent_id,
                                "target_object_version": str(peer.get("object_version") or ""),
                            }
                        )

                relation_state_change = bool(relation_plan.get("state_change_required"))
                desired_parent = (
                    parent_id
                    if parent_id
                    else str(target.get("parent_object_id") or "") or None
                )
                parent_state_change = target.get("parent_object_id") != desired_parent
                relation_mutation = relation_state_change or parent_state_change
                if (
                    relation_mutation
                    and str(target.get("object_version") or "1.0")
                    == review_semantics_base_version
                ):
                    target["object_version"] = bump_patch(review_semantics_base_version)
                final_source_version = str(target.get("object_version") or "1.0")
                try:
                    confirmed_relation_set = build_confirmed_relation_set(
                        relation_plan,
                        final_source_version=final_source_version,
                        structural_relations=structural,
                    )
                except ValueError as exc:
                    raise ConsoleError(str(exc)) from exc
                target[CONFIRMED_KNOWLEDGE_RELATIONS_FIELD] = confirmed_relation_set
                target["confirmed_relations"] = legacy_confirmed_mirror(
                    confirmed_relation_set
                )
                target["parent_object_id"] = desired_parent
                target.pop(PROPOSED_KNOWLEDGE_RELATIONS_FIELD, None)
                if relation_mutation:
                    metadata = target.setdefault("metadata", {})
                    metadata["knowledge_relation_review"] = relation_review_evidence(
                        relation_plan,
                        confirmed_relations=confirmed_relation_set,
                        reviewer_id=actor_id,
                        reviewer_username=reviewer["username"],
                        reviewed_at=utc_now(),
                        source_version_after=final_source_version,
                    )
                stamp_canonical_hashes(target)

            if passage:
                target.setdefault("metadata", {})["review_passage"] = dict(passage)
                target = apply_register_from_review(target, suitability=(
                    "geen_kenniseenheid" if rejecting else suitability or ""))
            target = self._prepare_knowledge_revision(snapshot_id, revision_predecessor, target,
                reason="review semantic confirmation/change", actor=reviewer["username"])
            if confirmed_relation_set is not None:
                confirmed_relation_set = deepcopy(target.get(CONFIRMED_KNOWLEDGE_RELATIONS_FIELD) or [])
            current = [target if row["object_id"] == object_id else row for row in current]
            from src.review.ko_transitions_v1 import active_repair
            if decision == 'revise' and active_repair(actor_id, snapshot_id, object_id) is None:
                raise ConsoleError('structured_repair_required')
            track = target["governance"]["review_track"]
            payload = {
                "object_id": object_id,
                "decision": decision,
                "reviewer": reviewer["username"],
                "review_date": date.today().isoformat(),
                "reviewed_canonical_object_hash": compute_canonical_object_hash(target),
                "comment": comment or "",
                "proposed_correction": proposed_correction or "",
            }
            if interaction_evidence is not None and decision != "later":
                payload["review_interaction"] = deepcopy(interaction_evidence)
            interaction_atomic = interaction_evidence is not None and decision != "later"
            updated, report = _apply_review_state(
                current,
                [payload],
                track=track,
                schema_path=self.schema_path,
                ledger_path=None,
            )
            if report["errors"]:
                raise ConsoleError("review_failed", json.dumps(report["errors"], ensure_ascii=False))
            history = relation_history if relation_history is not None else self._load_objects(snapshot_id)
            updated_target = next(row for row in updated if row["object_id"] == object_id)
            passage_meta = dict(passage) if passage else {}
            if passage_meta:
                metadata = updated_target.setdefault("metadata", {})
                metadata["review_passage"] = passage_meta
                updated_target = apply_register_from_review(
                    updated_target,
                    suitability=(
                        "geen_kenniseenheid"
                        if rejecting
                        else suitability or ""
                    ),
                )
            if confirmed and updated_target.get("object_type") != "document":
                updated_target["confirmed_object_type"] = confirmed
                updated_target["object_type"] = confirmed
                mark_four_eyes_on_object(updated_target, confirmed_type=confirmed)
                stamp_canonical_hashes(updated_target)
            if target.get("confirmed_relations"):
                updated_target["confirmed_relations"] = target["confirmed_relations"]
            elif d4_relation_review:
                updated_target["confirmed_relations"] = []
            if confirmed_relation_set is not None:
                updated_target[CONFIRMED_KNOWLEDGE_RELATIONS_FIELD] = deepcopy(
                    confirmed_relation_set
                )
                updated_target.pop(PROPOSED_KNOWLEDGE_RELATIONS_FIELD, None)
                updated_target["parent_object_id"] = target.get("parent_object_id")
                relation_review = (target.get("metadata") or {}).get(
                    "knowledge_relation_review"
                )
                if isinstance(relation_review, dict):
                    metadata = updated_target.setdefault("metadata", {})
                    metadata["knowledge_relation_review"] = deepcopy(relation_review)
                stamp_canonical_hashes(updated_target)
            if confirmed_semantics is not None:
                updated_target[CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD] = confirmed_semantics
                updated_target.pop(LEGACY_CONFIRMED_RECOMMENDATION_STRENGTH_FIELD, None)
                stamp_canonical_hashes(updated_target)
            elif apply_type and confirmed and confirmed != "recommendation":
                updated_target.pop(CONFIRMED_RECOMMENDATION_SEMANTICS_FIELD, None)
                stamp_canonical_hashes(updated_target)
            if strength:
                updated_target["confirmed_recommendation_strength"] = strength
                stamp_canonical_hashes(updated_target)
            elif apply_type and confirmed and confirmed not in {"recommendation", "outcome"}:
                updated_target.pop("confirmed_recommendation_strength", None)
                stamp_canonical_hashes(updated_target)
            if target.get("no_action"):
                updated_target["no_action"] = True
                metadata = updated_target.setdefault("metadata", {})
                metadata["no_action"] = True
                stamp_canonical_hashes(updated_target)
            updated_target["governance"]["review_snapshot_hash"] = compute_canonical_object_hash(updated_target)
            history = with_current_revision(history, updated_target)
            new_envelopes = None
            new_bindings = deepcopy(relation_bindings if relation_bindings is not None else review_bindings_view(self))
            if decision == "approve":
                binding = tuple_record(
                    object_id=object_id,
                    object_version=updated_target["object_version"],
                    canonical_object_hash=compute_canonical_object_hash(updated_target),
                    confirmed_object_type=updated_target.get("confirmed_object_type"),
                    reviewer=reviewer["username"],
                    reviewer_id=actor_id,
                    decision=decision,
                )
                binding["review_domain"] = review_domain if review_path != "boom" else "decision_tree"
                binding["reviewed_at"] = utc_now()
                binding["review_command_hash"] = command_hash
                from src.review.ko_transitions_v1 import apply_ko_event
                transition_evidence = apply_ko_event(current=revision_predecessor,
                    prepared=updated_target, event='approve', review_path=review_path,
                    bindings=binding_authority, fragments=source_fragments,
                    after_bindings=[*binding_authority, binding], objects=updated,
                    assessment=assessment if assessment is not None else
                        (interaction_evidence or {}).get('assessment'),
                    evidence_not_applicable=evidence_not_applicable)
                binding.update(transition_evidence)
                if passage_meta:
                    binding["suitability"] = passage_meta.get("suitability")
                    binding["eindoordeel"] = passage_meta.get("eindoordeel")
                    binding["documentpositie"] = passage_meta.get("documentpositie")
                # Retain historical exact tuples. Current authority matches only this tuple.
                rows = _recorded_authorization(new_bindings.get(snapshot_id, []), binding, reviewer)
                new_bindings[snapshot_id] = rows
            else:
                new_bindings[snapshot_id] = invalidate_for_object(
                    new_bindings.get(snapshot_id, []),
                    object_id,
                )
            if decision != 'approve':
                from src.review.ko_transitions_v1 import apply_ko_event
                transition_evidence = apply_ko_event(current=revision_predecessor,
                    prepared=updated_target, event='correct' if decision == 'revise' else decision,
                    review_path=review_path, bindings=binding_authority, fragments=source_fragments,
                    after_bindings=new_bindings.get(snapshot_id, []))
            ledger_fn = None
            if decision != "later":
                ledger_details = {
                    "review_snapshot_hash": compute_canonical_object_hash(updated_target),
                    **transition_evidence,
                    "comment": str(comment or ""),
                    "proposed_correction": str(proposed_correction or ""),
                    "snapshot_id": snapshot_id,
                    "review_interaction": deepcopy(interaction_evidence),
                    **({"recommendation_review": recommendation_review} if recommendation_review is not None else {}),
                    "reviewer_id": actor_id,
                    "confirmed_object_type": updated_target.get("confirmed_object_type"),
                    "review_domain": review_domain,
                    "quality_evidence": review_evidence(envelope, quality_before, updated_target),
                }
                ledger_fn = lambda: append_event(
                    self._ledger_path,
                    event_type=(f"{track}_review_{decision}" if review_domain == "content"
                                else f"{review_domain}_{decision}"),
                    object_id=object_id,
                    object_version=str(updated_target.get("object_version") or ""),
                    actor=reviewer["username"],
                    details=ledger_details,
                )
            self._commit_prepared_store(
                objects=(snapshot_id, history),
                envelopes=new_envelopes,
                bindings=new_bindings,
                expected_revision=current_revision,
                snapshot_id=snapshot_id,
                ledger_fn=ledger_fn,
            )
            return deepcopy(updated)

    def _second_review_scope(self, actor_id, snapshot_id, object_id, expected_revision, interaction_evidence):
        """Shared checks of both second-review decisions; callers hold the snapshot mutation lock."""
        reviewer = self._require_role(actor_id, "reviewer")
        if _is_forbidden_identity(reviewer["username"]) or _is_forbidden_identity(reviewer["display_name"]):
            raise ConsoleError("forbidden_reviewer_identity")
        envelope = self._envelope(snapshot_id)
        if actor_id not in set(envelope.get("named_reviewers") or []):
            raise ConsoleError("reviewer_not_named_on_snapshot")
        if interaction_evidence is not None:
            try:
                validate_review_interaction_identity(
                    interaction_evidence,
                    read_events(self._ledger_path),
                )
            except ValueError as exc:
                raise ConsoleError(str(exc)) from exc

        objects, revision = self.snapshot_objects_and_revision(snapshot_id)
        if expected_revision is not None and revision != expected_revision:
            raise ConsoleError(
                SNAPSHOT_OBJECT_WRITE_CONFLICT,
                current_revision=revision,
            )
        target = next((row for row in objects if row.get("object_id") == object_id), None)
        if target is None:
            raise ConsoleError("unknown_object")
        review_path = review_path_for_klasse(envelope["class"])
        source_fragments = None
        if review_path != "boom":
            from src.review.knowledge_path_v1 import content_reviewable
            if not content_reviewable(target):
                raise ConsoleError("content_duty_required")
            source_fragments = self._require_resolved_candidate_source(envelope, target)
        from src.review.review_policy_v1 import object_policy, required_reviewers
        policy = object_policy(target)
        if policy != envelope.get("review_policy"):
            raise ConsoleError("review_policy_projection_mismatch")
        if policy is None and not requires_four_eyes(
            target, review_configuration=envelope.get("review_configuration"),
        ):
            raise ConsoleError("second_review_not_required")

        bindings = self.object_review_bindings(snapshot_id)
        return (reviewer, envelope, objects, revision, target, review_path, source_fragments, policy, bindings,
                exact_current_approver_ids(target, bindings))

    def approve_second_review(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_id: str,
        expected_revision: str | None = None,
        interaction_evidence: dict[str, Any] | None = None,
        assessment: dict[str, Any] | None = None,
        evidence_not_applicable: bool = False,
    ) -> dict[str, Any]:
        """Approve one exact current tuple as the independent second reviewer.

        This mutation does not change canonical knowledge content, object
        version or canonical hash. It only adds the second exact review
        authorization and records
        audit evidence in the same store transaction.
        """

        with self._atomic_snapshot_mutation(snapshot_id):
            (reviewer, envelope, objects, revision, target, review_path, source_fragments, policy, bindings,
             approvers) = self._second_review_scope(actor_id, snapshot_id, object_id, expected_revision,
                                                    interaction_evidence)
            from src.review.ko_transitions_v1 import command_assessment
            assessment = command_assessment(assessment, interaction_evidence)
            if type(evidence_not_applicable) is not bool:
                raise ConsoleError('supporting_evidence_choice_invalid')
            completed = (policy is not None and actor_id in approvers) or (policy is None and len(approvers) >= 2)
            if completed and (assessment is not None or evidence_not_applicable):
                expected_evidence = {'version': 'ko-supporting-evidence-v1',
                    'applicability': 'not_applicable' if evidence_not_applicable else 'linked'}
                if not any(row.get('reviewer_id') == actor_id and still_matches(row, target)
                        and row.get('assessment') == assessment
                        and row.get('supporting_evidence') == expected_evidence for row in bindings):
                    raise ConsoleError('review_approval_replay_conflict')
            if policy is not None:
                if policy["primary"] not in approvers:
                    raise ConsoleError("first_review_required")
                if actor_id in approvers:
                    return deepcopy(target)
            elif len(approvers) >= 2:
                return deepcopy(target)
            if not approvers:
                raise ConsoleError("first_review_required")
            if actor_id in set(approvers):
                raise ConsoleError("independent_second_reviewer_required")
            if review_path != "boom":
                route = reviewer_route_for(target, review_path=review_path, reviewer_id=actor_id,
                                           bindings=bindings, fragments=source_fragments)
                if not route or route["stage"] != SECOND_REVIEW or not route["actionable"]:
                    raise ConsoleError("second_review_not_available")
            self._require_open_original(snapshot_id, object_id)

            canonical_hash = compute_canonical_object_hash(target)
            binding = tuple_record(
                object_id=object_id,
                object_version=str(target.get("object_version") or ""),
                canonical_object_hash=canonical_hash,
                confirmed_object_type=target.get("confirmed_object_type"),
                reviewer=reviewer["username"],
                reviewer_id=actor_id,
                decision="approve",
            )
            binding["review_domain"] = "content" if review_path != "boom" else "decision_tree"
            binding["reviewed_at"] = utc_now()

            history = self._load_objects(snapshot_id)
            current_target = next(
                row for row in reversed(history)
                if row.get("object_id") == object_id
                and row.get("object_version") == target.get("object_version")
            )
            from src.review.ko_transitions_v1 import apply_ko_event
            transition_evidence = apply_ko_event(current=target, prepared=current_target,
                event='approve_second', review_path=review_path, bindings=bindings,
                fragments=source_fragments, objects=objects,
                after_bindings=[*bindings, binding],
                assessment=assessment if assessment is not None else
                    (interaction_evidence or {}).get('assessment'),
                evidence_not_applicable=evidence_not_applicable)
            binding.update(transition_evidence)
            new_bindings = deepcopy(review_bindings_view(self))
            rows = _recorded_authorization(new_bindings.get(snapshot_id, []), binding, reviewer)
            new_bindings[snapshot_id] = rows

            self._commit_prepared_store(
                objects=(snapshot_id, history),
                bindings=new_bindings,
                expected_revision=revision,
                snapshot_id=snapshot_id,
                ledger_fn=lambda: append_event(
                    self._ledger_path,
                    event_type="second_review_approve",
                    object_id=object_id,
                    object_version=str(target.get("object_version") or ""),
                    actor=reviewer["username"],
                    details={
                        "snapshot_id": snapshot_id,
                        **transition_evidence,
                        "canonical_object_hash": canonical_hash,
                        "confirmed_object_type": target.get("confirmed_object_type"),
                        "first_approver_ids": list(approvers),
                        "second_reviewer_id": actor_id,
                        **(
                            {
                                "review_interaction": deepcopy(interaction_evidence),
                            }
                            if interaction_evidence is not None
                            else {}
                        ),
                    },
                ),
            )
            return deepcopy(current_target)

    def reject_second_review(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_id: str,
        comment: str,
        expected_revision: str | None = None,
        interaction_evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """#1064: the independent second reviewer rejects one exact current tuple.

        A final curatorial decision, like a first-review rejection: the version
        becomes rejected, the first approval of this version no longer counts
        (kept as history), and nothing is returned to anyone. Same authority
        checks as the second approval; one store transaction with the ledger.
        """
        if not isinstance(comment, str) or not comment.strip():
            raise ConsoleError("review_comment_required")
        with self._atomic_snapshot_mutation(snapshot_id):
            (reviewer, envelope, objects, revision, target, review_path, source_fragments, policy, bindings,
             approvers) = self._second_review_scope(actor_id, snapshot_id, object_id, expected_revision,
                                                    interaction_evidence)
            if review_path == "boom":
                raise ConsoleError("second_review_not_available")
            if policy is not None and policy["primary"] not in approvers or not approvers:
                raise ConsoleError("first_review_required")
            if actor_id in set(approvers):
                raise ConsoleError("independent_second_reviewer_required")
            route = reviewer_route_for(target, review_path=review_path, reviewer_id=actor_id,
                                       bindings=bindings, fragments=source_fragments)
            if not route or route["stage"] != SECOND_REVIEW or not route["actionable"]:
                raise ConsoleError("second_review_not_available")
            self._require_open_original(snapshot_id, object_id)

            canonical_hash = compute_canonical_object_hash(target)
            history = self._load_objects(snapshot_id)
            current_target = next(
                row for row in reversed(history)
                if row.get("object_id") == object_id
                and row.get("object_version") == target.get("object_version")
            )
            reviewed_at = utc_now()
            governance = current_target.setdefault("governance", {})
            governance.update(validation_status="rejected", validated_by=reviewer["username"],
                              validation_date=reviewed_at[:10])
            governance["second_review"] = {**(governance.get("second_review") or {}), "required": True,
                "status": "rejected", "reviewer": reviewer["username"], "review_date": reviewed_at}
            # Governance only: the canonical content and its hash do not change.
            stamp_canonical_hashes(current_target)
            from src.publication.publish_authorization_v1 import invalidate_for_object
            after = invalidate_for_object(bindings, object_id)
            from src.review.ko_transitions_v1 import apply_ko_event
            apply_ko_event(current=target, prepared=current_target, event="reject", review_path=review_path,
                           bindings=bindings, fragments=source_fragments, objects=objects, after_bindings=after)
            new_bindings = deepcopy(review_bindings_view(self))
            new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)

            self._commit_prepared_store(
                objects=(snapshot_id, history),
                bindings=new_bindings,
                expected_revision=revision,
                snapshot_id=snapshot_id,
                ledger_fn=lambda: append_event(
                    self._ledger_path,
                    event_type="second_review_reject",
                    object_id=object_id,
                    object_version=str(target.get("object_version") or ""),
                    actor=reviewer["username"],
                    details={
                        "snapshot_id": snapshot_id,
                        "comment": comment.strip(),
                        "canonical_object_hash": canonical_hash,
                        "first_approver_ids": list(approvers),
                        "second_reviewer_id": actor_id,
                        **({"review_interaction": deepcopy(interaction_evidence)}
                           if interaction_evidence is not None else {}),
                    },
                ),
            )
            return deepcopy(current_target)

    def confirm_source_context(self, **command: Any) -> dict[str, Any]:
        from src.review.source_context_review_v1 import confirm_source_context
        return confirm_source_context(self, **command)

    def batch_confirm_headings(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_ids: Iterable[str],
        expected_revision: str | None = None,
        interaction_evidence: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Fast-lane confirm of proposed headings as structure, not advice.

        MUST NOT bypass four-eyes when the object is high-risk or is later
        reclassified onto a high-risk type. Serving still requires confirmed
        closed types plus the published projection and G2 locator.
        """
        object_ids = list(dict.fromkeys(str(oid).strip() for oid in object_ids if str(oid).strip()))
        from src.workflows.store_command_v1 import owned_store_command
        if (object_ids and getattr(self, '_metis_workflow_review_authority', False)
                and active_review_command(self) is None and owned_store_command(self) is None):
            from src.review.review_command_v1 import execute_review_batch
            return execute_review_batch(self, {
                'actor_id': actor_id, 'snapshot_id': snapshot_id, 'object_ids': object_ids,
                'expected_revision': expected_revision, 'interaction_evidence': interaction_evidence},
                lambda command: self.batch_confirm_headings(**command), headings=True)
        with self._heading_batch_mutation(snapshot_id):
            self._require_role(actor_id, "reviewer", current=True,
                               key_share=active_review_command(self, snapshot_id) is not None)
            ids = list(dict.fromkeys(str(object_id).strip() for object_id in object_ids if str(object_id).strip()))
            if not ids:
                raise ConsoleError("fast_lane_heading_required")
            if expected_revision is not None and self.objects_revision(snapshot_id) != expected_revision:
                raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=self.objects_revision(snapshot_id))
            review_path = review_path_for_klasse(self._envelope(snapshot_id)["class"])
            structure_type = "path" if review_path == "boom" else "heading"
            current = {row["object_id"]: row for row in self.snapshot_objects(snapshot_id)}
            bindings = self.object_review_bindings(snapshot_id)
            for object_id in ids:
                target = current.get(object_id)
                if target is None:
                    raise ConsoleError("unknown_object")
                if review_path == "boom":
                    route = reviewer_route_for(
                        target,
                        review_path=review_path,
                        reviewer_id=actor_id,
                        bindings=bindings,
                    )
                    acceptable = bool(
                        route
                        and route.get("actionable")
                        and route.get("canonical_task") == "structure"
                    )
                else:
                    from src.review.knowledge_path_v1 import is_structural_projection
                    acceptable = (
                        review_lane(target, review_path=review_path) == "fast"
                        and is_structural_projection(target)
                    )
                if not acceptable:
                    raise ConsoleError("fast_lane_heading_required")
            updated: list[dict[str, Any]] = []
            pin = expected_revision
            for object_id in ids:
                token = _STRUCTURE_CONFIRMATION.set(review_path != "boom")
                try:
                    rows = self.review_object(
                        actor_id=actor_id,
                        snapshot_id=snapshot_id,
                        object_id=object_id,
                        decision="approve",
                        confirmed_object_type=structure_type,
                        expected_revision=pin,
                        interaction_evidence=interaction_evidence,
                    )
                finally:
                    _STRUCTURE_CONFIRMATION.reset(token)
                if pin is not None:
                    pin = self.objects_revision(snapshot_id)
                refreshed = next(row for row in rows if row["object_id"] == object_id)
                mark_four_eyes_on_object(refreshed, confirmed_type="heading")
                stamp_canonical_hashes(refreshed)
                updated.append(deepcopy(refreshed))
            return updated

    def correct_object(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_id: str,
        patch: dict[str, Any],
        additional_source_fragments: list[dict[str, Any]] | None = None,
        materialisation_decision: dict[str, Any] | None = None,
        source_repair_spec: dict[str, Any] | None = None,
        rereview_scope: str = "document",
        expected_revision: str | None = None,
    ) -> dict[str, Any]:
        account = self._account(actor_id)
        if "researcher" not in account["roles"] and "reviewer" not in account["roles"]:
            raise ConsoleError("correction_role_required")
        if rereview_scope not in {"document", "object"}:
            raise ConsoleError("unknown_rereview_scope")
        if self.snapshot_is_published(snapshot_id):
            raise ConsoleError("published_working_revision_immutable")
        if "researcher" not in account["roles"] and actor_id not in self._envelope(snapshot_id)["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        current, revision = self.snapshot_objects_and_revision(snapshot_id)
        if expected_revision is not None and expected_revision != revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=revision)
        target = next((row for row in current if row["object_id"] == object_id), None)
        if target is None:
            raise ConsoleError("unknown_object")
        correction_input = deepcopy(target)
        if (target.get('metadata') or {}).get('human_annotation'):
            raise ConsoleError('annotation_source_owned')
        correction_input['governance']['validation_status'] = 'revise'
        revised = create_revision(
            correction_input,
            patch,
            actor=account["username"],
            schema_path=self.schema_path,
            ledger=None,
            snapshot_id=None,
        )
        if additional_source_fragments:
            provenance = revised.setdefault("provenance", {})
            refs = list(provenance.get("source_fragments") or [])
            known = {str(ref.get("raw_object_id") or "") for ref in refs}
            for ref in additional_source_fragments:
                raw_id = str(ref.get("raw_object_id") or "")
                if raw_id and raw_id not in known:
                    refs.append(deepcopy(ref))
                    known.add(raw_id)
            provenance["source_fragments"] = refs
            stamp_canonical_hashes(revised)
            errors = schema_errors(revised, self.schema_path)
            if errors:
                raise ConsoleError("revision_schema_invalid", " | ".join(errors))
        # Repair provenance and cleanup are preparation, never later activations.
        if source_repair_spec is not None:
            revised["provenance"]["source_fragments"] = deepcopy(additional_source_fragments or [])
        revised.setdefault("metadata", {}).pop("review_passage", None)
        if revised.get("object_type") not in {"document", "heading"}:
            revised["object_type"] = "unclassified"
        revised.pop("confirmed_object_type", None)
        stamp_canonical_hashes(revised)
        envelope = self._tree_envelope(snapshot_id)
        from src.vorming.decision_unit_construction_v1 import KEY as LEGACY_UNIT_KEY, _formed_by_route
        decision_tree_unit = review_path_for_klasse(envelope["class"]) == "boom" and _formed_by_route(target)
        if (target.get("metadata") or {}).get(LEGACY_UNIT_KEY):
            # Formation logic of the retired route is gone; a new selection needs a successor revision.
            raise ConsoleError("decision_unit_legacy_revision_retired")
        if review_path_for_klasse(envelope["class"]) != "boom" or decision_tree_unit:
            source_path, _ = self._verified_source_bytes(envelope)
            fragments = self._read_source_fragments(envelope, source_path)
            if materialisation_decision is not None:
                from src.vorming.knowledge_materialisation_v1 import materialise_knowledge_candidates, MaterialisationError
                try:
                    materialised = materialise_knowledge_candidates(
                        [materialisation_decision], document_id=envelope["document_id"], fragments=fragments
                    )[0]
                except MaterialisationError as exc:
                    raise ConsoleError("pre_review_llm_proposal_rejected", exc.code) from exc
                if revised["content"]["clean_text"] != materialised["clean_text"]:
                    raise ConsoleError("materialisation_text_mismatch")
                revised["content"]["raw_text"] = materialised["clean_text"]
                semantic = revised.setdefault("metadata", {}).setdefault("semantic_passage", {})
                semantic.update(materialised["semantic_passage"])
                from src.vorming.semantic_transform_generic_v1 import _fragment_ref
                raw_by_id = {row["fragment_id"]: row for row in fragments}
                revised["provenance"]["source_fragments"] = [
                    deepcopy(_fragment_ref(raw_by_id[fragment_id]))
                    for fragment_id in materialised["source_fragment_ids"]
                ]
                stamp_canonical_hashes(revised)
            from src.vorming.knowledge_materialisation_v1 import validate_materialised_candidate
            semantic = (revised.get("metadata") or {}).get("semantic_passage") or {}
            if semantic.get("selection_origin") == "proposal_selected":
                try:
                    validate_materialised_candidate(revised, fragments=fragments)
                    if revised["content"].get("raw_text") != revised["content"]["clean_text"]:
                        raise ValueError("materialisation_raw_text_mismatch")
                    from src.vorming.source_bound_fields_v2 import rebind_revision_evidence
                    rebind_revision_evidence(target, revised, fragments=fragments)
                except (ValueError, KeyError, TypeError) as exc:
                    raise ConsoleError(str(exc)) from exc
            peers = [
                revised if row.get("object_id") == object_id else row
                for row in current
            ]
            if decision_tree_unit:
                from src.vorming.decision_unit_construction_v1 import apply_gate
                gated = apply_gate(peers, source_hash=envelope["sha256"], graph=envelope.get("decision_graph"),
                                   inventory=envelope.get("decision_graph_evidence"))
            else:
                gated = apply_admission_gate(
                    peers,
                    klasse=envelope["class"],
                    fragments=fragments,
                    document_version=envelope["version"],
                    source_hash=envelope["sha256"],
                )
            revised = next(row for row in gated if row["object_id"] == object_id)
            if (semantic.get("selection_origin") == "proposal_selected" and not decision_tree_unit
                    and not admission_of(revised)):
                raise ConsoleError("correction_admission_missing")
            revised = apply_passage_register([revised])[0]
        else:
            from src.vorming.decision_unit_construction_v1 import apply_gate
            peers = [revised if row.get("object_id") == object_id else row for row in current]
            apply_gate(peers, source_hash=envelope["sha256"], graph=envelope.get("decision_graph"),
                       inventory=envelope.get("decision_graph_evidence"))
            revised = apply_passage_register([revised])[0]
        if source_repair_spec is not None:
            # The construction kernel may reorder/expand raw references. Verify
            # its complete result, never new text against predecessor evidence.
            revised["provenance"]["source_fragments"] = self._verified_finalized_source_refs(
                snapshot_id, revised, revised["provenance"]["source_fragments"])
            revised["provenance"].update(self._source_repair_provenance_patch(source_repair_spec))
        revised = revise_object(target, revised, snapshot_id=snapshot_id,
                                reason=patch["reason"], actor=account["username"], force=True)
        stamp_canonical_hashes(revised)
        errors = schema_errors(revised, self.schema_path)
        if errors:
            raise ConsoleError("revision_schema_invalid", " | ".join(errors))
        history = self._load_objects(snapshot_id)
        history.append(revised)
        new_envelopes: dict[str, Any] | None = None
        if rereview_scope == "document":
            new_envelopes = deepcopy(review_envelopes_view(self))
            new_envelope = deepcopy(envelope)
            if '_document_inputs' in new_envelope:
                from src.workflows.processing_archives_v1 import TREE_FIELDS
                new_envelope={k:v for k,v in new_envelope.items() if k not in TREE_FIELDS}
            new_envelopes[snapshot_id] = new_envelope
        new_bindings = deepcopy(review_bindings_view(self))
        new_bindings[snapshot_id] = invalidate_for_object(new_bindings.get(snapshot_id, []), object_id)
        def record_correction():
            append_event(self._ledger_path, event_type="revision_created", object_id=object_id,
                         object_version=revised["object_version"], actor=account["username"],
                         details={"previous_object_version": target["object_version"],
                                  "revision_patch_hash": revised["provenance"]["revision_patch_hash"],
                                  "reason": patch["reason"]})
            append_event(self._ledger_path, event_type="quality_object_corrected", object_id=object_id,
                         object_version=revised["object_version"], actor=account["username"],
                         details={"snapshot_id": snapshot_id,
                                  "quality_evidence": review_evidence(envelope, target, revised)})
        with self._store_write_lock():
            try:
                transaction = (self._reprocessing_transaction(snapshot_id)
                               if getattr(self, "workflow_document_store", None) is not None
                               else nullcontext())
                with transaction:
                    self._reload_store_locked()
                    self._assert_source_work_unchanged(envelope, revision, "published_working_revision_immutable")
                    self._require_mutable_working_revision(snapshot_id)
                    if review_path_for_klasse(envelope["class"]) != "boom":
                        pinned_path, _ = self._verified_source_bytes(envelope)
                        if self._read_source_fragments(envelope, pinned_path) != fragments:
                            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT, current_revision=self.objects_revision(snapshot_id))
                    current_actor = self._account(actor_id)
                    if not {"researcher", "reviewer"}.intersection(current_actor["roles"]):
                        raise ConsoleError("correction_role_required")
                    if "researcher" not in current_actor["roles"] and actor_id not in self._envelope(snapshot_id)["named_reviewers"]:
                        raise ConsoleError("reviewer_not_named_on_snapshot")
                    from src.review.ko_transitions_v1 import apply_ko_event
                    apply_ko_event(current=target, prepared=revised, event='correct',
                        review_path=review_path_for_klasse(envelope['class']),
                        after_bindings=new_bindings.get(snapshot_id, []))
                    self._commit_prepared_store(
                        objects=(snapshot_id, history),
                        envelopes=new_envelopes,
                        bindings=new_bindings,
                        snapshot_id=snapshot_id,
                        expected_revision=revision,
                        ledger_fn=record_correction,
                    )
            except Exception:
                self._recover_after_failed_correction()
                raise
        return deepcopy(revised)

    def _recover_after_failed_correction(self) -> None:
        """Restore in-process maps after a failed correction; NOOIT replace the original error."""
        try:
            self._reload_store_locked()
            refresh = getattr(self, "_refresh_review_runtime", None)
            if refresh is not None:
                refresh()
        except Exception as recovery_exc:
            import logging
            logging.getLogger(__name__).warning(
                "correction_recovery_failed error_type=%s", type(recovery_exc).__name__)

    def accept_source_continuation(
        self,
        *,
        actor_id: str,
        snapshot_id: str,
        object_id: str,
        expected_revision: str | None = None,
    ) -> dict[str, Any]:
        """Create a reviewable revision from one literal adjacent continuation."""
        reviewer = self._require_role(actor_id, "reviewer")
        envelope = self._envelope(snapshot_id)
        if actor_id not in envelope["named_reviewers"]:
            raise ConsoleError("reviewer_not_named_on_snapshot")
        current = self.snapshot_objects(snapshot_id, for_update=True)
        index = next((i for i, row in enumerate(current) if row.get("object_id") == object_id), -1)
        if index < 0:
            raise ConsoleError("unknown_object")
        target = current[index]
        if (target.get('metadata') or {}).get('human_annotation'):
            raise ConsoleError('annotation_source_owned')
        proposal = admission_of(target).get("expand_merge") or {}
        parts = list(proposal.get("parts") or [])
        if (
            proposal.get("kind") != "sentence_continuation"
            or not proposal.get("source_bound")
            or len(parts) != 2
        ):
            raise ConsoleError("source_continuation_not_available")
        neighbor = None
        for row in current[index + 1 :]:
            if row.get("object_type") == "document" or row.get("object_type") == "heading" or row.get("proposed_object_type") == "heading":
                continue
            neighbor = row
            break
        neighbor_text = re.sub(r"\s+", " ", str((neighbor or {}).get("content", {}).get("clean_text") or "")).strip()
        if neighbor is None or not neighbor_text.startswith(parts[1]):
            raise ConsoleError("source_continuation_changed")
        merged_text = re.sub(r"\s+", " ", str(proposal.get("merged_text") or "")).strip()
        target_text = re.sub(r"\s+", " ", str((target.get("content") or {}).get("clean_text") or "")).strip()
        if parts[0] != target_text or merged_text != f"{parts[0]} {parts[1]}":
            raise ConsoleError("source_continuation_changed")
        target_source = researcher_visible_prose(
            str(self.open_source_passage(snapshot_id=snapshot_id, object_id=object_id).get("passage") or "")
        )
        neighbor_source = researcher_visible_prose(
            str(self.open_source_passage(snapshot_id=snapshot_id, object_id=str(neighbor["object_id"])).get("passage") or "")
        )
        if parts[0] not in target_source or parts[1] not in neighbor_source:
            raise ConsoleError("source_continuation_not_literal")

        # Validate the expanded selection before writing review or revision evidence.
        from src.vorming.knowledge_materialisation_v1 import materialise_knowledge_candidates, MaterialisationError
        source_path, _ = self._verified_source_bytes(envelope)
        fragments = self._read_source_fragments(envelope, source_path)
        spans = deepcopy((target.get("metadata") or {}).get("semantic_passage", {}).get("spans") or [])
        following = deepcopy((neighbor.get("metadata") or {}).get("semantic_passage", {}).get("spans") or [])
        if not spans or len(following) != 1:
            raise ConsoleError("materialisation_span_invalid")
        following[0]["end"] -= len(neighbor_text) - len(parts[1])
        if (spans[-1]["block_id"] == following[0]["block_id"]
                and following[0]["start"] == spans[-1]["end"] + 1):
            spans[-1]["end"] = following[0]["end"]
        else:
            spans.extend(following)
        selection = {"decision_kind": "semantic_selection", "selection_origin": "proposal_selected",
                     "spans": spans, "source_text": merged_text}
        try:
            materialise_knowledge_candidates([selection], document_id=envelope["document_id"], fragments=fragments)
        except MaterialisationError as exc:
            raise ConsoleError("pre_review_llm_proposal_rejected", exc.code) from exc

        return self.correct_object(
            actor_id=reviewer["account_id"],
            snapshot_id=snapshot_id,
            object_id=object_id,
            patch={
                "reason": "Afgebroken zin aangevuld met direct aansluitende brontekst.",
                "operations": [
                    {"op": "set", "path": "content.clean_text", "value": merged_text},
                    {"op": "set", "path": "content.raw_text", "value": merged_text},
                ],
            },
            additional_source_fragments=list((neighbor.get("provenance") or {}).get("source_fragments") or []),
            materialisation_decision=selection,
            rereview_scope="object",
            expected_revision=expected_revision,
        )

    def silently_edit_object(self, snapshot_id: str, object_id: str, _patch: dict[str, Any]) -> None:
        self._envelope(snapshot_id)
        raise ConsoleError("cannot_silently_mutate")

    def technical_publication_readiness(
        self,
        *,
        snapshot_id: str,
        envelope: dict[str, Any] | None = None,
        objects: list[dict[str, Any]] | None = None,
        bindings: list[dict[str, Any]] | None = None,
        fragments: list[dict[str, Any]] | None = None,
        object_id: str | None = None,
    ) -> dict[str, Any]:
        """Read the existing technical gates without action authorization."""
        context_supplied = objects is not None
        envelope = self._formation_envelope(snapshot_id,envelope=envelope)
        if envelope.get('decision_graph'):
            envelope=self._tree_envelope(snapshot_id,envelope=envelope)
        if self.snapshot_is_published(snapshot_id):
            return {
                "snapshot_id": snapshot_id,
                "publish_allowed": False,
                "state": "published",
                "blockers": ["already_published"],
                "g2": "PASS",
                "publishable_object_ids": [],
                "publishable_object_count": 0,
                "four_eyes_advice_count": self._four_eyes_advice_count(snapshot_id, envelope),
            }
        if envelope.get("publication_eligibility") == PRE_REVIEW_BLOCKED:
            return {
                "snapshot_id": snapshot_id,
                "independence_satisfied": False,
                "tuple_authorization": False,
                "four_eyes_required": False,
                "four_eyes_satisfied": True,
                "envelope_review_passes_authorizes": False,
                "publish_allowed": False,
                "state": envelope["state"],
                "blockers": ["pre_review_processing_incomplete"],
                "g2": (
                    "PASS"
                    if is_g2_locator(envelope.get("immutable_storage_locator"))
                    else "BLOCKED"
                ),
                "object_contracts": [],
                "publishable_object_ids": [],
                "publishable_object_count": 0,
            }
        objects = self.snapshot_objects(snapshot_id) if objects is None else list(objects)
        all_bindings = (
            self.object_review_bindings(snapshot_id, objects=objects)
            if bindings is None
            else list(bindings)
        )
        bindings = [
            row
            for row in all_bindings
            if row.get("valid") and row.get("decision") == "approve"
            and (object_id is None or row.get("object_id") == object_id)
        ]
        from src.review.knowledge_path_v1 import is_structural_projection
        review_path = review_path_for_klasse(envelope["class"])
        approved_ids = {str(row.get("object_id") or "") for row in bindings}
        publishable = [
            obj
            for obj in objects
            if obj.get("object_type") != "document"
            and not is_structural_projection(obj)
            and str(obj.get("object_id") or "") in approved_ids
            and (obj.get("governance") or {}).get("validation_status") == "approved"
        ]
        uploader = envelope.get("uploader_account_id")
        uploader = uploader if isinstance(uploader, str) and uploader.strip() else ""
        others = [
            row
            for row in bindings
            if row.get("reviewer_id") != uploader
        ]
        blockers: list[str] = []
        if not uploader:
            # Sherlock-voorwaarde 3: lege of ontbrekende uploader MOET fail-closed.
            blockers.append("uploader_identity_missing")
        from src.vorming.recoverable_formation_v1 import incomplete
        if incomplete(envelope) and fragments is None and not context_supplied:
            from src.vorming.source_preparation_context_v1 import stored_extraction
            try:
                fragments = stored_extraction(envelope)
            except ConsoleError:
                fragments = None
        if incomplete(envelope, objects=objects, bindings=all_bindings, fragments=fragments):
            blockers.append("source_formation_incomplete")
        independence = bool(others)
        from src.review.review_policy_v1 import participants, object_policy, validate_policy
        policy = envelope.get("review_policy")
        if policy is not None:
            try:
                from src.review.review_policy_v1 import required_reviewers
                policy = validate_policy(policy)
                from src.review.review_policy_v1 import archived_required
                if archived_required(policy):
                    blockers.append("archived_required_review_unfilled")
                for reviewer_id in required_reviewers(policy):
                    account = self._require_role(reviewer_id, "reviewer")
                    if account.get("retirement") or _is_forbidden_identity(account["username"]):
                        raise ConsoleError("invalid_review_policy")
                if set(envelope["named_reviewers"]) != set(participants(policy)):
                    blockers.append("review_policy_membership_conflict")
                if any(object_policy(obj) != policy for obj in objects):
                    blockers.append("review_policy_projection_mismatch")
            except (ValueError, ConsoleError):
                blockers.append("invalid_review_policy")
            independence = True
        review_configuration = None
        if policy is None and envelope.get("review_configuration") is not None:
            # 2b-3: de poort leest de opgeslagen B10-configuratie; alleen ``chosen`` wijzigt het gedrag.
            from src.review.review_configuration_v1 import effective_configuration
            effective = effective_configuration({**envelope, "uploader_account_id": uploader})
            if effective["needs_choice"]:
                blockers.append("review_configuration_invalid")
            elif effective["source"] == "chosen":
                review_configuration = envelope["review_configuration"]
                # Review #631 A/A2 (Metis optie b): elk publiceerbaar object én elk object met een
                # open reviewplicht (dezelfde set als de readiness telt) MOET de regel van het contract halen.
                from src.review.four_eyes_v1 import eligible_tuple_reviewers
                from src.review.review_configuration_v1 import configured_approval
                from src.review.review_duty_v1 import review_duties
                duty_fragments = fragments
                if duty_fragments is None and not context_supplied:
                    from src.vorming.source_preparation_context_v1 import stored_extraction
                    try:
                        duty_fragments = stored_extraction(envelope)
                    except ConsoleError:
                        duty_fragments = None
                # Zonder brontekst zijn open plichten onzichtbaar: dan MOET de check dicht (fail-closed).
                if duty_fragments is None and review_path != "boom":
                    blockers.append("review_configuration_source_text_unavailable")
                counted = set() if duty_fragments is None and review_path != "boom" else {
                    str(obj.get("object_id") or "") for obj in publishable} | {
                    duty["object_id"] for duty in review_duties(
                        objects, review_path=review_path, bindings=all_bindings, fragments=duty_fragments)
                    if object_id is None or duty["object_id"] == object_id
                }
                independence = bool(counted) and all(
                    configured_approval(effective, {str(row.get("reviewer_id") or "") for row in
                                                    eligible_tuple_reviewers(all_bindings, object_id=object_id,
                                                                             uploader_id=uploader)},
                                        uploader_id=uploader)[0]
                    for object_id in counted)
        from src.vorming.decision_graph_v1 import publication_issues
        blockers.extend(publication_issues(envelope, objects))
        if any((o.get("metadata") or {}).get("decision_graph_contract") for o in objects) and "decision_graph" not in envelope:
            blockers.append("decision_graph_missing")
        try:
            from src.vorming.decision_graph_v1 import verify_source_evidence
            verify_source_evidence(self, envelope, fragments=fragments)
        except (ValueError, OSError):
            blockers.append("decision_graph_source_evidence_mismatch")
        from src.review.source_context_review_v1 import context_issues
        context_blockers = context_issues(objects)
        if context_blockers if object_id is None else object_id in context_blockers:
            blockers.append("source_context_review_incomplete")
        if not independence:
            blockers.append("second_named_reviewer_required")
        if not bindings:
            blockers.append("object_tuple_required")
        four_eyes_needed = False
        four_eyes_ok = True
        contracts = []
        if review_path != "boom" and publishable and fragments is None:
            if context_supplied:
                blockers.append("source_lineage_unavailable")
            else:
                try:
                    source_path, _ = self._verified_source_bytes(envelope)
                    fragments = self._read_source_fragments(envelope, source_path)
                except (ConsoleError, ValueError, OSError):
                    blockers.append("source_lineage_unavailable")
        for obj in publishable:
            if obj.get("object_type") == "document":
                continue
            contract = publish_authorization_contract(
                obj=obj,
                bindings=bindings,
                uploader_id=uploader,
                immutable_locator=envelope.get("immutable_storage_locator"),
                review_path=review_path,
                fragments=fragments,
                review_configuration=review_configuration,
            )
            contracts.append(contract)
            # D-SEC-3: het contract beslist; de console filtert NOOIT zelf.
            blockers.extend(contract["authorization_blockers"])
            if not contract["authorization_ok"] and not contract["authorization_blockers"]:
                blockers.append("publish_authorization_contract_refused")
            if contract["four_eyes_required"]:
                four_eyes_needed = True
                if not contract["four_eyes_satisfied"]:
                    four_eyes_ok = False
        if four_eyes_needed and not four_eyes_ok:
            blockers.append("four_eyes_required")
        locator = envelope.get("immutable_storage_locator")
        if not is_g2_locator(locator):
            blockers.append("blocked_pending_immutable_locator")
        elif self.immutable_source_store is None:
            blockers.append("g2_source_store_unavailable")
        else:
            try:
                source_bytes = self.immutable_source_store.load_verified(str(locator))
                if sha256_bytes(source_bytes) != str(envelope.get("sha256") or ""):
                    blockers.append("g2_source_checksum_mismatch")
            except (G2SourceStoreError, ValueError):
                blockers.append("g2_source_verification_failed")
        if any(schema_errors(obj, self.schema_path) for obj in publishable):
            blockers.append("prepublication_schema_invalid")
        unique = list(dict.fromkeys(blockers))
        g2_pass = not any(
            code
            in {
                "blocked_pending_immutable_locator",
                "g2_source_store_unavailable",
                "g2_source_checksum_mismatch",
                "g2_source_verification_failed",
            }
            for code in unique
        )
        return {
            "snapshot_id": snapshot_id,
            "independence_satisfied": independence,
            "tuple_authorization": bool(contracts) and all(c["tuple_authorization"] for c in contracts),
            "four_eyes_required": four_eyes_needed,
            "four_eyes_satisfied": four_eyes_ok if four_eyes_needed else True,
            "envelope_review_passes_authorizes": False,
            "publish_allowed": not unique and bool(publishable),
            "state": envelope["state"],
            "blockers": unique,
            "g2": "PASS" if g2_pass else "BLOCKED",
            "object_contracts": contracts,
            "four_eyes_advice_count": self._four_eyes_advice_count(
                snapshot_id, envelope, objects=objects, bindings=bindings),
            "publishable_object_ids": [obj["object_id"] for obj in publishable],
            "publishable_object_count": len(publishable),
        }


    def _four_eyes_advice_count(self, snapshot_id, envelope, *, objects=None, bindings=None):
        """Every current risky passage whose advice is not followed, whatever else blocks publication."""
        from src.review.four_eyes_v1 import advice_applies, four_eyes_advice_unfollowed
        from src.review.review_configuration_v1 import effective_configuration
        objects = self.snapshot_objects(snapshot_id) if objects is None else objects
        if bindings is None:
            bindings = [row for row in self.object_review_bindings(snapshot_id)
                        if row.get("valid") and row.get("decision") == "approve"]
        uploader = envelope.get("uploader_account_id")
        uploader = uploader if isinstance(uploader, str) and uploader.strip() else ""
        try:
            effective = effective_configuration({**envelope, "uploader_account_id": uploader})
        except (ValueError, KeyError):
            effective = {"source": None}
        configuration = envelope.get("review_configuration") if effective.get("source") == "chosen" else None
        return sum(four_eyes_advice_unfollowed(obj, bindings, uploader_id=uploader, review_configuration=configuration)
                   for obj in objects if advice_applies(obj))

    def consider_publish(self, *, actor_id: str, snapshot_id: str, tree_input=None) -> dict[str, Any]:
        """Authorize the publisher action boundary, then run total readiness."""
        self._require_role(actor_id, "publisher")
        from src.publication.publication_readiness_v1 import derive_publication_readiness
        return derive_publication_readiness(self, snapshot_id, tree_input=tree_input)

    def _document_release_confirmation(self, snapshot_id: str, envelope: dict[str, Any]) -> str:
        from src.integrity_kernel import stable_hash

        return stable_hash({
            "snapshot_id": snapshot_id,
            "working_revision_id": envelope.get("working_revision_id"),
            "objects_revision": self.objects_revision(snapshot_id),
            "graph": envelope.get("decision_graph"),
            "graph_reviews": envelope.get("decision_graph_reviews"),
            "review_policy": envelope.get("review_policy"),
        })

    def publish(self, *, actor_id: str, snapshot_id: str,
                expected_document_revision: str | None = None) -> dict[str, Any]:
        self._require_role(actor_id,'publisher')

        def prepare_tree(header):
            if (header.get('decision_graph') and '_document_inputs' in header
                    and not self.snapshot_is_published(snapshot_id)):
                return self._tree_envelope(snapshot_id, envelope=header)
            return None

        def apply(tree_input):
            self._reload_store_locked()
            if getattr(self, "object_release_sources", None):
                header = self._envelope(snapshot_id)
                if header.get("class") != "beslisboom" or not header.get("decision_graph"):
                    raise ConsoleError("object_publication_required")
                tree_input = prepare_tree(header)
                current = tree_input if tree_input is not None else header
                if expected_document_revision != self._document_release_confirmation(snapshot_id, current):
                    raise ConsoleError("document_release_selection_changed")
            return self._publish_locked(actor_id=actor_id, snapshot_id=snapshot_id, tree_input=tree_input)

        tree_input = None
        if not getattr(self, "object_release_sources", None):
            tree_input = prepare_tree(self._envelope(snapshot_id))
        with self._store_write_lock():
            documents = getattr(self, "workflow_document_store", None)
            reviews = getattr(self, "workflow_review_store", None)
            if documents is not None and reviews is not None:
                from src.workflows.workflow_transaction_v1 import workflow_transaction
                # Context review and publication share this snapshot barrier.
                with workflow_transaction(reviews) as connection:
                    connection.execute("SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE",
                                       (snapshot_id,))
                    return apply(tree_input)
            return apply(tree_input)

    def live_snapshot(self, *, family: str, class_: str) -> dict[str, Any] | None:
        envelopes = self.list_document_cards()
        live = [
            envelope
            for envelope in envelopes
            if envelope["family"] == family and envelope["class"] == class_ and envelope.get("is_live_capture")
        ]
        if not live:
            return None
        live.sort(key=lambda row: row["acquired_at"])
        return self._receipt(self._envelope(live[-1]["snapshot_id"]))

    def select_for_question(self, *, family: str, asked_class: str) -> list[dict[str, Any]]:
        envelopes = self.list_document_cards()
        if asked_class not in ALLOWED_CLASSES:
            raise ConsoleError("invalid_class")
        matching = [
            envelope
            for envelope in envelopes
            if envelope["family"] == family and envelope["class"] == asked_class
        ]
        heavier_present = any(
            CLASS_ORDER[envelope["class"]] > CLASS_ORDER[asked_class]
            for envelope in envelopes
            if envelope["family"] == family
        )
        if not matching and heavier_present:
            return []
        # Never fill a heavier asked class with a lighter sibling.
        out: list[dict[str, Any]] = []
        for envelope in matching:
            for obj in self.snapshot_objects(envelope["snapshot_id"]):
                out.append(
                    {
                        "snapshot_id": envelope["snapshot_id"],
                        "object_id": obj["object_id"],
                        "class": envelope["class"],
                        "family": envelope["family"],
                        "sha256": envelope["sha256"],
                    }
                )
        return out

    @diagnostic_phase("document_list")
    def list_envelopes(self) -> list[dict[str, Any]]:
        return [self._receipt(row) for row in self._envelopes.values()]

    def resolve_document(self, *, title: str, version: str, family: str) -> dict[str, Any]:
        """Map researcher-visible document identity onto the kernel snapshot."""
        envelopes = self.list_document_cards()
        wanted = (title.strip(), version.strip(), family.strip())
        matches = [
            row
            for row in envelopes
            if (row["title"], row["version"], row["family"]) == wanted
        ]
        if not matches:
            raise ConsoleError("unknown_document")
        if len(matches) > 1:
            raise ConsoleError("document_not_unique")
        return self._receipt(self._envelope(matches[0]["snapshot_id"]))

    def move_family_document(
        self,
        *,
        actor_id: str,
        title: str,
        version: str,
        family: str,
        new_family: str,
    ) -> dict[str, Any]:
        document = self.resolve_document(title=title, version=version, family=family)
        return self.move_family(
            actor_id=actor_id,
            snapshot_id=document["snapshot_id"],
            new_family=new_family,
        )

    def promote_class_document(
        self,
        *,
        actor_id: str,
        title: str,
        version: str,
        family: str,
        new_class: str,
    ) -> dict[str, Any]:
        document = self.resolve_document(title=title, version=version, family=family)
        return self.promote_class(
            actor_id=actor_id,
            snapshot_id=document["snapshot_id"],
            new_class=new_class,
        )

    def researcher_path(self) -> dict[str, Any]:
        return {
            "surface": "operations_console",
            "room": "ingest",
            "first_envelope_family": "continentie",
            "engineer_only_parallel_path": False,
            "product_api": "separate_machine_door",
        }
