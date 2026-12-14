"""Record an explicit, source-bound explanation for an unresolved page."""
from copy import deepcopy
import uuid

from src.console_error import ConsoleError
from src.vorming.docling_contract_v1 import PAGES_UNRESOLVED
from src.vorming.processing_retry_v1 import now
from src.vorming.source_selection_authorization_v1 import authorize


SOURCE_PAGE_ACCOUNTING_CATEGORIES = {
    "colofon_of_copyright": "Colofon, copyright of contactgegevens",
    "lege_of_scheidingspagina": "Lege pagina of scheidingspagina",
    "navigatie": "Inhoudsopgave of andere navigatie",
    "geen_kennisinhoud": "Andere inhoud zonder kennis voor Metis",
}


def account_source_page(self, *, actor_id, snapshot_id, page, category, note):
    """Record why one unresolved source page holds no knowledge content.

    Append-only and bound to the page's exact current findings and source
    hash. Extraction then leaves that page out whole; a changed finding is
    unresolved again. Only before any candidate exists, so no formed work
    silently loses or gains source.
    """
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
