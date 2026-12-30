"""Task identity across large revisions and pre-existing PostgreSQL contexts.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from src.vorming.semantic_replay_v1 import stable_json_hash
from src.workflows.formation_task_store_v1 import FormationTaskStore
from tests.test_formation_task_store_postgres import prepared


def retain(store, envelope, data, revision):
    with store.documents._connect() as con:
        return store.retain_input(
            con, envelope=envelope, validator_input=data,
            semantic_identity=envelope["semantic_replay"]["identity"], expected_revision=revision,
        )


def original_key(ref, envelope, revision):
    return stable_json_hash({
        "artifact_id": ref["artifact_id"],
        "semantic_hash": stable_json_hash(envelope["semantic_replay"]["identity"]),
        "expected_revision": revision,
    })


def test_large_revision(tmp_path, production_console):
    console, envelope, data = prepared(tmp_path, production_console)
    store = FormationTaskStore(console.workflow_document_store)
    revision = ",".join(stable_json_hash(i) for i in range(90))
    ref = retain(store, envelope, data, revision)
    assert store.resolve_preparation(ref)["input"]["expected_revision"] == revision
    assert store.task_results(ref["context_id"]) == []
    assert retain(store, envelope, data, revision) == ref
    changed = retain(store, envelope, data, revision + "x")
    assert changed["context_id"] != ref["context_id"]
    assert changed["artifact_id"] != ref["artifact_id"]


def test_existing_context(tmp_path, production_console):
    console, envelope, data = prepared(tmp_path, production_console)
    store = FormationTaskStore(console.workflow_document_store)
    revision = "é" * 1100
    ref = retain(store, envelope, data, revision)
    # Represent a long but indexable revision written by the previous release.
    previous = original_key(ref, envelope, revision)
    assert ref["context_id"] != previous
    with store.documents._connect() as con:
        con.execute("UPDATE workflow.formation_contexts SET context_id=%s, expected_revision=%s "
                    "WHERE context_id=%s", (previous, revision, ref["context_id"]))
    assert retain(store, envelope, data, revision)["context_id"] == previous
    assert store.task_results(previous) == []


def test_short_revision(tmp_path, production_console):
    console, envelope, data = prepared(tmp_path, production_console)
    store = FormationTaskStore(console.workflow_document_store)
    revision = "v1"
    ref = retain(store, envelope, data, revision)
    assert ref["context_id"] == original_key(ref, envelope, revision)
    assert store.resolve_input(ref) == data
