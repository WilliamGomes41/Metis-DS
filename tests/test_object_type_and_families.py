"""Object type confirmation and family moves across a PostgreSQL restart.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import pytest

from src.console_error import ConsoleError
from src.integrity_kernel import stamp_canonical_hashes
from tests.ko_review_fixture_support import affirmative_assessment
from tests.production_support import restart_production
from tests.semantic_fixture_support import bind_fixture_selections, install_fixture_history
from tests.test_azure_source_processing import ImmutableBlobFixture
from tests.test_v228_structural_heading_nav_and_confirmed_strength_gate import (
    _accounts, _ingest, _non_document, _text_of,
)


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
@pytest.mark.parametrize("operation", ["type", "family"])
def test_document_and_review_writes(production_console, tmp_path, monkeypatch, azure, operation):
    source = ImmutableBlobFixture()

    def start(root):
        return production_console(root=tmp_path / root, azure=azure, immutable_source_store=source,
                                  processing_binder=bind_fixture_selections)

    console = start("before")
    accounts = _accounts(console)
    receipt = _ingest(console, accounts)
    sid = receipt["snapshot_id"]
    rows = console.snapshot_objects(sid)
    oid = next(row["object_id"] for row in _non_document(rows) if "Bespreek" in _text_of(row))
    revision = console.objects_revision(sid)
    events = console.workflow_review_store.read_events()
    bindings = console.object_review_bindings(sid)
    publisher = accounts["publisher"]["account_id"]
    reviewer = accounts["reviewer"]["account_id"]

    def execute(owner, actor, expected=revision):
        if operation == "family":
            return owner.move_family(actor_id=actor, snapshot_id=sid, new_family="  Zorg   thuis ")
        return owner.confirm_object_type(actor_id=actor, snapshot_id=sid, object_id=oid,
                                         confirmed_object_type="explanation", expected_revision=expected)

    if operation == "type":
        with pytest.raises(ConsoleError, match="reviewer_role_required"):
            execute(console, publisher)
        with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
            execute(console, reviewer, "stale")
        actor = reviewer
    else:
        with pytest.raises(ConsoleError, match="curator_role_required"):
            execute(console, reviewer)
        actor = publisher

    write = console._write_prepared_document_state

    def interrupt(**kwargs):
        write(**kwargs)
        raise RuntimeError("interrupted document write")

    with monkeypatch.context() as patch:
        patch.setattr(console, "_write_prepared_document_state", interrupt)
        with pytest.raises(RuntimeError, match="interrupted document write"):
            execute(console, actor)

    retry = start("retry")
    assert retry._envelope(sid)["family"] == receipt["family"]
    assert retry.snapshot_objects(sid) == rows
    assert retry.object_review_bindings(sid) == bindings
    assert retry.workflow_review_store.read_events() == events
    result = execute(retry, actor)
    after = start("after")
    assert after._envelope(sid)["sha256"] == receipt["sha256"]
    if operation == "family":
        assert after.resolve_family_label("ZORG THUIS") == result["family"] == "Zorg thuis"
        assert after.family_tree()["families"]["Zorg thuis"]["children"][0]["snapshot_id"] == sid
        assert after.snapshot_objects(sid) == rows
        assert after.object_review_bindings(sid) == bindings
    else:
        current = next(row for row in after.snapshot_objects(sid) if row["object_id"] == oid)
        assert current["confirmed_object_type"] == result["object_type"] == "explanation"
        assert after.objects_revision(sid) != revision
        assert after._envelope(sid)["family"] == receipt["family"]


@pytest.mark.parametrize("gate", [None, " allowed "])
def test_invalid_admission_preserves_review_on_refused_type_change(production_console, tmp_path, gate):
    console = production_console(root=tmp_path, processing_binder=bind_fixture_selections)
    accounts = _accounts(console)
    sid = _ingest(console, accounts)["snapshot_id"]
    reviewer = accounts["reviewer"]["account_id"]
    oid = next(row["object_id"] for row in _non_document(console.snapshot_objects(sid))
               if "Bespreek" in _text_of(row))
    console.review_object(actor_id=reviewer, snapshot_id=sid, object_id=oid, decision="approve",
                          confirmed_object_type="recommendation", recommendation_strength="doen",
                          assessment=affirmative_assessment(), evidence_not_applicable=True)
    # Model an existing malformed row with a historical binding, without a new reviewer decision.
    history = console._load_objects(sid)
    version = next(row["object_version"] for row in console.snapshot_objects(sid) if row["object_id"] == oid)
    row = next(r for r in history if r["object_id"] == oid and r["object_version"] == version)
    if gate is None:
        del row["metadata"]["admission"]
    else:
        row["metadata"]["admission"]["gate_result"] = gate
    stamp_canonical_hashes(row)
    install_fixture_history(console, sid, history)
    revision = console.objects_revision(sid)
    bindings = console.object_review_bindings(sid)
    assert any(binding["object_id"] == oid for binding in bindings)
    events = console.workflow_review_store.read_events()

    with pytest.raises(ConsoleError, match="blocked_candidate_not_reviewable"):
        console.confirm_object_type(actor_id=reviewer, snapshot_id=sid, object_id=oid,
                                    confirmed_object_type="explanation", expected_revision=revision)

    with pytest.raises(ConsoleError, match="content_duty_required"):
        console.review_object(actor_id=reviewer, snapshot_id=sid, object_id=oid, decision="approve",
                              confirmed_object_type="explanation", assessment=affirmative_assessment(),
                              evidence_not_applicable=True, expected_revision=revision)
    with pytest.raises(ConsoleError, match="content_duty_required"):
        console.approve_second_review(actor_id=accounts["researcher"]["account_id"], snapshot_id=sid,
                                      object_id=oid, expected_revision=revision, assessment=affirmative_assessment())

    restarted = restart_production(console)
    assert restarted.objects_revision(sid) == revision
    assert restarted._load_objects(sid) == history
    assert restarted.object_review_bindings(sid) == bindings
    assert restarted.workflow_review_store.read_events() == events
