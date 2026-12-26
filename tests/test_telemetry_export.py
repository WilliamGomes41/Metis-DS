"""Search exports preserve counts only when reported and reject private fields.

The AST check guards the existing export registry against missing literal events.
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import ast
from pathlib import Path

from src.telemetry.export_fields import _EVENTS, export_event


def test_document_search_measurements():
    base = dict(event="annotation_document_search", kind="measurement", role="scope")
    for result in (dict(status="found", offered=2), dict(status="not_found", offered=0),
                   dict(status="failed")):
        event = base | result
        assert export_event(event.copy()) == event


def test_document_search_private_fields():
    public = dict(event="annotation_document_search", role="scope", status="found", offered=1)
    assert export_event(dict(public, passage="private", proposals=[{"text": "private"}])) == public
    assert export_event(dict(public, event="unregistered")) == {"event": "unknown"}


def _literal_events(source):
    for call in ast.walk(ast.parse(source)):
        if not isinstance(call, ast.Call):
            continue
        func = call.func
        if not ((isinstance(func, ast.Name) and func.id == "record_event")
                or (isinstance(func, ast.Attribute) and func.attr == "record_event")):
            continue
        event = call.args[0] if call.args else next(
            (kw.value for kw in call.keywords if kw.arg == "event"), None)
        if isinstance(event, ast.Constant) and isinstance(event.value, str):
            yield event.value


def test_literal_events_have_export_contracts():
    sample = 'record_event("direct"); hub.record_event(event="qualified"); record_event(name)'
    assert set(_literal_events(sample)) == {"direct", "qualified"}
    src = Path(__file__).resolve().parents[1] / "src"
    missing = [(path.relative_to(src), name) for path in src.rglob("*.py")
               for name in _literal_events(path.read_text(encoding="utf-8")) if name not in _EVENTS]
    assert not missing
