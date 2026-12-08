"""Execute the production summary SQL against PostgreSQL, compare object sets.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from contextlib import contextmanager
from copy import deepcopy
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.publication.publication_readiness_v1 import review_followup_queues
from src.review.review_duty_v1 import reviewer_route_for, reviewer_route_counts
from src.workflows.workflow_badge_counts_postgres_v1 import _PostgresBadgeCountsMixin
from tests.test_vsa_review_workboard_v1 import _obj


@pytest.fixture
def summary_database(monkeypatch):
    dsn = os.environ.get("METIS_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.fail("PostgreSQL was not bootstrapped during collection")
    import psycopg
    from psycopg.rows import dict_row
    schema = "review_parity_" + uuid4().hex
    con = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
    con.execute(f"CREATE SCHEMA {schema}")
    # Isolated test schema: only columns consumed by the read-only query.
    definitions = {
        "documents": """snapshot_id text, class text, envelope_payload jsonb, publication_eligibility text,
            document_id text DEFAULT 'parity-document', logical_document_id text DEFAULT 'parity-logical', source_id text DEFAULT 'parity-source',
            title text DEFAULT 'Parity', state text DEFAULT 'in_review', source_date date,
            replaces_snapshot_id text, source_version text DEFAULT '1.0', source_sha256 text,
            uploader_account_id text DEFAULT 'a', topic_id text DEFAULT 'parity-topic'""",
        "topics": "topic_id text PRIMARY KEY, display_name text",
        "document_reviewers": "snapshot_id text, account_id text",
        "document_objects": "snapshot_id text, object_id text, position int, payload jsonb",
        "accounts": "account_id text, username text, display_name text",
        "publish_authorizations": "snapshot_id text, object_id text, reviewer_account_id text, valid bool, decision text, object_version text, canonical_object_hash text, confirmed_object_type text",
    }
    for table, columns in definitions.items():
        con.execute(f"CREATE TABLE {schema}.{table} ({columns})")
    con.execute(f"CREATE FUNCTION {schema}.current_document_envelope({schema}.documents) RETURNS jsonb LANGUAGE SQL STABLE AS 'SELECT $1.envelope_payload'")
    con.execute(f"INSERT INTO {schema}.topics VALUES (%s,%s)", ("parity-topic", "Parity"))
    captured = {}

    def execute(sql, params):
        sql = sql.replace("workflow.", f"{schema}.")
        captured.update(sql=sql, params=params)
        return con.execute(sql, params)

    @contextmanager
    def connect():
        yield SimpleNamespace(execute=execute)

    # The disposable stores below are not transaction participants.
    from tests.test_console_navigation_performance import detach_read_transaction
    detach_read_transaction(monkeypatch)
    subject = _PostgresBadgeCountsMixin()
    def objects_batch(ids):
        return {sid: [r["payload"] for r in con.execute(
            f"SELECT DISTINCT ON (object_id) payload FROM {schema}.document_objects WHERE snapshot_id=%s ORDER BY object_id,position DESC",
            (sid,)).fetchall()] for sid in ids}

    def bindings_batch(ids):
        return {sid: [{**dict(r), "reviewer_id": r["reviewer_account_id"], "reviewer": r["reviewer_account_id"]}
                      for r in con.execute(f"SELECT * FROM {schema}.publish_authorizations WHERE snapshot_id=%s", (sid,)).fetchall()]
                for sid in ids}

    from test_t4_single_knowledge_path_invariants import _allowed_source
    from src.documents.document_status_v1 import derive_lifecycle_status
    subject.workflow_document_store = SimpleNamespace(_connect=connect, list_current_objects_batch=objects_batch,
                                                      pending_annotation_review_objects=lambda ids: {sid: set() for sid in ids})
    subject.workflow_review_store = SimpleNamespace(read_bindings=bindings_batch)
    subject.canonical_publication_store = None
    subject._account = lambda actor: {"account_id": actor, "roles": ["reviewer"]}
    subject.review_source_fragments = lambda sid, **kwargs: _allowed_source()
    subject.list_document_lifecycle_statuses = lambda ids: {sid: derive_lifecycle_status(readiness={}, release_status="none", serving_status="inactive") for sid in ids}
    subject.snapshot_is_published = lambda sid: False
    try:
        yield con, schema, subject, captured
    finally:
        con.execute(f"DROP SCHEMA {schema} CASCADE")
        con.close()


@pytest.mark.parametrize("kind", ["richtlijn", "beslisboom"])
def test_sql_sets_match_domain_queues_including_missing_admission(summary_database, kind):
    from psycopg.types.json import Jsonb
    from test_t4_single_knowledge_path_invariants import _allowed_source
    con, schema, subject, captured = summary_database
    path = "boom" if kind == "beslisboom" else "tekst"
    objects = [_obj(f"allowed-{i}", "recommendation") for i in range(5)]
    objects += [_obj(f"missing-{i}", "recommendation", gate_result=None) for i in range(338)]
    objects += [
        _obj("heading", "heading", gate_result=None),
        _obj("path", "path", gate_result=None),
        _obj("blocked", "recommendation", gate_result="blocked"),
        _obj("confirmed", "explanation", gate_result=None),
        _obj("batch", "definition"),
        _obj("relations", "definition"),
        _obj("second", "exception"),
        _obj("second-missing", "exception", gate_result=None),
        _obj("stale-governance", "definition", validation_status="approved"),
        _obj("revised", "recommendation", validation_status="revise"),
        _obj("invalid-register", "recommendation", gate_result=None),
        _obj("superseded-invalid-register", "recommendation", gate_result=None, validation_status="superseded"),
        _obj("excluded", "recommendation", gate_result="blocked", validation_status="rejected"),
        _obj("risk-flag-only", "definition"),
        _obj("risk-unknown-field", "definition"),
        _obj("risk-logic", "definition"),
        _obj("risk-metadata", "definition"),
        _obj("empty-section", "definition", section_path=[" "]),
        _obj("unknown-gate", "recommendation", gate_result="unknown"),
    ]
    # Routing projections must reject malformed/forged semantic lineage too.
    objects += [_obj("forged-deterministic", "recommendation")]
    objects[-1]["metadata"].pop("semantic_passage", None)
    for name, spans in (
        ("empty", []),
        ("bool", [{"block_id": "b", "start": True, "end": 10}]),
        ("string", [{"block_id": "b", "start": "0", "end": 10}]),
        ("negative", [{"block_id": "b", "start": -1, "end": 10}]),
        ("reversed", [{"block_id": "b", "start": 10, "end": 1}]),
        ("unknown-id", [{"block_id": "b", "start": 0, "end": 10, "source_span_id": "UNKNOWN"}]),
    ):
        malformed = _obj("malformed-" + name, "recommendation")
        malformed["metadata"]["semantic_passage"]["spans"] = spans
        objects.append(malformed)
    for obj in objects:
        obj["object_version"] = "1.0"
    by_id = {o["object_id"]: o for o in objects}
    for object_id in ("confirmed", "second", "second-missing"):
        by_id[object_id]["confirmed_object_type"] = by_id[object_id]["object_type"]
    by_id["relations"]["proposed_knowledge_relations"] = [{"relation_type": "supported_by"}]
    by_id["risk-flag-only"]["risk"] = {"requires_second_review": True}
    by_id["risk-unknown-field"]["risk"] = {"risk_fields": ["not-a-risk-field"]}
    by_id["risk-logic"]["logic"] = {"score_points": 0}
    by_id["risk-metadata"]["metadata"]["dosage"] = "5 mg"
    for object_id in ("invalid-register", "superseded-invalid-register"):
        by_id[object_id]["metadata"]["passage_register"] = {}
    by_id["excluded"]["metadata"]["passage_register"].update(status="excluded_with_reason", source="review")
    from src.integrity_kernel import stamp_canonical_hashes
    for obj in objects:
        stamp_canonical_hashes(obj)
    bindings = []
    for object_id in ("second", "second-missing", "risk-flag-only", "risk-unknown-field", "risk-logic", "risk-metadata"):
        bindings.append(dict(object_id=object_id, object_version="1.0", canonical_object_hash=by_id[object_id]["provenance"]["canonical_object_hash"],
                             confirmed_object_type=by_id[object_id].get("confirmed_object_type", ""), reviewer_id="a", valid=True, decision="approve"))
    envelope = dict(snapshot_id="snap", title="Parity", version="1.0", named_reviewers=["a", "b"], **{"class": kind})
    con.execute(f"INSERT INTO {schema}.documents(snapshot_id,class,envelope_payload,publication_eligibility) VALUES (%s,%s,%s,%s)", ("snap", kind, Jsonb(envelope), "blocked_pending_review"))
    for actor in ("a", "b"):
        con.execute(f"INSERT INTO {schema}.accounts VALUES (%s,%s,%s)", (actor, actor, actor))
        con.execute(f"INSERT INTO {schema}.document_reviewers VALUES (%s,%s)", ("snap", actor))
    # An older allowed version must not hide the current missing Admission.
    older = deepcopy(by_id["missing-0"])
    older["metadata"]["admission"] = {"gate_result": "allowed"}
    for position, obj in enumerate([older, *objects]):
        con.execute(f"INSERT INTO {schema}.document_objects VALUES (%s,%s,%s,%s)", ("snap", obj["object_id"], position, Jsonb(obj)))
    for binding in bindings:
        con.execute(f"INSERT INTO {schema}.publish_authorizations VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    ("snap", binding["object_id"], "a", True, "approve", "1.0", binding["canonical_object_hash"], binding["confirmed_object_type"]))
    for actor in ("a", "b"):
        summary = subject.review_workboard_summaries(actor, "snap")["snap"]
        expected = reviewer_route_counts(objects, review_path=path, reviewer_id=actor, bindings=bindings, fragments=_allowed_source())
        for key, value in expected.items():
            assert summary[key] == value, (kind, actor, key)
        # The SQL projection selects documents. It cannot own a second duty predicate.
        assert "duty_rows" not in captured["sql"]
        assert "authorization_counts" not in captured["sql"]
        assert "needs_review" not in captured["sql"]
        followups = review_followup_queues(objects, review_path=path, bindings=bindings, fragments=_allowed_source())
        assert summary["blocked_count"] == len(followups["repair"])
        assert summary["closure_gap_count"] == len(followups["disposition"])


@pytest.fixture(autouse=True)
def isolated_postgres(complete_postgres):
    """All store connections in this test target its own cloned database."""
    return complete_postgres
