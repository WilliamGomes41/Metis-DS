"""Validate source material before computing the command identity or writing files."""
from __future__ import annotations

import os
import re
import unicodedata
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path

from src.console_error import ConsoleError
from src.ingest.ingest_limits_v1 import UrlFetcher
from src.review.beslisboom_path_v1 import boom_freeze_errors, is_live_rest_sole_source, is_live_rest_url


SOURCE_VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+)*$")
YEAR_AS_VERSION_RE = re.compile(r"^(19|20)\d{2}$")
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
NL_DATE_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{4})$")
STORE_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
SAFE_PATH_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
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


def resolve_source(
    *, data: bytes | None, filename: str | None, content_type: str | None,
    url: str | None, live_url: str, review_path: str, has_review_policy: bool, fetch_url: UrlFetcher,
) -> tuple[bytes, str, str]:
    """Return original bytes, normalized filename and kind using the configured URL fetcher."""
    candidate_url = url or live_url or ""
    if review_path == "boom" and is_live_rest_url(candidate_url):
        if data is None or is_live_rest_sole_source(
            data=data or b"",
            live_url=candidate_url,
            filename=filename or "",
        ):
            raise ConsoleError("live_rest_not_sole_source")
    if url:
        data, fetched_type, fetched_name = fetch_url(url)
        filename = filename or fetched_name
        content_type = content_type or fetched_type
    if data is None:
        raise ConsoleError("official_file_or_url_required")
    filename = normalize_upload_filename(filename)
    if review_path == "boom" and has_review_policy and data.startswith(b"%PDF-"):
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
    elif has_review_policy and not boom_freeze_errors(data=data, filename=filename, live_url=live_url or ""):
        kind = "boom"
    else:
        kind = classify_official_file(data, filename, content_type)
    if url and kind == "html":
        raise ConsoleError("live_url_html_not_allowed")
    return data, filename, kind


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
