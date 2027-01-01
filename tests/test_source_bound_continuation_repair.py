"""Brongebonden herstel zonder automatische inhoudelijke goedkeuring.

# release-control-evidence: opslag concurrent stale
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from __future__ import annotations

from tests.test_azure_source_processing import ImmutableBlobFixture
from tests.ko_review_fixture_support import affirmative_assessment
from tests.semantic_fixture_support import bind_fixture_selections

from copy import deepcopy
from pathlib import Path

import pytest
from src.operations_console_v1 import ConsoleError
from fastapi.testclient import TestClient

from src.vorming.admission_gate_v1 import (
    GATE_ALLOWED,
    GATE_BLOCKED,
    admission_of,
    admit_candidate,
    apply_admission_gate,
    build_candidate_record,
)
from src.vorming.context_scan_v1 import propose_expand_merge
from src.integrity_kernel import compute_canonical_object_hash, stamp_canonical_hashes
from src.operations_console_v1 import OperationsConsole
from src.object_taxonomy_v1 import has_terminal_sentence_boundary, is_truncated_sentence


pytestmark = [
    pytest.mark.release_control_opslag,
    pytest.mark.release_control_beschikbaarheid,
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_kwaliteit,
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


FIRST = (
    "De werkgroep adviseert gepast gebruik te maken van een betrouwbare en goed "
    "gevalideerde eenzaamheidsschaal om een indicatie te krijgen van de ernst van "
    "de eenzaamheid. De werkgroep is van mening dat voor dit doel de de Jong "
    "Gierveld 6-item"
)
CONTINUATION = "versie voor wijkverpleegkundigen het meest geschikte instrument is."
MERGED = f"{FIRST} {CONTINUATION}"


def _console(tmp_path: Path, *, production_console) -> tuple[OperationsConsole, dict, dict]:
    console = production_console(processing_binder=bind_fixture_selections,
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "output" / "runtime" / "operations-console",
    )
    researcher = console.create_account(
        username="researcher.anne",
        password="anne-secret",
        roles=("researcher",),
        display_name="Anne Onderzoeker",
    )
    reviewer = console.create_account(
        username="reviewer.bert",
        password="bert-secret",
        roles=("reviewer",),
        display_name="Bert Reviewer",
    )
    bind_fixture_selections(console, [(MERGED, "recommendation"),
        ("Eenzaamheid is een gevoel van gemis.", "definition")])
    return console, researcher, reviewer


def _split_existing_object(console: OperationsConsole, snapshot_id: str) -> str:
    rows = console.snapshot_objects(snapshot_id, for_update=True)
    index = next(
        i
        for i, row in enumerate(rows)
        if CONTINUATION in str((row.get("content") or {}).get("clean_text") or "")
        and len((row.get("provenance") or {}).get("source_fragments") or []) >= 2
    )
    original = rows[index]
    refs = list((original.get("provenance") or {}).get("source_fragments") or [])
    envelope = console._envelope(snapshot_id)
    source_path, _ = console._verified_source_bytes(envelope)
    fragments = console._read_source_fragments(envelope, source_path)
    from src.vorming.knowledge_materialisation_v1 import resolve_source_selection
    selected_span = original["metadata"]["semantic_passage"]["spans"][0]
    def bind_literal(row, start, end):
        spans = [{**selected_span, "start": start, "end": end}]
        resolved = resolve_source_selection(spans, fragments=fragments)
        row["metadata"]["semantic_passage"]["spans"] = spans
        row["metadata"]["semantic_passage"]["source_mapping"] = resolved["source_mapping"]

    assert len(refs) >= 2

    first = deepcopy(original)
    first["content"]["clean_text"] = FIRST
    first["content"]["raw_text"] = FIRST
    first["proposed_object_type"] = "recommendation"
    first["provenance"]["source_fragments"] = [refs[0]]
    first["governance"]["validation_status"] = "needs_review"
    bind_literal(first, 0, len(FIRST))
    stamp_canonical_hashes(first)

    continuation = deepcopy(original)
    continuation["object_id"] = f"{original['object_id']}-continuation"
    continuation["content"]["clean_text"] = CONTINUATION
    continuation["content"]["raw_text"] = CONTINUATION
    continuation["provenance"]["source_fragments"] = [refs[1]]
    continuation["object_type"] = "unclassified"
    continuation.pop("proposed_object_type", None)
    continuation.pop("confirmed_object_type", None)
    continuation["governance"]["validation_status"] = "needs_review"
    bind_literal(continuation, len(FIRST) + 1, len(MERGED))
    stamp_canonical_hashes(continuation)

    rows[index : index + 1] = [first, continuation]
    envelope = console._envelope(snapshot_id)
    rows = apply_admission_gate(
        rows,
        klasse=envelope["class"],
        fragments=fragments,
        document_version=envelope["version"],
        source_hash=envelope["sha256"],
    )
    for row in rows:
        stamp_canonical_hashes(row)
    from tests.semantic_fixture_support import install_fixture_history
    install_fixture_history(console, snapshot_id, rows)
    return str(first["object_id"])


def test_proposal_uses_only_literal_adjacent_sentence() -> None:
    proposal = propose_expand_merge(
        candidate_paragraph=FIRST,
        next_paragraph=f"{CONTINUATION} Een nieuwe zelfstandige zin.",
    )
    assert proposal == {
        "performed": True,
        "merged_text": MERGED,
        "parts": [FIRST, CONTINUATION],
        "kind": "sentence_continuation",
        "source_bound": True,
        "direction": "next",
    }
    assert propose_expand_merge(
        candidate_paragraph=FIRST,
        next_paragraph="Deze passage begint als een nieuwe zelfstandige zin.",
    )["performed"] is False


def test_open_sentence_is_always_blocked_when_no_safe_continuation_exists() -> None:
    open_text = "De werkgroep adviseert de gevalideerde schaal te gebruiken"
    fields = dict(
        candidate_id="cand-open-sentence",
        document_id="doc-complete-sentence",
        document_version="1.0",
        source_hash="a" * 64,
        section_path=["Aanbevelingen"],
        source_locator_start="lines:1-1",
        source_locator_end="lines:1-1",
        source_text_exact=open_text,
        candidate_text=open_text,
        subject_span="De werkgroep",
        predicate_span="adviseert",
        proposed_type="recommendation",
        type_evidence_spans=["adviseert"],
        context_before="",
        context_after="Deze tekst begint aantoonbaar als een nieuwe zin.",
        actor_of_scope="De werkgroep",
        recommended_action="te gebruiken",
        action_object_or_goal="de gevalideerde schaal",
        recommendation_evidence_span=open_text,
    )
    blocked = admit_candidate(build_candidate_record(**fields))
    assert blocked["gate_result"] == GATE_BLOCKED
    assert "incomplete_sentence" in blocked["reason_codes"]
    assert blocked["expand_merge"]["performed"] is False

    complete_text = f"{open_text}."
    fields.update(source_text_exact=complete_text, candidate_text=complete_text)
    allowed = admit_candidate(build_candidate_record(**fields))
    assert allowed["gate_result"] == GATE_ALLOWED
    assert "incomplete_sentence" not in allowed["reason_codes"]


def test_sentence_boundary_rule_covers_the_reported_break() -> None:
    assert has_terminal_sentence_boundary(FIRST) is False
    assert is_truncated_sentence(FIRST) is True
    assert has_terminal_sentence_boundary(MERGED) is True
    assert is_truncated_sentence(MERGED) is False


def _ingest_sentence(console, researcher, reviewer):
    source = f"<html><body><h1>Eenzaamheid</h1><p>{FIRST}</p><p>{CONTINUATION}</p></body></html>"
    receipt = console.ingest(
        actor_id=researcher["account_id"],
        filename="eenzaamheid.html",
        data=source.encode("utf-8"),
        content_type="text/html",
        ingest_kind="new",
        title="Eenzaamheid",
        version="1.0",
        date="2026-09-09",
        live_url="",
        class_="richtlijn",
        family="eenzaamheid",
        named_reviewers=[reviewer["account_id"]],
    )
    return receipt["snapshot_id"]


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_continuation_audit_rollback_and_retry(tmp_path, production_console, monkeypatch, azure):
    source = ImmutableBlobFixture()

    def start(**options):
        return production_console(azure=azure, immutable_source_store=source, **options)

    console, researcher, reviewer = _console(tmp_path, production_console=start)
    sid = _ingest_sentence(console, researcher, reviewer)
    oid = _split_existing_object(console, sid)
    command = dict(snapshot_id=sid, object_id=oid, expected_revision=console.objects_revision(sid))
    before = console.snapshot_objects(sid, include_blocked=True)
    events = console.workflow_review_store.read_events()
    with pytest.raises(ConsoleError, match="reviewer_role_required"):
        console.accept_source_continuation(actor_id=researcher["account_id"], **command)
    command["actor_id"] = reviewer["account_id"]
    with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
        console.accept_source_continuation(**{**command, "expected_revision": "stale"})

    def interrupt(*args, **kwargs):
        raise RuntimeError("interrupted continuation audit")

    with monkeypatch.context() as patch:
        patch.setattr("src.review.object_correction_v1.append_event", interrupt)
        with pytest.raises(RuntimeError, match="interrupted continuation audit"):
            console.accept_source_continuation(**command)

    retry = start(root=tmp_path / "restart", processing_binder=bind_fixture_selections)
    assert retry.snapshot_objects(sid, include_blocked=True) == before
    assert retry.workflow_review_store.read_events() == events
    revised = retry.accept_source_continuation(**command)
    assert revised["content"]["clean_text"] == MERGED
    assert revised["governance"]["validation_status"] == "needs_review"
    assert revised["governance"]["publication_status"] == "unpublished"
    written = [e["event_type"] for e in retry.workflow_review_store.read_events()
               if e["object_id"] == oid and e["object_version"] == revised["object_version"]]
    assert written.count("revision_created") == written.count("quality_object_corrected") == 1


def test_reviewer_can_create_new_version_from_literal_source_context(tmp_path: Path, monkeypatch, *, production_app, production_console) -> None:
    console, researcher, reviewer = _console(tmp_path, production_console=production_console)
    snapshot_id = _ingest_sentence(console, researcher, reviewer)
    initial = console.snapshot_objects(snapshot_id)
    initial_texts = [str((row.get("content") or {}).get("clean_text") or "") for row in initial]
    assert any("Jong Gierveld 6-item versie voor wijkverpleegkundigen" in text for text in initial_texts)
    assert not any(text.endswith("Jong Gierveld 6-item") for text in initial_texts)
    object_id = _split_existing_object(console, snapshot_id)
    target = next(row for row in console.snapshot_objects(snapshot_id) if row["object_id"] == object_id)
    assert admission_of(target)["gate_result"] == GATE_BLOCKED
    assert "incomplete_sentence" in admission_of(target)["reason_codes"]

    client = TestClient(production_app(console))
    client.post("/login", data={"username": "reviewer.bert", "password": "bert-secret"})
    page = client.get(f"/review?document={snapshot_id}&object={object_id}")
    assert page.status_code == 200
    assert "Voorstel: afgebroken zin aanvullen" not in page.text
    before = deepcopy(console.snapshot_objects(snapshot_id, include_blocked=True))
    events = deepcopy(console.workflow_review_store.read_events())
    bindings = deepcopy(console.object_review_bindings(snapshot_id))
    owner = client.get('/source-selection', params={'document': snapshot_id, 'object': object_id,
                                                   'task': 'continuation'}, follow_redirects=False)
    assert owner.status_code == 404
    command = dict(snapshot_id=snapshot_id, object_id=object_id, expected_revision=console.objects_revision(snapshot_id))
    refused = client.post('/review/context/accept', data={'snapshot_id': snapshot_id, 'object_id': object_id,
                          'snapshot_revision': command['expected_revision']}, follow_redirects=False)
    assert refused.status_code == 404
    outsider = console.create_account(username='not.named', password='outsider-secret', roles=('reviewer',))
    for actor, code in ((researcher, "reviewer_role_required"), (outsider, "reviewer_not_named_on_snapshot")):
        with pytest.raises(ConsoleError, match=code):
            console.accept_source_continuation(actor_id=actor['account_id'], **command)
    with monkeypatch.context() as patch:
        patch.setattr(console, 'snapshot_is_published', lambda sid: True)
        with pytest.raises(ConsoleError, match="published_working_revision_immutable"):
            console.accept_source_continuation(actor_id=reviewer['account_id'], **command)
    assert console.snapshot_objects(snapshot_id, include_blocked=True) == before
    assert console.workflow_review_store.read_events() == events
    assert console.object_review_bindings(snapshot_id) == bindings

    stale_revision = console.objects_revision(snapshot_id)
    rows = console._load_objects(snapshot_id)
    continuation = next(row for row in rows if row["object_id"].endswith("-continuation"))
    continuation["structure"]["sequence"] += 1
    stamp_canonical_hashes(continuation)
    from tests.semantic_fixture_support import install_fixture_history
    install_fixture_history(console, snapshot_id, rows)
    with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
        console.accept_source_continuation(actor_id=reviewer['account_id'], **{**command, 'expected_revision': stale_revision})
    unchanged = next(row for row in console.snapshot_objects(snapshot_id) if row["object_id"] == object_id)
    assert unchanged["object_version"] == target["object_version"]

    command['expected_revision'] = console.objects_revision(snapshot_id)
    console.accept_source_continuation(actor_id=reviewer['account_id'], **command)
    revised = next(row for row in console.snapshot_objects(snapshot_id) if row["object_id"] == object_id)
    assert revised["object_version"] != target["object_version"]
    assert revised["content"]["clean_text"] == MERGED
    assert revised["content"]["raw_text"] == MERGED
    assert revised["governance"]["validation_status"] == "needs_review"
    assert revised["governance"]["publication_status"] == "unpublished"
    assert len(revised["provenance"]["source_fragments"]) == 2
    assert admission_of(revised)["gate_result"] == GATE_BLOCKED
    assert "source_bound_fields_stale" not in admission_of(revised)["reason_codes"]
    history = [row for row in console.snapshot_objects(snapshot_id, include_blocked=True) if row["object_id"] == object_id]
    assert history[0] == target
    assert revised["provenance"]["previous_object_version"] == target["object_version"]
    assert len(history) == 2
    after = deepcopy(console.snapshot_objects(snapshot_id, include_blocked=True))
    with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
        console.accept_source_continuation(actor_id=reviewer['account_id'], **command)
    assert console.snapshot_objects(snapshot_id, include_blocked=True) == after
    assert len([row for row in console.snapshot_objects(snapshot_id, include_blocked=True) if row['object_id'] == object_id]) == 2


def test_source_bound_repair_reopens_only_changed_candidate_and_survives_restart(tmp_path: Path, *, production_console) -> None:
    console, researcher, reviewer = _console(tmp_path, production_console=production_console)
    stable_text = "Eenzaamheid is een gevoel van gemis."
    source = (
        f"<html><body><h1>Eenzaamheid</h1><p>{FIRST}</p>"
        f"<p>{CONTINUATION}</p><p>{stable_text}</p></body></html>"
    )
    receipt = console.ingest(
        actor_id=researcher["account_id"],
        filename="eenzaamheid-selectief.html",
        data=source.encode("utf-8"),
        content_type="text/html",
        ingest_kind="new",
        title="Eenzaamheid selectief",
        version="1.0",
        date="2026-09-24",
        live_url="",
        class_="richtlijn",
        family="eenzaamheid",
        named_reviewers=[reviewer["account_id"]],
    )
    snapshot_id = receipt["snapshot_id"]
    repaired_object_id = _split_existing_object(console, snapshot_id)

    stable = next(
        row
        for row in console.snapshot_objects(snapshot_id)
        if stable_text in str((row.get("content") or {}).get("clean_text") or "")
    )
    assert admission_of(stable)["gate_result"] == GATE_ALLOWED

    console.review_object(
        actor_id=reviewer["account_id"],
        snapshot_id=snapshot_id,
        object_id=str(stable["object_id"]),
        decision="approve",
        confirmed_object_type="definition",
        expected_revision=console.objects_revision(snapshot_id),
        assessment=affirmative_assessment(), evidence_not_applicable=True,
    )
    stable_before = next(
        row
        for row in console.snapshot_objects(snapshot_id)
        if row["object_id"] == stable["object_id"]
    )
    stable_version = stable_before["object_version"]
    stable_hash = compute_canonical_object_hash(stable_before)
    bindings_before = {
        row["object_id"]: row
        for row in console.object_review_bindings(snapshot_id)
        if row.get("valid")
    }
    assert stable["object_id"] in bindings_before
    envelope_review_passes = deepcopy(console._envelope(snapshot_id).get("review_passes") or {})
    envelope_rereview = console._envelope(snapshot_id).get("clinical_rereview_required")

    target_before = next(
        row
        for row in console.snapshot_objects(snapshot_id)
        if row["object_id"] == repaired_object_id
    )
    repaired = console.accept_source_continuation(
        actor_id=reviewer["account_id"],
        snapshot_id=snapshot_id,
        object_id=repaired_object_id,
        expected_revision=console.objects_revision(snapshot_id),
    )

    assert repaired["object_version"] != target_before["object_version"]
    assert repaired["governance"]["validation_status"] == "needs_review"
    history = [row for row in console.snapshot_objects(snapshot_id, include_blocked=True) if row["object_id"] == repaired_object_id]
    assert history[0] == target_before
    assert repaired["provenance"]["previous_object_version"] == target_before["object_version"]
    assert len(history) == 2

    stable_after = next(
        row
        for row in console.snapshot_objects(snapshot_id)
        if row["object_id"] == stable["object_id"]
    )
    assert stable_after["object_version"] == stable_version
    assert compute_canonical_object_hash(stable_after) == stable_hash
    assert stable_after["governance"]["validation_status"] == "approved"

    bindings_after = {
        row["object_id"]: row
        for row in console.object_review_bindings(snapshot_id)
        if row.get("valid")
    }
    assert stable["object_id"] in bindings_after
    assert bindings_after[stable["object_id"]] == bindings_before[stable["object_id"]]
    assert repaired_object_id not in bindings_after
    assert (console._envelope(snapshot_id).get("review_passes") or {}) == envelope_review_passes
    assert console._envelope(snapshot_id).get("clinical_rereview_required") == envelope_rereview

    restarted = production_console(processing_binder=bind_fixture_selections,
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "output" / "runtime" / "operations-console",
    )
    restarted_target = next(
        row
        for row in restarted.snapshot_objects(snapshot_id)
        if row["object_id"] == repaired_object_id
    )
    restarted_stable = next(
        row
        for row in restarted.snapshot_objects(snapshot_id)
        if row["object_id"] == stable["object_id"]
    )
    assert restarted_target["object_version"] == repaired["object_version"]
    assert restarted_target["governance"]["validation_status"] == "needs_review"
    assert restarted_stable["object_version"] == stable_version
    assert restarted_stable["governance"]["validation_status"] == "approved"
    restarted_bindings = {
        row["object_id"]: row
        for row in restarted.object_review_bindings(snapshot_id)
        if row.get("valid")
    }
    assert stable["object_id"] in restarted_bindings
    assert repaired_object_id not in restarted_bindings


def test_legacy_generic_correction_keeps_document_scoped_rereview_default(tmp_path: Path, monkeypatch, *, production_console) -> None:
    console, researcher, reviewer = _console(tmp_path, production_console=production_console)
    source = (
        "<html><body><h1>Richtlijn</h1>"
        "<p>Eenzaamheid is een gevoel van gemis.</p>"
        "</body></html>"
    )
    receipt = console.ingest(
        actor_id=researcher["account_id"],
        filename="legacy-correction.html",
        data=source.encode("utf-8"),
        content_type="text/html",
        ingest_kind="new",
        title="Legacy correctie",
        version="1.0",
        date="2026-09-24",
        live_url="",
        class_="richtlijn",
        family="eenzaamheid",
        named_reviewers=[reviewer["account_id"]],
    )
    snapshot_id = receipt["snapshot_id"]
    target = next(
        row
        for row in console.snapshot_objects(snapshot_id)
        if "gevoel van gemis" in str((row.get("content") or {}).get("clean_text") or "")
    )
    from tests.semantic_fixture_support import install_fixture_history

    rows = console._load_objects(snapshot_id, remember=False)
    historical = next(row for row in rows if row["object_id"] == target["object_id"]
                      and row["object_version"] == target["object_version"])
    historical["governance"]["validation_status"] = "revise"
    install_fixture_history(console, snapshot_id, rows)

    envelope = console._envelope(snapshot_id)
    envelope["review_passes"] = {
        reviewer["account_id"]: {"passed": True, "at": "2026-09-24T20:00:00Z"}
    }
    envelope["clinical_rereview_required"] = False
    console.workflow_document_store.write_bundle(envelope=envelope)

    console.correct_object(
        actor_id=researcher["account_id"],
        snapshot_id=snapshot_id,
        object_id=str(target["object_id"]),
        patch={
            "reason": "Legacy correctie",
            "operations": [
                {
                    "op": "set",
                    "path": "content.clean_text",
                    "value": target["content"]["clean_text"],
                }
            ],
        },
    )

    # Stored mirrors are inert; the correction opens current review work.
    assert console._envelope(snapshot_id)["review_passes"] == envelope["review_passes"]
    with console.workflow_document_store._connect() as con:
        assert con.execute("SELECT clinical_rereview_required FROM workflow.documents WHERE snapshot_id=%s",
                           (snapshot_id,)).fetchone()["clinical_rereview_required"] is False
    assert console._current_object(snapshot_id, target["object_id"])["governance"]["validation_status"] == "needs_review"
