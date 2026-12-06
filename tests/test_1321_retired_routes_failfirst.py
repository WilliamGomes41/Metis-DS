"""Remove each strict marker when the corresponding #1321 writer is retired."""
import json

import pytest
from starlette.testclient import TestClient

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_v1 as annotation
from tests.production_support import application_for
from tests.test_context_proposal_1060 import smetten


class LegacyWriterAccepted(AssertionError):
    """Only the verified pre-cleanup behavior is an expected failure."""


@pytest.mark.xfail(strict=True, raises=LegacyWriterAccepted, reason="#1321 direct source-role writer is still active")
def test_retired_source_role_refuses_both_requests_without_writing(smetten):
    _, _, _, intro, env = smetten
    console, sid, actor = env["console"], env["sid"], env["actor"]
    # Build a valid legacy request without requiring the retired form or writer.
    member = json.dumps([intro["block_id"], intro["start"], intro["end"]], separators=(",", ":"))
    view = annotation.overview(console, actor_id=actor, snapshot_id=sid)
    form = dict(document=sid, command_id="1321-bronrol", expected_generation=str(view["generation"]),
                expected_objects_revision=view["objects_revision"], member=member,
                extraction_hash=view["extraction_hash"], reason="structure:document_structure")

    def count():
        with console.workflow_document_store._connect() as con:
            return con.execute("SELECT count(*) AS n FROM workflow.annotation_versions WHERE snapshot_id=%s",
                               (sid,)).fetchone()["n"]

    with TestClient(application_for(console)) as client:
        assert client.post("/login", data={"username": "voorstel", "password": "human-proposal-secret"},
                           follow_redirects=False).status_code == 303
        before = count()
        observations = []
        for _ in range(2):
            response = client.post("/annotations/source-role", data=form, follow_redirects=False)
            observations.append((response.status_code, count() - before))
    if observations == [(303, 1), (303, 1)]:
        raise LegacyWriterAccepted(observations)
    assert all(status in {404, 405} and writes == 0 for status, writes in observations), observations


@pytest.mark.xfail(strict=True, raises=LegacyWriterAccepted, reason="#1321 semantische proza-ingang accepteert nieuw werk")
def test_retired_prose_refuses_new_work(production_console):
    console = production_console()
    actor = console.create_account(username="onderzoek", password="prose-secret", roles=("researcher",))["account_id"]
    reviewer = console.create_account(username="beoordelaar", password="review-secret", roles=("reviewer",))["account_id"]
    sid = console.receive_source(actor_id=actor, filename="bron.html", content_type="text/html",
                                 data=b"<p>Controleer de huid.</p>", ingest_kind="new", title="Bron", version="1",
                                 date="2026-12-06", live_url="", class_="richtlijn", family="1321",
                                 named_reviewers=[reviewer])["snapshot_id"]
    reserve = getattr(console, "reserve_source_selection", None)
    if reserve is not None:
        try:
            attempt, fresh = reserve(actor_id=actor, snapshot_id=sid, command_id="1321-oude-proza",
                                     expected_revision=console.objects_revision(sid))
        except ConsoleError as exc:
            assert str(exc) in {"prose_model_route_retired", "processing_prose_transition_required", "annotation_required"}, exc
        else:
            assert fresh and attempt["state"] == "running"
            raise LegacyWriterAccepted("New unannotated prose received a semantic processing attempt")
    assert not console._processing_history_envelope(sid).get("processing_attempts")
    assert not console.snapshot_objects(sid, include_blocked=True)
