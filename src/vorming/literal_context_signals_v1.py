"""Literal context signals used in admission and the full source window."""
from __future__ import annotations

import re


_COMPARISON_RE = re.compile(
    r"\b(?:vaker|minder vaak|meer dan|vergeleken|ten opzichte|versus|t\.o\.v\.)\b",
    re.I,
)


_COMPARISON_TARGET_RE = re.compile(
    r"\b(?:dan|vergeleken met|ten opzichte van)\s+\S+",
    re.I,
)


_ABBREV_RE = re.compile(r"\b[A-Za-z]{0,3}[A-Z][A-Za-z&]{1,10}\b")


_KNOWN_ABBREVS = {
    "V&VN": "Verpleegkundigen & Verzorgenden Nederland",
}


_REF_RE = re.compile(
    r"\bzie\s+(?:tabel|hoofdstuk|paragraaf|figuur|§)\s*\d*",
    re.I,
)


DEFINITION_CUE_RE = re.compile(
    r"\b(?:is een|wordt genoemd|definitie|betekent"
    # A definite article needs a description, not just "Vandaag is de temperatuur stabiel".
    r"|is (?:de|het)(?=(?: [\w-]+){1,3} (?:die|dat|waarbij|tussen) [^\W\d_]))\b",
    re.I,
)


_EXCEPTION_RE = re.compile(
    r"\b(?:tenzij|behalve|uitgezonderd|uitzondering)\b",
    re.I,
)


_CONDITION_RE = re.compile(
    r"\b(?:wanneer|indien|mits|bij een|voorwaarde)\b",
    re.I,
)


def leading_condition_cue(text: str) -> re.Match[str] | None:
    """A literal conditional opening followed by a comma in the same text."""
    return re.match(r"^(?:Als|Wanneer|Indien|Bij)\b", text, re.I) if "," in text else None


def _scan_comparisons(text: str) -> tuple[list[str], list[str]]:
    markers = [m.group(0) for m in _COMPARISON_RE.finditer(text or "")]
    targets = [m.group(0) for m in _COMPARISON_TARGET_RE.finditer(text or "")]
    return markers, targets


def _scan_abbreviations(text: str) -> tuple[list[str], list[str]]:
    detected: list[str] = []
    resolved: list[str] = []
    for match in _ABBREV_RE.finditer(text or ""):
        token = match.group(0)
        caps = sum(1 for char in token if char.isupper())
        if caps < 2 or len(token) > 8:
            continue
        if token not in detected:
            detected.append(token)
        if token in _KNOWN_ABBREVS and token not in resolved:
            resolved.append(token)
    return detected, resolved


def _scan_references(text: str) -> list[str]:
    return [m.group(0) for m in _REF_RE.finditer(text or "")]


def _scan_exceptions(text: str) -> list[str]:
    found: list[str] = []
    for match in _EXCEPTION_RE.finditer(text or ""):
        start = match.start()
        snippet = re.sub(r"\s+", " ", (text or "")[start:]).strip().rstrip(".")
        if snippet and snippet not in found:
            found.append(snippet)
    return found


def _scan_conditions(text: str) -> list[str]:
    found: list[str] = []
    for match in _CONDITION_RE.finditer(text or ""):
        start = match.start()
        snippet = re.sub(r"\s+", " ", (text or "")[start:]).strip().rstrip(".")
        if snippet and snippet not in found:
            found.append(snippet)
    return found
